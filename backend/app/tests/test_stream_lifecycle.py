import asyncio
from contextvars import ContextVar

import pytest
from app.services.qa.stream_events import sse_producer_cleanup
from app.services.qa.stream_events import create_tracked_stream_worker, cancel_and_wait_tasks

from app.services.qa.stream_lifecycle import (
    AudioTaskGroup,
    StreamProducerGroup,
    cancel_and_join,
    forward_events,
    forward_tts_events,
    stream_response_scope,
)


@pytest.mark.asyncio
async def test_cancel_and_join_waits_for_cancelled_stream_tasks():
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def worker():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    task = asyncio.create_task(worker())
    await started.wait()

    await cancel_and_join(task)

    assert task.cancelled()
    assert cleaned.is_set()


@pytest.mark.asyncio
async def test_repeated_waiter_cancel_does_not_interrupt_worker_finally():
    started, cleaning, release, cleaned = (asyncio.Event() for _ in range(4))

    async def worker():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaning.set()
            await release.wait()
            cleaned.set()

    task = asyncio.create_task(worker())
    await started.wait()
    waiter = asyncio.create_task(cancel_and_join(task))
    await cleaning.wait()
    waiter.cancel()
    await asyncio.sleep(0)
    waiter.cancel()
    await asyncio.sleep(0)
    assert not waiter.done()
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert task.cancelled()
    assert cleaned.is_set()


@pytest.mark.asyncio
async def test_join_waits_for_tts_worker_cleanup_then_cancels_resumed_business():
    entered, release, waiting, cancelled = (asyncio.Event() for _ in range(4))
    context = ContextVar("tts_worker_context", default=None)

    class Session:
        async def connect(self):
            token = context.set("tts")
            try:
                with sse_producer_cleanup():
                    entered.set()
                    await release.wait()
                    assert context.get() == "tts"
                waiting.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            finally:
                context.reset(token)

        async def close(self):
            pass

    group = StreamProducerGroup(asyncio.Queue())
    task = group.start_tts(Session(), asyncio.Event())
    await entered.wait()
    closer = asyncio.create_task(group.close())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not task.done()
    assert not closer.done()
    release.set()
    await asyncio.wait_for(closer, 1)
    assert waiting.is_set()
    assert cancelled.is_set()
    assert task.done()


@pytest.mark.asyncio
async def test_stop_retries_after_worker_suppresses_cancel_without_uncancel():
    started, cleanup, release, resumed = (asyncio.Event() for _ in range(4))

    async def worker():
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            with sse_producer_cleanup():
                cleanup.set()
                await release.wait()
        resumed.set()
        await asyncio.Event().wait()

    task = create_tracked_stream_worker(worker())
    await started.wait()
    stopper = asyncio.create_task(cancel_and_wait_tasks(task))
    await cleanup.wait()
    release.set()
    try:
        await asyncio.wait_for(asyncio.shield(stopper), 0.1)
        assert resumed.is_set()
        assert task.cancelled()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, stopper, return_exceptions=True)


@pytest.mark.asyncio
async def test_response_scope_closes_producers_on_normal_completion_without_cancelling_audio():
    state = {"closed": False, "audio_cancelled": False}

    class Producers:
        async def close(self):
            state["closed"] = True

    async def cancel_audio():
        state["audio_cancelled"] = True

    async with stream_response_scope(Producers(), cancel_audio):
        pass

    assert state == {"closed": True, "audio_cancelled": False}


@pytest.mark.asyncio
async def test_response_scope_cancels_audio_and_closes_producers_after_consumer_error():
    state = {"closed": False, "audio_cancelled": False}

    class Producers:
        async def close(self):
            state["closed"] = True

    async def cancel_audio():
        state["audio_cancelled"] = True

    with pytest.raises(RuntimeError, match="consumer failed"):
        async with stream_response_scope(Producers(), cancel_audio):
            raise RuntimeError("consumer failed")

    assert state == {"closed": True, "audio_cancelled": True}


@pytest.mark.asyncio
async def test_forward_events_always_sends_done_after_source_failure():
    queue = asyncio.Queue()

    async def source():
        yield "partial"
        raise RuntimeError("provider disconnected")

    await forward_events(queue, source(), "llm", "llm_error", "llm_done")

    assert await queue.get() == ("llm", "partial")
    kind, error = await queue.get()
    assert kind == "llm_error"
    assert isinstance(error, RuntimeError)
    assert str(error) == "provider disconnected"
    assert await queue.get() == ("llm_done", None)


@pytest.mark.asyncio
async def test_forward_tts_events_marks_connection_and_forwards_terminal_event():
    queue = asyncio.Queue()

    class Session:
        def __init__(self):
            self.events = iter([SimpleEvent("audio_chunk"), SimpleEvent("done")])

        async def connect(self):
            return None

        async def receive(self, timeout=None):
            del timeout
            return next(self.events)

    await forward_tts_events(Session(), queue, asyncio.Event())

    assert await queue.get() == ("tts_connected", None)
    kind, event = await queue.get()
    assert kind == "tts"
    assert event.type == "audio_chunk"
    kind, event = await queue.get()
    assert kind == "tts"
    assert event.type == "done"


class SimpleEvent:
    def __init__(self, event_type):
        self.type = event_type


@pytest.mark.asyncio
async def test_audio_task_group_cancels_and_joins_scheduled_audio():
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def worker(sentence, *, previous, semaphore, notify):
        del sentence, previous, semaphore, notify
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    tasks = AudioTaskGroup(worker)
    tasks.schedule("一句话")
    await started.wait()

    await tasks.cancel()

    assert cleaned.is_set()
    assert tasks.pending == ()


@pytest.mark.asyncio
async def test_stream_producer_group_cancels_workers_and_closes_tts_session():
    queue = asyncio.Queue()
    started = asyncio.Event()
    cleaned = asyncio.Event()
    closed = asyncio.Event()
    connected = asyncio.Event()

    class Session:
        async def connect(self):
            connected.set()

        async def receive(self, timeout=None):
            del timeout
            await asyncio.Event().wait()

        async def close(self):
            closed.set()

    async def source():
        started.set()
        try:
            await asyncio.Event().wait()
            yield None
        finally:
            cleaned.set()

    producers = StreamProducerGroup(queue)
    producers.start_llm(source())
    producers.start_tts(Session(), asyncio.Event())
    await started.wait()
    await connected.wait()
    await producers.close()

    assert cleaned.is_set()
    assert closed.is_set()
