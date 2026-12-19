from __future__ import annotations

import json
import asyncio
from collections.abc import AsyncIterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass(slots=True)
class StreamEvent:
    type: str
    data: dict = field(default_factory=dict)

    def to_sse(self) -> bytes:
        payload = json.dumps(self.data, ensure_ascii=False)
        return f"event: {self.type}\ndata: {payload}\n\n".encode("utf-8")


async def _wait_for_task(task: asyncio.Task) -> bool:
    """Wait until *task* finishes without cancelling task's cleanup.

    Returns ``True`` when the waiter itself was cancelled while waiting. We
    compare ``Task.cancelling()`` before/after each ``CancelledError`` so a
    caller cancellation is preserved even when *task* completes in the same
    event-loop turn (where ``task.done()`` is already true when the shielded
    await raises).
    """
    current = asyncio.current_task()
    cancelling_before = current.cancelling() if current is not None else 0
    caller_cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if current is not None:
                cancelling_now = current.cancelling()
                if cancelling_now > cancelling_before:
                    cancelling_before = cancelling_now
                    caller_cancelled = True
            if task.done():
                break
        except Exception:
            if task.done():
                break
    return caller_cancelled


_producer_cleanup_state: ContextVar[tuple[asyncio.Task, list[str]] | None] = ContextVar(
    "sse_producer_cleanup_state", default=None
)
_task_cleanup_states: dict[asyncio.Task, list] = {}


async def tracked_stream_worker(awaitable):
    """Give a worker its own observable cleanup state, not its parent's."""
    task = asyncio.current_task()
    state = ["source", asyncio.Event(), 0]
    _task_cleanup_states[task] = state
    token = _producer_cleanup_state.set((task, state))
    try:
        return await awaitable
    finally:
        _producer_cleanup_state.reset(token)
        _task_cleanup_states.pop(task, None)
        state[1].set()


def create_tracked_stream_worker(awaitable) -> asyncio.Task:
    """Close the wrapped coroutine if cancellation happens before it starts."""
    started = False

    async def run():
        nonlocal started
        started = True
        return await tracked_stream_worker(awaitable)

    task = asyncio.create_task(run())

    def dispose_unstarted(_task):
        if not started:
            awaitable.close()

    task.add_done_callback(dispose_unstarted)
    return task


@contextmanager
def sse_producer_cleanup():
    """Mark awaited finalization in the producer task as non-cancellable.

    Cooperating sources must enter this synchronously at the start of every
    asynchronous natural cleanup, including nested iterators. This cannot
    detect unmarked third-party generator finally blocks. Do not use around
    ordinary business waits. The marker is task-local and may be nested.
    """
    entry = _producer_cleanup_state.get()
    state = entry[1] if entry is not None and entry[0] is asyncio.current_task() else None
    previous = state[0] if state is not None else None
    if state is not None:
        state[0] = "closing"
        if len(state) > 1:
            state[1].set()
    try:
        yield
    finally:
        if state is not None:
            state[0] = previous
            if len(state) > 1:
                if previous != "closing":
                    state[2] += 1
                state[1].set()


class SSECleanupContext:
    """Mark an async context manager's exit, without shielding its body."""

    def __init__(self, context):
        self._context = context

    async def __aenter__(self):
        return await self._context.__aenter__()

    async def __aexit__(self, exc_type, exc, tb):
        with sse_producer_cleanup():
            return await self._context.__aexit__(exc_type, exc, tb)


class SSEClosing:
    """Close an async iterator in its producer context, marking only close."""

    def __init__(self, iterator):
        self._iterator = iterator

    async def __aenter__(self):
        return self._iterator

    async def __aexit__(self, *args):
        with sse_producer_cleanup():
            await self._iterator.aclose()


async def run_protected_cleanup(cleanup) -> None:
    """Run an async cleanup awaitable to completion despite cancellation."""
    task = asyncio.ensure_future(cleanup)
    caller_cancelled = await _wait_for_task(task)
    if task.cancelled():
        raise asyncio.CancelledError
    exception = task.exception()
    if exception is not None:
        if caller_cancelled:
            raise asyncio.CancelledError from exception
        raise exception
    if caller_cancelled:
        raise asyncio.CancelledError


async def cancel_and_wait_tasks(*tasks: asyncio.Task) -> None:
    """Cancel tasks and wait until all of them have finished cleanup."""
    unique = tuple(dict.fromkeys(tasks))

    # Request cancellation synchronously before yielding; a newly-created
    # worker must not start business work merely because its monitor is late.
    requested = {}
    for task in unique:
        state = _task_cleanup_states.get(task)
        if not task.done() and (state is None or state[0] != "closing"):
            if not task.cancelling():
                task.cancel()
                requested[task] = state[2] if state else None
            elif state is not None:
                requested[task] = state[2]

    async def stop(task):
        while not task.done():
            state = _task_cleanup_states.get(task)
            if state is None:
                if task not in requested and not task.cancelling():
                    task.cancel()
                break
            if state[0] != "closing" and (task not in requested or state[2] > requested[task]):
                task.cancel()
                requested[task] = state[2]
            changed = state[1]
            changed.clear()
            await changed.wait()
        await _wait_for_task(task)

    monitors = [asyncio.create_task(stop(task)) for task in unique]
    caller_cancelled = False
    for monitor in monitors:
        caller_cancelled = await _wait_for_task(monitor) or caller_cancelled
        monitor.result()
    for task in unique:
        if not task.cancelled():
            # Retrieve any stored exception so the event loop does not report
            # an unhandled task exception; callers inspect explicit results.
            task.exception()
    if caller_cancelled:
        raise asyncio.CancelledError


async def _shutdown_producer(
    producer: asyncio.Task,
    producer_state: list[str],
    stop: asyncio.Event,
) -> None:
    """Stop the heartbeat producer without interrupting an in-flight cleanup.

    Only explicitly marked natural cleanup is distinguishable from business
    waits; unmarked source cleanup may be interrupted. If cleanup ignores or suppresses
    cancellation and awaits indefinitely, shutdown waits with the session and
    capacity lease still held. Releasing the lease early would allow a still
    running stream to bypass the capacity limit, so that remains an explicit
    availability limitation rather than a bounded-cleanup guarantee.
    """
    stop.set()
    if producer.done():
        if not producer.cancelled():
            producer.exception()
        return

    if producer_state[0] != "closing":
        await cancel_and_wait_tasks(producer)
    else:
        caller_cancelled = await _wait_for_task(producer)
        if not producer.cancelled():
            producer.exception()
        if caller_cancelled:
            raise asyncio.CancelledError


async def with_sse_heartbeat(source: AsyncIterator[bytes], interval: float = 15.0) -> AsyncIterator[bytes]:
    """Keep idle transport connections alive without cancelling the producer."""
    iterator = source.__aiter__()
    queue: asyncio.Queue[tuple[bytes | None, Exception | None, bool]] = asyncio.Queue(maxsize=1)
    stop = asyncio.Event()
    producer_state = ["source"]

    async def produce() -> None:
        token = _producer_cleanup_state.set((asyncio.current_task(), producer_state))
        try:
            while not stop.is_set():
                producer_state[0] = "source"
                try:
                    chunk = await iterator.__anext__()
                except StopAsyncIteration:
                    if stop.is_set():
                        return
                    producer_state[0] = "queue"
                    await queue.put((None, None, True))
                    return
                if stop.is_set():
                    return
                producer_state[0] = "queue"
                await queue.put((chunk, None, False))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if stop.is_set():
                return
            try:
                producer_state[0] = "queue"
                await queue.put((None, exc, True))
            except asyncio.CancelledError:
                raise
        finally:
            # Close the source generator in this producer task/context. Moving
            # the close into a new task would break ContextVar tokens created
            # by QAPipeline.stream_chat and interrupt awaited finally cleanup.
            producer_state[0] = "closing"
            try:
                close = getattr(iterator, "aclose", None)
                if close is not None:
                    await close()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            finally:
                _producer_cleanup_state.reset(token)

    producer = asyncio.create_task(produce())
    try:
        while True:
            try:
                chunk, error, finished = await asyncio.wait_for(queue.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield b": keepalive\n\n"
                continue

            if error is not None:
                raise error
            if finished:
                break
            if chunk is not None:
                yield chunk
    finally:
        await _shutdown_producer(producer, producer_state, stop)
