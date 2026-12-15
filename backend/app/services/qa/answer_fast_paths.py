from __future__ import annotations

from dataclasses import dataclass
import re

from app.services.llm.prompt_builder import evidence_id_for, get_audience_style
from app.services.qa.answer_styler import polish_answer
from app.services.qa.faq_matcher import FAQMatchResult
from app.services.rag.base import RetrievedDocument

_SCHEDULE_TERMS = (
    "开放时间", "营业时间", "演出时间", "什么时候开放", "几点开放", "几点开门", "几点关门",
)
_TICKET_TERMS = ("门票价格", "门票多少钱", "票价", "半价票", "免费入园")


@dataclass(slots=True)
class FAQPathDecision:
    answer: str | None
    source_answer: str
    sources: list[dict]
    documents: list[RetrievedDocument] | None
    hit_level: str


def _faq_sources(match: FAQMatchResult) -> list[dict]:
    return [
        {
            "evidence_id": evidence_id_for(index),
            "title": "FAQ",
            "snippet": match.answer[:80],
            "source": source,
        }
        for index, source in enumerate(match.sources, start=1)
    ]


def _styled_faq_sources(match: FAQMatchResult) -> list[dict]:
    sources = _faq_sources(match)
    if not sources:
        # A styled FAQ answer still needs prompt evidence; name that single
        # unannotated document so SSE sources and prompt ids stay identical.
        return [
            {
                "evidence_id": evidence_id_for(1),
                "title": "FAQ",
                "snippet": match.answer[:80],
                "source": "常见问题资料（未标注来源）",
            }
        ]
    return [
        {**source, "source": source["source"].strip() or "未标注来源"}
        for source in sources
    ]


def _faq_documents(match: FAQMatchResult, sources: list[dict]) -> list[RetrievedDocument]:
    """Build one document per emitted source so evidence ids line up 1:1."""
    return [
        RetrievedDocument(
            title="常见问题资料",
            content=match.answer,
            snippet=match.answer,
            source=source_info["source"].strip() or "未标注来源",
            score=1.0,
        )
        for source_info in sources
    ]


def resolve_faq_path(
    match: FAQMatchResult | None,
    *,
    audience: str | None,
    persona: str,
) -> FAQPathDecision | None:
    """Resolve an FAQ hit into a zero-LLM answer or one evidence document per source."""
    if match is None or not match.is_hit:
        return None

    sources = _faq_sources(match)
    if get_audience_style(audience):
        styled_sources = _styled_faq_sources(match)
        documents = _faq_documents(match, styled_sources)
        return FAQPathDecision(
            answer=None,
            source_answer=match.answer,
            sources=styled_sources,
            documents=documents,
            hit_level=f"faq_{match.level}_styled",
        )

    return FAQPathDecision(
        answer=polish_answer(match.answer, persona, sources),
        source_answer=match.answer,
        sources=sources,
        documents=None,
        hit_level=f"faq_{match.level}",
    )


def shared_cache_allowed(
    *,
    vision_present: bool,
    memory_prompt: str | None,
    neutral: bool,
) -> bool:
    """Shared answers cannot cross personalized or multimodal request context."""
    return not vision_present and memory_prompt is None and neutral


def resolve_unverified_schedule_answer(query: str) -> str | None:
    # Cover natural closing-time questions without treating a historical
    # question such as “大佛建于哪一年” as an operational schedule query.
    closing_question = bool(re.search(r"(?:开放|营业|开门|关门).{0,8}(?:到几点|几点结束|几点关闭|几点关门)", query))
    if not closing_question and not any(term in query for term in _SCHEDULE_TERMS):
        return None
    return "目前无法核实最新开放或演出时间，请以景区当日官方公告或现场咨询为准。"


def resolve_ticket_answer(query: str) -> str | None:
    ticket_discount = "优惠政策" in query and any(term in query for term in ("门票", "购票", "票务"))
    if not ticket_discount and not any(term in query for term in _TICKET_TERMS):
        return None
    return "目前无法核实最新票价和优惠条件，请以相关官方票务信息或现场咨询为准。"
