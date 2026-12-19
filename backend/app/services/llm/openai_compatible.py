from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import Settings
from app.services.llm.base import BaseLLMService
from app.services.llm.completion_policy import completion_mode_options
from app.services.llm.prompt_builder import EvidencePromptBuilder
from app.services.llm.types import LLMStreamEvent, LLMUsage
from app.services.qa.stream_events import SSECleanupContext, SSEClosing, sse_producer_cleanup
from app.services.rag.base import RetrievedDocument
from app.services.provider_budget import ProviderBudgetExceeded, get_active_provider_budget


logger = logging.getLogger(__name__)


class _EmptyAnswer(RuntimeError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class OpenAICompatibleLLMService(BaseLLMService):
    _semaphores: dict[tuple[int, int], asyncio.Semaphore] = {}

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        prompt_builder: EvidencePromptBuilder | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self._owns_client = client is None
        self.prompt_builder = prompt_builder or EvidencePromptBuilder(
            max_documents=settings.llm_max_evidence_documents,
            max_chars_per_document=settings.llm_max_evidence_chars_per_document,
        )

    async def stream_generate(
        self,
        query: str,
        documents: list[RetrievedDocument],
        *,
        persona: str | None = None,
        audience: str | None = None,
        memory: str | None = None,
    ):
        if not documents:
            yield LLMStreamEvent(
                type="content",
                text="根据现有景区资料，暂时无法确定。",
            )
            yield LLMStreamEvent(type="finish", finish_reason="no_evidence")
            return

        if self.settings.llm_provider == "stub":
            async for event in self._stream_fallback(documents, reason="stub"):
                yield event
            return

        if not self._is_configured():
            logger.error("LLM provider configuration is incomplete; using evidence fallback.")
            async for event in self._stream_fallback(documents, reason="configuration_error"):
                yield event
            return

        emitted_content = False
        cancelling_at_start = asyncio.current_task().cancelling()
        try:
            async with SSEClosing(self._stream_provider(
                query,
                documents,
                persona=persona,
                audience=audience,
                memory=memory,
            )) as events:
                async for event in events:
                    if event.type == "content" and event.text:
                        emitted_content = True
                    yield event
        except ProviderBudgetExceeded:
            raise
        except Exception as exc:
            if asyncio.current_task().cancelling() > cancelling_at_start:
                raise asyncio.CancelledError() from exc
            if isinstance(exc, TimeoutError) and exc.__cause__ is not None:
                logger.warning(
                    "LLM provider timed out; response close failed with %s.",
                    type(exc.__cause__).__name__,
                )
            else:
                logger.warning("LLM provider failed with %s; using evidence fallback.", type(exc).__name__)
            if emitted_content:
                yield LLMStreamEvent(
                    type="content",
                    text="\n\n（AI讲解连接中断，请以参考资料为准。）",
                )
                yield LLMStreamEvent(
                    type="finish",
                    finish_reason=f"interrupted_{self._error_reason(exc)}",
                )
                return
            async for event in self._stream_fallback(documents, reason=self._error_reason(exc)):
                yield event

    async def _stream_provider(
        self,
        query: str,
        documents: list[RetrievedDocument],
        *,
        persona: str | None = None,
        audience: str | None = None,
        memory: str | None = None,
    ) -> AsyncIterator[LLMStreamEvent]:
        budget = get_active_provider_budget()
        if self.settings.provider_budget_enabled and (budget is None or not budget.enabled):
            raise ProviderBudgetExceeded("enabled provider budget scope is required")
        if budget is not None:
            budget.reserve_llm(self.settings.llm_max_tokens)
        completed = False
        try:
            async with SSEClosing(self._stream_provider_reserved(
                query, documents, persona=persona, audience=audience, memory=memory,
            )) as events:
                async for event in events:
                    yield event
            completed = True
        finally:
            if not completed and budget is not None:
                budget.stop()

    async def _stream_provider_reserved(
        self,
        query: str,
        documents: list[RetrievedDocument],
        *,
        persona: str | None = None,
        audience: str | None = None,
        memory: str | None = None,
    ) -> AsyncIterator[LLMStreamEvent]:
        prompt = self.prompt_builder.build(
            query,
            documents,
            persona=persona,
            audience=audience,
            memory=memory,
        )
        client = self._client or self._build_client()
        semaphore = self._get_semaphore(self.settings.llm_max_concurrency)
        mode_options = completion_mode_options(self.settings.llm_provider)
        payload = {
            "model": self.settings.llm_model,
            "messages": prompt.messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": self.settings.llm_temperature,
            "max_tokens": self.settings.llm_max_tokens,
            **mode_options,
        }

        async with semaphore:
            budget = get_active_provider_budget()
            async with asyncio.timeout(self.settings.llm_total_timeout_seconds) as total_timeout:
                read_timeout = None
                async with SSECleanupContext(client.stream(
                    "POST",
                    self._chat_completions_url(self.settings.llm_base_url),
                    headers={
                        "Authorization": f"Bearer {self.settings.llm_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )) as response:
                    # httpx also closes a fully consumed response from inside
                    # aiter_raw(), before the surrounding context exits.
                    original_close = response.aclose

                    async def marked_close():
                        with sse_producer_cleanup():
                            pending_exception = sys.exception()
                            current = asyncio.current_task()
                            cancelling_before = current.cancelling()
                            timeout_already_expired = total_timeout.expired() or (
                                read_timeout is not None and read_timeout.expired()
                            ) or isinstance(pending_exception, TimeoutError)
                            # Timeout callbacks cancel the current task, even
                            # during marked cleanup. Pause only our own timers;
                            # close must remain in this task's original Context.
                            deadlines = []
                            for timer in (total_timeout, read_timeout):
                                if timer is not None and not timer.expired() and timer.when() is not None:
                                    deadline = timer.when()
                                    timer.reschedule(None)
                                    deadlines.append((timer, deadline))
                            close_error = None
                            try:
                                await original_close()
                            except BaseException as exc:
                                close_error = exc
                            finally:
                                now = asyncio.get_running_loop().time()
                                expired = False
                                for timer, deadline in deadlines:
                                    if deadline <= now:
                                        expired = True
                                    else:
                                        timer.reschedule(deadline)
                            external_cancel = current.cancelling() > cancelling_before or (
                                isinstance(pending_exception, asyncio.CancelledError)
                                and (not timeout_already_expired or cancelling_before > 1)
                            )
                            if isinstance(close_error, asyncio.CancelledError):
                                raise close_error
                            if external_cancel:
                                raise asyncio.CancelledError() from close_error
                            if expired or timeout_already_expired:
                                raise TimeoutError("LLM deadline exceeded during response close") from close_error
                            if close_error is not None:
                                raise close_error

                    response.aclose = marked_close
                    response.raise_for_status()
                    iterator = self._iter_sse_payloads(response.aiter_lines()).__aiter__()
                    loop = asyncio.get_running_loop()
                    first_token_deadline = loop.time() + self.settings.llm_first_token_timeout_seconds
                    received_content = False
                    received_done = False
                    finish_reason = None
                    received_valid_usage = False

                    while True:
                        timeout = self.settings.llm_read_timeout_seconds
                        if not received_content:
                            timeout = first_token_deadline - loop.time()
                            if timeout <= 0:
                                raise TimeoutError("LLM first visible answer deadline exceeded.")
                        try:
                            try:
                                async with asyncio.timeout(timeout) as read_timeout:
                                    raw_payload = await iterator.__anext__()
                            finally:
                                read_timeout = None
                        except StopAsyncIteration:
                            break
                        if raw_payload == "[DONE]":
                            received_done = True
                            break
                        chunk = self._parse_payload(raw_payload)
                        if chunk is None:
                            continue

                        usage = self._parse_usage(chunk.get("usage"))
                        raw_usage = chunk.get("usage")
                        if budget is not None and budget.enabled and raw_usage is not None:
                            if not isinstance(raw_usage, dict) or not all(
                                type(raw_usage.get(key)) is int and raw_usage[key] >= 0
                                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                            ) or raw_usage["completion_tokens"] > self.settings.llm_max_tokens:
                                raise RuntimeError("LLM stream usage is invalid or exceeds reservation.")
                        if isinstance(raw_usage, dict) and all(
                            type(raw_usage.get(key)) is int and raw_usage[key] >= 0
                            for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                        ):
                            received_valid_usage = True
                        if usage is not None:
                            if budget is not None:
                                budget.record_llm_usage(usage.completion_tokens)
                            yield LLMStreamEvent(type="usage", usage=usage)

                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if isinstance(text, str) and text and (received_content or text.strip()):
                            received_content = True
                            yield LLMStreamEvent(type="content", text=text)
                        reason = choice.get("finish_reason")
                        if isinstance(reason, str) and reason:
                            finish_reason = reason
                            if not mode_options and received_content and (budget is None or not budget.enabled or reason == "stop"):
                                yield LLMStreamEvent(type="finish", finish_reason=reason)

                    if not received_content:
                        raise _EmptyAnswer("output_limit" if finish_reason == "length" else "empty_answer")
                    if mode_options and not received_done:
                        raise RuntimeError("DeepSeek stream ended without its completion marker.")
                    if budget is not None and budget.enabled and not (
                        received_done and finish_reason == "stop" and received_valid_usage
                    ):
                        raise RuntimeError("LLM stream completion or usage is uncertain.")
                if mode_options and finish_reason is not None:
                    yield LLMStreamEvent(type="finish", finish_reason=finish_reason)

    async def _stream_fallback(
        self,
        documents: list[RetrievedDocument],
        *,
        reason: str,
    ) -> AsyncIterator[LLMStreamEvent]:
        parts = ["AI讲解服务暂时不可用，先为你展示检索到的资料："]
        for index, document in enumerate(
            documents[: self.settings.llm_max_evidence_documents],
            start=1,
        ):
            content = (document.snippet or document.content).strip()
            if content:
                parts.append(f"[证据{index}] {content[:180]}")
        text = "\n".join(parts)
        yield LLMStreamEvent(type="content", text=text)
        yield LLMStreamEvent(type="finish", finish_reason=f"fallback_{reason}")

    def _build_client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=self.settings.llm_connect_timeout_seconds,
            read=self.settings.llm_read_timeout_seconds,
            write=self.settings.llm_read_timeout_seconds,
            pool=self.settings.llm_connect_timeout_seconds,
        )
        self._client = httpx.AsyncClient(timeout=timeout)
        return self._client

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _is_configured(self) -> bool:
        return all(
            (
                self.settings.llm_api_key.strip(),
                self.settings.llm_base_url.strip(),
                self.settings.llm_model.strip(),
            )
        )

    @classmethod
    def _get_semaphore(cls, limit: int) -> asyncio.Semaphore:
        loop_id = id(asyncio.get_running_loop())
        key = (loop_id, limit)
        semaphore = cls._semaphores.get(key)
        if semaphore is None:
            semaphore = asyncio.Semaphore(limit)
            cls._semaphores[key] = semaphore
        return semaphore

    @staticmethod
    def _chat_completions_url(base_url: str) -> str:
        normalized = base_url.strip().rstrip("/")
        if normalized.endswith("/chat/completions"):
            return normalized
        return f"{normalized}/chat/completions"

    @staticmethod
    async def _iter_sse_payloads(lines: AsyncIterator[str]) -> AsyncIterator[str]:
        async for line in lines:
            if line.startswith("data:"):
                yield line[5:].strip()

    @staticmethod
    def _parse_payload(payload: str) -> dict[str, Any] | None:
        if not payload.strip():
            return None
        parsed = json.loads(payload)
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _parse_usage(payload: Any) -> LLMUsage | None:
        if not isinstance(payload, dict):
            return None
        details = payload.get("prompt_tokens_details") or {}
        return LLMUsage(
            prompt_tokens=int(payload.get("prompt_tokens") or 0),
            completion_tokens=int(payload.get("completion_tokens") or 0),
            total_tokens=int(payload.get("total_tokens") or 0),
            cached_tokens=int(details.get("cached_tokens") or 0),
        )

    @staticmethod
    def _error_reason(exc: Exception) -> str:
        if isinstance(exc, _EmptyAnswer):
            return exc.reason
        if isinstance(exc, httpx.HTTPStatusError):
            return f"http_{exc.response.status_code}"
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            return "timeout"
        if isinstance(exc, httpx.RequestError):
            return "network"
        return "provider_error"
