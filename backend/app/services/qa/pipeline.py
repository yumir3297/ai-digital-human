from __future__ import annotations

import json
import logging
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import TYPE_CHECKING

from app.repositories.chat_log import ChatLogRepository
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.route import RouteRepository
from app.repositories.visitor import VisitorRepository
from app.repositories.visitor_memory import VisitorMemoryRepository
from app.schemas.chat import ChatRequest
from app.services.avatar.base import BaseAvatarService
from app.services.llm.base import BaseLLMService
from app.services.llm.types import LLMStreamEvent, LLMUsage
from app.services.emotion import (
    EmotionLabel,
    EmotionResponsePolicy,
    EmotionSignal,
    FusedEmotion,
    MultimodalEmotionFusion,
    TextEmotionAnalyzer,
    response_policy_for,
)
from app.services.qa.cache import QACache
from app.services.qa.blind_spot_tracker import BlindSpotTracker
from app.services.qa.faq_matcher import FAQMatcher
from app.services.qa.answer_knowledge_path_resolver import (
    AnswerKnowledgePathResolution,
    AnswerKnowledgePathResolver,
)
from app.services.qa.deterministic_answer_resolver import DeterministicAnswerResolver
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import (
    GuidedSelectionResolver,
    ResolvedInteraction,
    build_selection_cache_key,
)
from app.services.qa.intent_router import IntentRouter, is_comparison_query, is_navigation_query
from app.services.qa.route_constraints import explicit_route_hours as _explicit_route_hours
from app.services.qa.request_profile import resolve_narration_audience as _resolve_narration_audience
from app.services.qa.request_context_resolver import RequestContextResolver
from app.services.qa.route_fast_path import StaticRouteAnswerBuilder
from app.services.qa.speech_event_adapter import (
    build_audio_event as build_speech_audio_event,
    build_viseme_timeline as build_speech_viseme_timeline,
    handle_streaming_tts_event as adapt_streaming_tts_event,
    words_to_viseme_timeline as build_words_viseme_timeline,
)
from app.services.qa.stream_events import StreamEvent, SSEClosing
from app.services.qa.final_answer_speech_emitter import FinalAnswerSpeechEmitter
from app.services.qa.fast_path_answer_coordinator import FastPathAnswerCoordinator
from app.services.qa.stream_completion import StreamCompletionCoordinator
from app.services.qa.stream_answer_orchestrator import (
    StreamAnswerContext,
    StreamAnswerOrchestrator,
)
from app.services.qa.stream_turn_factory import StreamTurnFactory
from app.services.qa.queued_speech_publisher import QueuedSpeechPublisher
from app.services.qa.fast_path_answer_factory import FastPathAnswerFactory
from app.services.qa.no_evidence_answer_handler import NoEvidenceAnswerHandler
from app.services.qa.ambiguous_subject import AmbiguousSubjectResolver
from app.services.qa.live_inventory_evidence import requires_live_inventory
from app.services.qa.reviewed_fact_evidence import ReviewedFactNeed, resolve_reviewed_fact
from app.services.qa.stream_evidence_run import StreamEvidenceRun
from app.services.qa.chat_interaction_persister import ChatInteractionPersister
from app.services.rag.base import BaseRAGService, RetrievalScope
from app.services.evolution.policy import EvolutionRuntimePolicy
from app.services.evolution.recorder import EvolutionSampleRecorder
from app.services.rag.query_rewriter import QueryRewriter
from app.services.tts.base import BaseTTSService

if TYPE_CHECKING:  # pragma: no cover
    from app.services.tts.streaming import StreamingTTSSession
    from app.services.tts.volcengine import (
        VolcengineStreamingTTSService,
        VolcengineStreamingTTSSession,
    )

logger = logging.getLogger(__name__)


@dataclass
class _PipelineRequestState:
    active_emotion: FusedEmotion
    active_response_policy: EmotionResponsePolicy
    active_text_emotion: EmotionSignal | None = None
    active_audio_emotion: EmotionSignal | None = None
    memory_prompt: str | None = None
    answer_started_at: datetime | None = None

class QAPipeline:
    def __init__(
        self,
        *,
        query_rewriter: QueryRewriter,
        faq_matcher: FAQMatcher,
        qa_cache: QACache,
        rag_service: BaseRAGService,
        llm_service: BaseLLMService,
        tts_service: BaseTTSService,
        avatar_service: BaseAvatarService,
        streaming_tts_service: StreamingTTSService | VolcengineStreamingTTSService | None = None,
        chat_log_repository: ChatLogRepository,
        visitor_repository: VisitorRepository | None = None,
        visitor_memory_repository: VisitorMemoryRepository | None = None,
        guided_selector: GuidedSelectionResolver,
        followup_suggestions: FollowUpSuggestionService,
        blind_spot_tracker: BlindSpotTracker | None = None,
        answer_cache_namespace: str = "default",
        llm_provider_name: str = "unknown",
        intent_router: IntentRouter | None = None,
        knowledge_repository: KnowledgeRepository | None = None,
        route_repository: RouteRepository | None = None,
        visibility_service=None,
        speech_profile: dict | None = None,
        vision_catalog=None,
        vision_site_id: str | None = None,
        guide_loop_session=None,
        guidematch_gate=None,
        guide_loop_visitor_enabled=False,
        reviewed_locker_location_entry_ids: tuple[int, ...] = (),
        reviewed_activity_fact_entry_ids: dict[str, tuple[int, ...]] | None = None,
        evolution_policy: EvolutionRuntimePolicy | None = None,
        evolution_recorder: EvolutionSampleRecorder | None = None,
        llm_prompt_cost_micros_per_million: int = 0,
        llm_completion_cost_micros_per_million: int = 0,
    ) -> None:
        self.query_rewriter = query_rewriter
        self.guide_loop_session = guide_loop_session
        self.guide_loop_visitor_enabled = guide_loop_visitor_enabled
        self.reviewed_fact_entry_ids = {
            attribute: frozenset(entry_ids)
            for attribute, entry_ids in {
                **(reviewed_activity_fact_entry_ids or {}),
                "locker_location": reviewed_locker_location_entry_ids,
            }.items() if entry_ids
        }
        self.faq_matcher = faq_matcher
        self.qa_cache = qa_cache
        self.answer_knowledge_path_resolver = AnswerKnowledgePathResolver(
            faq_matcher=self.faq_matcher,
            cache=self.qa_cache,
            guidematch_gate=guidematch_gate,
        )
        self.rag_service = rag_service
        self.llm_service = llm_service
        self.tts_service = tts_service
        self.avatar_service = avatar_service
        self.streaming_tts_service = streaming_tts_service
        self.chat_log_repository = chat_log_repository
        self.visitor_repository = visitor_repository
        self.visitor_memory_repository = visitor_memory_repository
        self.guided_selector = guided_selector
        self.followup_suggestions = followup_suggestions
        self.blind_spot_tracker = blind_spot_tracker
        self.answer_cache_namespace = answer_cache_namespace
        self.llm_provider_name = llm_provider_name or "unknown"
        self.intent_router = intent_router or IntentRouter()
        self.knowledge_repository = knowledge_repository
        self.route_repository = route_repository
        self.route_fast_path = StaticRouteAnswerBuilder(route_repository)
        self.deterministic_answer_resolver = DeterministicAnswerResolver(
            route_builder=self.route_fast_path
        )
        self.visibility_service = visibility_service
        self.evolution_policy = evolution_policy or EvolutionRuntimePolicy()
        self.evolution_recorder = evolution_recorder
        self.llm_prompt_cost_micros_per_million = max(llm_prompt_cost_micros_per_million, 0)
        self.llm_completion_cost_micros_per_million = max(llm_completion_cost_micros_per_million, 0)
        self._active_guide_loop_data: ContextVar[dict | None] = ContextVar(
            f"qa_pipeline_guide_loop_data_{id(self)}", default=None
        )
        self._active_retrieval_runtime: ContextVar[dict | None] = ContextVar(
            f"qa_pipeline_retrieval_runtime_{id(self)}", default=None
        )
        self.speech_profile = speech_profile
        self.chat_interaction_persister = ChatInteractionPersister(
            chat_log_repository=self.chat_log_repository,
            visitor_repository=self.visitor_repository,
            visitor_memory_repository=self.visitor_memory_repository,
            speech_profile=self.speech_profile,
        )
        self.vision_catalog = vision_catalog
        self.vision_site_id = vision_site_id
        self.text_emotion_analyzer = TextEmotionAnalyzer()
        self.emotion_fusion = MultimodalEmotionFusion()
        self.request_context_resolver = RequestContextResolver(
            guided_selector=self.guided_selector,
            query_rewriter=self.query_rewriter,
            intent_router=self.intent_router,
            visitor_memory_repository=self.visitor_memory_repository,
            vision_catalog=self.vision_catalog,
            vision_site_id=self.vision_site_id,
            text_emotion_analyzer=self.text_emotion_analyzer,
            emotion_fusion=self.emotion_fusion,
        )
        default_emotion = self.emotion_fusion.fuse(None, None)
        self._default_request_state = _PipelineRequestState(
            active_emotion=default_emotion,
            active_response_policy=response_policy_for(default_emotion),
        )
        self._request_state: ContextVar[_PipelineRequestState | None] = ContextVar(
            f"qa_pipeline_request_state_{id(self)}", default=None
        )
        self.final_answer_speech_emitter = FinalAnswerSpeechEmitter(
            tts_service=self.tts_service,
            avatar_service=self.avatar_service,
            audio_event_builder=self._build_audio_event,
            emotion_resolver=self._answer_emotion,
            epoch_is_current=self._epoch_is_current,
        )
        self.fast_path_answer_coordinator = FastPathAnswerCoordinator(
            speech_emitter=self.final_answer_speech_emitter,
            epoch_is_current=self._epoch_is_current,
        )
        self.fast_path_answer_factory = FastPathAnswerFactory(
            coordinator=self.fast_path_answer_coordinator,
            citation_binder=self._ensure_inline_citations,
            persist_interaction=self._persist_interaction,
            done_event_builder=self._done_event,
            followup_event_builder=self._followup_event,
        )
        self.no_evidence_answer_handler = NoEvidenceAnswerHandler(
            fast_path_answer_factory=self.fast_path_answer_factory,
            blind_spot_tracker=self.blind_spot_tracker,
        )
        self.stream_completion = StreamCompletionCoordinator()
        self.queued_speech_publisher = QueuedSpeechPublisher(
            tts_service=self.tts_service,
            avatar_service=self.avatar_service,
            audio_event_builder=self._build_audio_event,
            emotion_resolver=lambda: self._active_response_policy.avatar_emotion,
        )
        self.stream_turn_factory = StreamTurnFactory(
            llm_service=self.llm_service,
            streaming_tts_service=self.streaming_tts_service,
            audio_worker=self.queued_speech_publisher,
            adapt_tts_event=self._handle_streaming_tts_event,
            coerce_llm_event=self._coerce_llm_event,
        )
        self.stream_answer_orchestrator = StreamAnswerOrchestrator(
            turn_factory=self.stream_turn_factory,
            llm_provider_name=self.llm_provider_name,
            emotion_aware_query=self._emotion_aware_query,
            epoch_is_current=lambda expected_epoch: self._epoch_is_current(expected_epoch),
            completion=self.stream_completion,
            cache=self.qa_cache,
            persist_interaction=self._persist_interaction,
            blind_spot_tracker=self.blind_spot_tracker,
            followup_event_builder=self._followup_event,
            done_event_builder=self._done_event,
        )

    def _current_request_state(self) -> _PipelineRequestState:
        return self._request_state.get() or self._default_request_state

    @property
    def _active_emotion(self) -> FusedEmotion:
        return self._current_request_state().active_emotion

    @_active_emotion.setter
    def _active_emotion(self, value: FusedEmotion) -> None:
        self._current_request_state().active_emotion = value

    @property
    def _active_response_policy(self) -> EmotionResponsePolicy:
        return self._current_request_state().active_response_policy

    @_active_response_policy.setter
    def _active_response_policy(self, value: EmotionResponsePolicy) -> None:
        self._current_request_state().active_response_policy = value

    @property
    def _active_text_emotion(self) -> EmotionSignal | None:
        return self._current_request_state().active_text_emotion

    @_active_text_emotion.setter
    def _active_text_emotion(self, value: EmotionSignal | None) -> None:
        self._current_request_state().active_text_emotion = value

    @property
    def _active_audio_emotion(self) -> EmotionSignal | None:
        return self._current_request_state().active_audio_emotion

    @_active_audio_emotion.setter
    def _active_audio_emotion(self, value: EmotionSignal | None) -> None:
        self._current_request_state().active_audio_emotion = value

    @property
    def _memory_prompt(self) -> str | None:
        return self._current_request_state().memory_prompt

    @_memory_prompt.setter
    def _memory_prompt(self, value: str | None) -> None:
        self._current_request_state().memory_prompt = value

    async def stream_chat(self, request: ChatRequest):
        token: Token[_PipelineRequestState | None] = self._request_state.set(
            _PipelineRequestState(
                active_emotion=self._default_request_state.active_emotion,
                active_response_policy=self._default_request_state.active_response_policy,
            )
        )
        try:
            async with SSEClosing(self._stream_chat(request)) as events:
                async for event in events:
                    yield event
        finally:
            self._request_state.reset(token)

    async def _stream_chat(self, request: ChatRequest):
        start = perf_counter()
        self._current_request_state().answer_started_at = datetime.now(UTC)
        self._active_guide_loop_data.set(None)
        self._active_retrieval_runtime.set({})
        request_epoch = await self.visibility_service.read_epoch() if self.visibility_service is not None else None
        faq_epoch = getattr(self.faq_matcher, "knowledge_epoch", None)
        if request_epoch is not None and faq_epoch is not None and faq_epoch != request_epoch:
            yield StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
            return
        context = await self.request_context_resolver.resolve(request)
        self._active_emotion = context.fused_emotion
        self._active_response_policy = context.response_policy
        self._active_text_emotion = context.text_emotion
        self._active_audio_emotion = context.audio_emotion
        self._memory_prompt = context.memory_prompt
        if context.error_code is not None:
            yield StreamEvent(
                type="error",
                data={"code": context.error_code, "message": context.error_message},
            )
            return
        resolved = context.resolved
        audience = context.audience
        confirmed_visual_title = context.confirmed_visual_title
        query_context = context.query_context
        assert query_context is not None
        vision = request.vision_context
        intent_decision = query_context.intent_decision

        clarification_answer = resolved.clarification
        session = getattr(self.knowledge_repository, "session", None)
        if (clarification_answer is None and session is not None
                and (resolved.scope is None or resolved.scope.is_empty())):
            clarification_answer = await AmbiguousSubjectResolver(
                session
            ).clarification(request.query, resolved.scope)
        if clarification_answer is None and _requires_unconfirmed_visual_confirmation(
            request,
            resolved,
            confirmed_visual_title,
        ):
            clarification_answer = _UNCONFIRMED_VISUAL_LOCATION_REPLY
        navigation_query = is_navigation_query(request.query)
        reviewed_fact = resolve_reviewed_fact(
            request.query, resolved, self.reviewed_fact_entry_ids,
        )
        fact_need = reviewed_fact if isinstance(reviewed_fact, ReviewedFactNeed) else None
        if clarification_answer is None and isinstance(reviewed_fact, str):
            clarification_answer = reviewed_fact

        guide_loop_result = None
        live_inventory_query = requires_live_inventory(request.query)
        skip_guide_loop = bool(
            clarification_answer is not None
            or live_inventory_query
            or fact_need is not None
            or navigation_query
            or intent_decision.intent == "static_route"
            or is_comparison_query(request.query)
            or (resolved.scope is not None and len(resolved.scope.entry_ids) > 1)
        )
        if not skip_guide_loop and self.guide_loop_session is not None and request.guide_loop is not None:
            from app.services.guide_loop.publication import resolve_public_answer
            guide_loop_result = await resolve_public_answer(
                self.guide_loop_session, poi_id=request.guide_loop.poi_id, query=request.query,
            )
        elif (not skip_guide_loop and self.guide_loop_session is not None
              and self.guide_loop_visitor_enabled
              and resolved.scope and resolved.selection.mode == "attraction"
              and resolved.selection.attraction_id is not None
              and (
                  resolved.scope.source_entry_id == resolved.selection.attraction_id
                  or (
                      resolved.scope.source_entry_id is None
                      and resolved.scope.subject_entry_id == resolved.selection.attraction_id
                      and not resolved.scope.entry_ids
                  )
              )):
            from app.services.guide_loop.publication import resolve_visitor_answer
            guide_loop_result = await resolve_visitor_answer(
                self.guide_loop_session, entry_id=resolved.selection.attraction_id, query=request.query,
                guidematch_gate=self.answer_knowledge_path_resolver.guidematch_gate,
            )
        if guide_loop_result is not None:
            self._active_guide_loop_data.set({
                "guide_loop": {
                    "decision": guide_loop_result.get("decision"),
                    "revision_id": guide_loop_result.get("revision_id"),
                    "check_id": guide_loop_result.get("check_id"),
                }
            })
        context_event = resolved.to_event_data()
        if guide_loop_result is not None:
            context_event["guide_loop"] = {
                "decision": guide_loop_result["decision"],
                "revision_id": guide_loop_result.get("revision_id"),
                "check_id": guide_loop_result.get("check_id"),
            }
        yield StreamEvent(type="context", data=context_event)
        yield StreamEvent(
            type="emotion",
            data={
                **self._active_emotion.to_dict(),
                "response_strategy": self._active_response_policy.label.value,
                "avatar_emotion": self._active_response_policy.avatar_emotion,
            },
        )

        retrieval_query = query_context.retrieval_query
        normalized_query = query_context.normalized_query
        normalized_query = self.evolution_policy.rewrite_query(
            normalized_query, active_subject=resolved.active_subject
        )
        retrieval_scope = self.evolution_policy.scope(
            resolved.scope, subject_entry_id=resolved.selection.attraction_id
        )
        if fact_need is not None:
            retrieval_scope = RetrievalScope(subject_entry_id=fact_need.subject_id)
        if guide_loop_result and guide_loop_result["decision"] in {"answer", "clarify", "unavailable"}:
            async with SSEClosing(self.fast_path_answer_factory.events(
                request=request, normalized_query=normalized_query,
                answer=guide_loop_result["answer"], sources=guide_loop_result.get("sources", []),
                hit_level=f"guide_loop_{guide_loop_result['decision']}", start=start,
                resolved=resolved, response_policy=self._active_response_policy, expected_epoch=request_epoch,
            )) as answer_events:
                async for event in answer_events:
                    yield event
            return
        yield StreamEvent(
            type="intent",
            data={
                "intent": intent_decision.intent,
                "confidence": intent_decision.confidence,
                "matched_keywords": list(intent_decision.matched_keywords),
            },
        )

        if clarification_answer is not None:
            async with SSEClosing(
                self.fast_path_answer_factory.events(
                    request=request,
                    normalized_query=normalized_query,
                    answer=clarification_answer,
                    sources=[],
                    hit_level="rag_insufficient",
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return

        # FAQ, GuideLoop and cached answers also use published static facts.
        # A real-time remaining stock count cannot be certified by any of
        # these paths, so enforce the same no-source decision before routing.
        if live_inventory_query:
            async with SSEClosing(
                self.no_evidence_answer_handler.events(
                    request=request,
                    normalized_query=normalized_query,
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return

        deterministic_answer = None if fact_need else await self.deterministic_answer_resolver.resolve(
            request,
            vision_present=confirmed_visual_title is not None,
            intent=intent_decision.intent,
        )
        if deterministic_answer is not None:
            if deterministic_answer.status_text is not None:
                yield StreamEvent(type="status", data={"text": deterministic_answer.status_text})
            async with SSEClosing(
                self.fast_path_answer_factory.events(
                    request=request,
                    normalized_query=normalized_query,
                    answer=deterministic_answer.answer,
                    sources=deterministic_answer.sources,
                    hit_level=deterministic_answer.hit_level,
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return
        cache_key = build_selection_cache_key(
            normalized_query,
            resolved.selection,
            answer_namespace=self.answer_cache_namespace,
            audience=audience,
            persona=request.persona,
            original_query=request.query,
        )
        yield StreamEvent(type="status", data={"text": "正在查找答案..."})

        scoped_attraction = resolved.scope is not None and bool(
            resolved.scope.entry_ids or resolved.scope.subject_entry_id is not None
        )
        scoped_faq_match = (
            fact_need is None
            and scoped_attraction
            and resolved.scope is not None
            and resolved.scope.source_entry_id is None
            and resolved.scope.subject_entry_id is not None
            and bool(self.faq_matcher.match(normalized_query).is_hit)
        )
        # Text-only reuse paths do not establish that their evidence was
        # approved for the requested fact, conditions, and publication.
        if fact_need:
            knowledge_path = AnswerKnowledgePathResolution(faq_path=None, cache_allowed=False, cached_answer=None)
        else:
            knowledge_path = await self.answer_knowledge_path_resolver.resolve(
                normalized_query=normalized_query,
                audience=audience,
                persona=request.persona,
                vision_present=vision is not None,
                scoped_attraction=scoped_attraction,
                memory_prompt=self._memory_prompt,
                neutral=self._active_emotion.label == EmotionLabel.NEUTRAL,
                cache_key=cache_key,
                epoch=request_epoch,
                epoch_is_current=lambda: self._epoch_is_current(request_epoch),
            )
        faq_path = knowledge_path.faq_path
        faq_documents = faq_path.documents if faq_path is not None else None
        faq_sources = faq_path.sources if faq_path is not None else []
        if faq_path is not None and faq_path.answer is not None:
            if not await self._epoch_is_current(request_epoch):
                yield StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
                return
            async with SSEClosing(
                self.fast_path_answer_factory.events(
                    request=request,
                    normalized_query=normalized_query,
                    answer=faq_path.answer,
                    sources=faq_path.sources,
                    hit_level=faq_path.hit_level,
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return

        if knowledge_path.cache_allowed is None:
            raise RuntimeError("direct FAQ answers must finish before cache routing")
        cache_allowed = knowledge_path.cache_allowed
        cached = knowledge_path.cached_answer
        if cached is not None and cached.stale:
            yield StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
            return
        if cached is not None:
            if cached.answer is None:
                raise RuntimeError("current cached answer is missing its resolved text")
            async with SSEClosing(
                self.fast_path_answer_factory.events(
                    request=request,
                    normalized_query=normalized_query,
                    answer=cached.answer,
                    sources=cached.sources,
                    hit_level="cache",
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return

        # A selected attraction is an exact source boundary for FAQ-backed
        # retrieval. Keep subject scope for relationship expansion elsewhere;
        # never let the FAQ path silently broaden it to unrelated entries.
        if (
            scoped_faq_match
            and retrieval_scope is not None
            and retrieval_scope.source_entry_id is None
            and retrieval_scope.subject_entry_id is not None
            and not retrieval_scope.entry_ids
        ):
            retrieval_scope = RetrievalScope(
                source_entry_id=retrieval_scope.subject_entry_id,
                category=retrieval_scope.category,
                reject_cross_scope=True,
            )

        async def reviewed_excerpts(documents):
            if fact_need is None or session is None:
                return []
            return await fact_need.excerpts(session, documents)

        evidence_run = StreamEvidenceRun(
            rag_service=self.rag_service,
            query=retrieval_query,
            normalized_query=normalized_query,
            scope=retrieval_scope,
            faq_documents=faq_documents,
            faq_sources=faq_sources,
            epoch_is_current=lambda: self._epoch_is_current(request_epoch),
            top_k=self.evolution_policy.top_k(),
            filter_documents=reviewed_excerpts if fact_need else None,
        )
        async with SSEClosing(evidence_run.events()) as evidence_events:
            async for event in evidence_events:
                yield event
        evidence_outcome = evidence_run.outcome
        if evidence_outcome is None:
            raise RuntimeError("evidence selection ended without an outcome")
        if evidence_outcome.error_event is not None:
            return
        documents = evidence_outcome.documents
        sources = evidence_outcome.sources
        if faq_documents is None:
            # The prompt builder may send fewer documents than retrieval found.
            # Persist only the candidate numbers that could occur in the prompt.
            max_documents = getattr(getattr(self.llm_service, "prompt_builder", None), "max_documents", None)
            if isinstance(max_documents, int):
                sources = sources[:max_documents]
        reranker = getattr(self.rag_service, "reranker", None)
        self._active_retrieval_runtime.set({
            "path": getattr(self.rag_service, "last_mode", "repository"),
            "candidate_k": getattr(self.rag_service, "candidate_k", None),
            "last_mode": getattr(self.rag_service, "last_mode", "repository"),
            "last_reranker_mode": getattr(self.rag_service, "last_reranker_mode", None),
            "reranker_mode": getattr(reranker, "last_mode", None),
            "document_count": len(documents),
            "retrieval_executed": True,
            "cache_hit": False,
        })

        if not documents:
            async with SSEClosing(
                self.no_evidence_answer_handler.events(
                    request=request,
                    normalized_query=normalized_query,
                    start=start,
                    resolved=resolved,
                    response_policy=self._active_response_policy,
                    expected_epoch=request_epoch,
                )
            ) as answer_events:
                async for event in answer_events:
                    yield event
            return

        # FAQ 走 LLM 改写时保留可观测的命中来源，便于与纯 FAQ 快路径区分。
        llm_hit_level = faq_path.hit_level if faq_documents is not None and faq_path is not None else "rag"
        answer_context = StreamAnswerContext(
            request=request,
            documents=documents,
            audience=audience,
            memory=None if fact_need else self._memory_prompt,
            confirmed_visual_title=confirmed_visual_title,
            vision_context_present=vision is not None and resolved.resolution_source != "query",
            faq_documents_present=faq_documents is not None,
            cache_allowed=cache_allowed,
            llm_hit_level=llm_hit_level,
            fallback_hit_level=f"{llm_hit_level}_llm_fallback",
            faq_answer=faq_path.source_answer if faq_path is not None else "",
            faq_sources=faq_sources,
            normalized_query=normalized_query,
            sources=sources,
            expected_epoch=request_epoch,
            start=start,
            cache_key=cache_key,
            resolved=resolved,
        )
        async with SSEClosing(self.stream_answer_orchestrator.events(answer_context)) as answer_events:
            async for event in answer_events:
                yield event

    async def _build_static_route_answer(self, request: ChatRequest) -> tuple[str, list[dict]] | None:
        """保留旧调用入口，将静态路线回答委托给独立业务节点。"""
        return await self.route_fast_path.build_answer(request)

    async def _epoch_is_current(self, expected_epoch: int | None) -> bool:
        if expected_epoch is None or self.visibility_service is None:
            return True
        return await self.visibility_service.read_epoch() == expected_epoch

    async def _persist_interaction(
        self,
        *,
        session_id: str,
        raw_query: str,
        normalized_query: str,
        answer: str,
        sources: list[dict],
        hit_level: str,
        latency_ms: int,
        request: ChatRequest,
        active_subject: str | None = None,
        answer_completion: str | None = None,
    ) -> int:
        """Persist every completed branch before exposing its completion event."""
        state = self._current_request_state()
        chat_log_id = await self.chat_interaction_persister.persist(
            session_id=session_id,
            raw_query=raw_query,
            normalized_query=normalized_query,
            answer=answer,
            sources=sources,
            hit_level=hit_level,
            latency_ms=latency_ms,
            request=request,
            active_subject=active_subject,
            text_emotion=state.active_text_emotion,
            audio_emotion=state.active_audio_emotion,
            fused_emotion=state.active_emotion,
            response_policy=state.active_response_policy,
            answer_completion=answer_completion,
            answer_provider=self.llm_provider_name,
            answer_started_at=state.answer_started_at,
        )
        if self.evolution_recorder is not None:
            try:
                await self.evolution_recorder.record_interaction(
                    chat_log_id=chat_log_id,
                    session_id=session_id,
                    raw_query=raw_query,
                    normalized_query=normalized_query,
                    answer=answer,
                    sources=sources,
                    hit_level=hit_level,
                    latency_ms=latency_ms,
                    guide_runtime=self._active_guide_loop_data.get() or {},
                    retrieval_runtime=self._active_retrieval_runtime.get() or {},
                    scope={"active_subject": active_subject},
                    knowledge_epoch=getattr(self.evolution_policy, "knowledge_epoch", None),
                    cost_micros=0,
                    cache_hit=hit_level == "cache",
                    fallback_used=(
                        "fallback" in hit_level
                        or hit_level in {"rag_insufficient", "pipeline_error"}
                    ),
                )
            except Exception:
                session = getattr(self.evolution_recorder, "session", None)
                rollback = getattr(session, "rollback", None)
                if callable(rollback):
                    try:
                        await rollback()
                    except Exception:
                        logger.exception("Could not rollback failed evolution sample transaction.")
                logger.exception("Dynamic evolution sample recording failed; preserving chat completion.")
        return chat_log_id

    @staticmethod
    def _done_event(
        *,
        chat_log_id: int,
        hit_level: str,
        total_ms: int,
        degraded: bool = False,
        provider: str = "local",
        completion: str = "complete",
    ) -> StreamEvent:
        return StreamEvent(
            type="done",
            data={
                "chat_log_id": chat_log_id,
                "hit_level": hit_level,
                "total_ms": total_ms,
                "degraded": degraded,
                "provider": provider,
                "completion": completion,
            },
        )

    @staticmethod
    def _build_audio_event(
        text: str,
        base64_audio: str,
        duration_ms: int,
        provider: str = "unknown",
    ) -> StreamEvent:
        return build_speech_audio_event(
            text,
            base64_audio,
            duration_ms,
            provider,
            viseme_timeline_builder=build_speech_viseme_timeline,
        )

    @staticmethod
    def _build_viseme_timeline(text: str, duration_ms: int) -> list[dict]:
        return build_speech_viseme_timeline(text, duration_ms)

    @staticmethod
    def _words_to_viseme_timeline(words: list[dict]) -> list[dict]:
        return build_words_viseme_timeline(words)

    def _handle_streaming_tts_event(self, tts_event) -> list[StreamEvent]:
        return adapt_streaming_tts_event(
            tts_event,
            avatar_emotion=self._active_response_policy.avatar_emotion,
            word_viseme_timeline_builder=build_words_viseme_timeline,
        )

    def _answer_emotion(self, hit_level: str | None, source_count: int) -> str:
        """根据回答路径决定数字人情感"""
        if self._active_emotion.label != EmotionLabel.NEUTRAL:
            return self._active_response_policy.avatar_emotion
        if hit_level is None and source_count == 0:
            return "apology"
        if hit_level and hit_level.startswith("faq_"):
            return "happy"
        if hit_level == "rag_evidence" and source_count >= 2:
            return "happy"
        if hit_level == "rag_evidence":
            return "speaking"
        if hit_level == "stub" or hit_level == "fallback":
            return "apology"
        return "speaking"

    def _emotion_aware_query(self, query: str) -> str:
        if self._active_emotion.label == EmotionLabel.NEUTRAL:
            return query
        return (
            f"{query}\n\n"
            f"[服务表达要求：{self._active_response_policy.prompt_guidance} "
            "只调整表达和信息优先级，不要声称看见或诊断了游客情绪。]"
        )

    @staticmethod
    def _coerce_llm_event(item: LLMStreamEvent | str) -> LLMStreamEvent:
        if isinstance(item, LLMStreamEvent):
            return item
        return LLMStreamEvent(type="content", text=str(item))

    @staticmethod
    def _ensure_inline_citations(answer: str, sources: list[dict]) -> str:
        # Retrieval sources remain available in the sources event and chat log.
        # Adding citation markers here would assert support that was not checked.
        return answer

    def _followup_event(self, resolved: ResolvedInteraction) -> StreamEvent:
        return StreamEvent(
            type="followups",
            data={"items": self.followup_suggestions.generate(resolved)},
        )


_UNCONFIRMED_VISUAL_LOCATION_REPLY = (
    "当前图片里的景点身份还没有确认，无法仅凭未确认照片判断位置、路线或如何前往。"
    "请先确认或选择具体景点后再提问。"
)
_PHOTO_REFERENCE_MARKERS = (
    "照片", "图片", "图中", "图里", "这张图", "这张照片", "拍的", "相片",
)
_VISUAL_REFERENCE_MARKERS = _PHOTO_REFERENCE_MARKERS + (
    "这里", "这儿", "这边", "这个景点", "这个建筑", "这个地方", "这是",
    "它在", "它是", "它", "这座", "那边",
)
_VISUAL_LOCATION_MARKERS = (
    "哪里", "哪儿", "在哪", "哪个景点", "哪一个景点", "什么景点", "什么地方",
    "哪座", "哪栋", "什么建筑", "是哪", "怎么走", "怎么去", "怎么到",
    "怎么前往", "如何走", "如何去", "如何到", "导航", "位置", "方向",
    "入口", "出口", "路线",
)


def _requires_unconfirmed_visual_confirmation(request, resolved, confirmed_visual_title) -> bool:
    if request.vision_context is None or confirmed_visual_title is not None:
        return False
    query = request.query or ""
    explicit_photo_reference = any(marker in query for marker in _PHOTO_REFERENCE_MARKERS)
    if (
        not explicit_photo_reference
        and resolved.resolution_source == "query"
        and resolved.scope is not None
        and bool(resolved.scope.entry_ids)
    ):
        return False
    if not any(marker in query for marker in _VISUAL_REFERENCE_MARKERS):
        return False
    return any(marker in query for marker in _VISUAL_LOCATION_MARKERS)
