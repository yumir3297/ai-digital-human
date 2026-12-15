"""Isolated snapshot-only evaluation pipeline, not a production RAG benchmark."""
from __future__ import annotations

from types import SimpleNamespace

from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guide_evaluation_prompt_observer import EvaluationPromptObserver
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.pipeline import QAPipeline
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.tts.stub import StubTTSService


class _NoCache:
    async def get(self, key):
        return None

    async def set(self, key, answer, sources, expires_at):
        return None

    async def invalidate(self, key=None):
        return None


class _NoChatLog:
    async def create(self, **kwargs):
        return SimpleNamespace(id=None, **kwargs)


class _Selector:
    async def resolve(self, query, selection, context):
        selected = selection or SelectionContext()
        return ResolvedInteraction(selection=selected,
            scope=RetrievalScope(source_entry_id=selected.attraction_id),
            resolution_source="selection", active_subject=None)


class _Snapshots:
    def __init__(self, snapshots):
        self.snapshots = snapshots

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        return [RetrievedDocument(title=s.title, source=s.source, content=s.content, snippet=s.content,
                    entry_id=s.reference.entry_id, revision_id=s.reference.revision_id, chunk_id=s.reference.chunk_id)
                for s in self.snapshots if scope is None or scope.source_entry_id is None
                or s.reference.entry_id == scope.source_entry_id][:top_k]


def build_isolated_evaluation_pipeline(snapshots, *, settings, client):
    """Use explicit HTTP client and inert storage; no production repos or cache.

    All selected snapshots are returned in order, not ranked by relevance.
    This bypasses production FAQ, retrieval, selection and conversation memory.
    Ordinary application logging still applies; configure it appropriately.
    Sending snapshots to a configured provider requires explicit authorization.
    """
    if client is None:
        raise ValueError("an explicitly managed HTTP client is required")
    llm = OpenAICompatibleLLMService(settings, client=client)
    observer = EvaluationPromptObserver(llm.prompt_builder, snapshots)
    llm.prompt_builder = observer
    pipeline = QAPipeline(query_rewriter=type("Identity", (), {"rewrite": lambda self, text, _ctx=None: text})(),
        faq_matcher=FAQMatcher(), qa_cache=QACache(_NoCache(), ttl_seconds=60),
        rag_service=_Snapshots(snapshots), llm_service=llm, tts_service=StubTTSService(),
        avatar_service=StubAvatarService(), chat_log_repository=_NoChatLog(),
        guided_selector=_Selector(), followup_suggestions=FollowUpSuggestionService(),
        llm_provider_name=settings.llm_provider)
    return pipeline, observer
