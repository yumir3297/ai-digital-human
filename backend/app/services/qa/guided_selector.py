from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal

from app.models.knowledge import KnowledgeEntry
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.schemas.chat import ConversationContext
from app.schemas.selection import SelectionContext
from app.services.qa.intent_router import COMPARISON_MARKERS, is_comparison_query
from app.services.qa.request_profile import _LINGSHAN_ATTRACTIONS
from app.services.qa.reviewed_fact_evidence import is_single_locker_question, may_ask_locker_location
from app.services.rag.base import RetrievalScope


ResolutionSource = Literal["query", "selection", "history", "default"]

MAX_MULTI_ATTRACTION_TARGETS = 5

_INCOMPLETE_TARGET_REPLY = (
    "当前已发布景点资料不足：问题中部分景点缺失、未发布或已撤回，无法完整核对。"
    "请确认景点名称或选择当前已发布的景点后重试。"
)
_INCOMPLETE_COMPARISON_REPLY = (
    "当前已发布景点资料不足，无法确认问题中全部比较对象是否完整（可能缺失或已撤回）。"
    "请确认要比较的景点名称后重试。"
)
_AMBIGUOUS_ATTRACTION_REPLY = "有多个已发布景点使用这个名称，请确认你指的是哪一处。"
_AMBIGUOUS_HISTORY_REPLY = "前文提到了多个景点，请确认你问的是哪一处的寄存地点。"
_COMPARISON_LIMIT_REPLY = (
    "当前已发布资料不足：问题一次提到 {count} 个景点，超过单次可完整核对的 {limit} 个上限，"
    "无法保证比较完整。请缩小到 {limit} 个以内再提问。"
)

_LEADING_COMPARE_RE = re.compile(
    r"^(?:(?:请问|请|帮我|麻烦|能不能|可以|我想|想要|要)\s*)*"
    r"(?:比较|对比)(?:一下|下|分析)?\s*[：:]?\s*"
)
_OPERAND_SEPARATOR_RE = re.compile(
    r"[、,，；;]|以及|还有|还是|或者|及|和|与|跟|同|加|比(?!如|较|起|方)"
)
_COORDINATOR_RE = re.compile(r"以及|还有|还是|或者|加上|及|和|与|跟|、|加")
_COORDINATED_PREDICATE_RE = re.compile(
    r"分别|各自|都|在哪|位置|怎么走|怎么去|如何去|介绍|讲讲|说说|"
    r"有什么|有哪些|是什么|哪个好|哪个更|区别|差异|对比|比较|[？?。！!，,；;]"
)
_COORDINATED_PREFIX_RE = re.compile(r"^(?:(?:请问|请|帮我|麻烦|介绍一下|介绍|讲讲|说说|比较|对比|一下)\s*)+")
_RELATIONAL_FRAGMENT_RE = re.compile(
    r"^(?:(?:它|他|她|这里|那里|该景点|这个景点)(?:的|所在的|周边的|周围的|附近的|所在).+|"
    r"(?:周边|附近)(?:的?.+)?|"
    r"(?:历史|文化|特色|建筑|交通|故事|位置|背景|风景|景色|环境|开放时间|门票|路线))$"
)
_RELATION_QUESTION_RE = re.compile(r"^[^，,。！？?]{1,20}(?:的关系|之间的关系|有何关系|有什么关系)")
_PERSON_ACTION_RE = re.compile(r"^(?:我|我们|游客|家人|朋友|孩子|父母|老人)(?:一起|一同)?(?:拍照|合影|留影)")
_COMMA_CLAUSE_RE = re.compile(
    r"^(?:我|我们|请|能否|可以|想|适合|拍照|合影|推荐|规划|它|这里|那里|这个|这座|"
    r"是否|怎么|如何|什么时候|为什么|有|是|位于|带|离|乘车|坐车|门票|票价|开放时间|营业时间|"
    r"先|再|然后|别|不要|如果|若|缺资料|同行者|另一个|"
    r"(?:包|行李)(?:可以|能)?(?:存|寄存)(?:在)?(?:哪里|哪儿|何处|哪[？?。]?$))"
)
_CLAUSE_BOUNDARY_RE = re.compile(r"[：:。！？?！；;\n]")
_COORDINATION_END_RE = re.compile(r"分别|各自|有什么|有哪些|有多少")
_TRAILING_COMPARE_PARTICLES_RE = re.compile(
    r"(?:的|之|相比|比起来|比较|对比)\s*$"
)
_OPERAND_END_MARKERS = tuple(
    marker for marker in COMPARISON_MARKERS if marker not in {"比较", "对比"}
) + ("比较", "对比")
_KNOWN_ATTRACTION_TERMS = tuple(
    term for term in _LINGSHAN_ATTRACTIONS if term not in {"灵山", "灵山胜境"}
)

TOPIC_CATEGORY_MAP = {
    "attractions": "景点信息",
    "history": "历史文化",
    "routes": "游览路线",
    "family": "游览路线",
    "practical": "实用贴士",
    "dining": "实用贴士",
}


def build_selection_cache_key(
    normalized_query: str,
    selection: SelectionContext,
    *,
    answer_namespace: str = "default",
    audience: str | None = None,
    persona: str | None = None,
    original_query: str | None = None,
) -> str:
    """问答缓存键。

    audience 与 persona 都会影响模型生成，必须共同入键。
    未指定与 adult 视为同一档（adult 不加风格块），避免同义键分叉。
    """
    payload = {
        "query": normalized_query,
        "original_query": original_query,
        "mode": selection.mode,
        "attraction_id": selection.attraction_id,
        "topic_key": selection.topic_key,
        "route_id": selection.route_id,
        "audience": audience or "adult",
        "persona": persona,
        "answer_namespace": answer_namespace,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    # Older caches may contain answers based on a vector outside the requested scope.
    return f"qa:v9:{hashlib.sha256(serialized.encode('utf-8')).hexdigest()}"


@dataclass(frozen=True, slots=True)
class ResolvedInteraction:
    selection: SelectionContext
    scope: RetrievalScope | None
    resolution_source: ResolutionSource
    active_subject: str | None
    warnings: tuple[str, ...] = ()
    clarification: str | None = None

    def to_event_data(self) -> dict:
        return {
            "selection": self.selection.model_dump(mode="json"),
            "conversation_context": {
                "last_subject": self.active_subject,
                "history_summary": None,
            },
            "resolution_source": self.resolution_source,
            "warnings": list(self.warnings),
        }


class GuidedSelectionResolver:
    def __init__(
        self,
        knowledge_repository: KnowledgeRepository,
        quick_topic_repository: QuickTopicRepository,
        route_repository: RouteRepository,
        *,
        reviewed_locker_entry_ids: tuple[int, ...] = (),
        reviewed_activity_entry_ids: tuple[int, ...] = (),
    ) -> None:
        self.knowledge_repository = knowledge_repository
        self.quick_topic_repository = quick_topic_repository
        self.route_repository = route_repository
        self.reviewed_locker_entry_ids = frozenset(reviewed_locker_entry_ids)
        self.reviewed_entry_ids = self.reviewed_locker_entry_ids.union(reviewed_activity_entry_ids)

    async def resolve(
        self,
        query: str,
        selection: SelectionContext | None,
        context: ConversationContext | None = None,
    ) -> ResolvedInteraction:
        requested = selection or SelectionContext()
        attractions = await self.knowledge_repository.list_by_category("景点信息")
        published_mentions = self._find_attraction_mentions(
            query, attractions, retain_shared_spans_for=self.reviewed_entry_ids,
        )
        explicit_attractions = self._unique_mentioned_entries(published_mentions)
        explicit_attraction = explicit_attractions[0] if explicit_attractions else None
        selected_attraction = await self._validate_attraction(requested.attraction_id)
        selected_topic = await self._validate_topic(requested.topic_key)
        selected_route = await self._validate_route(requested.route_id)
        warnings = self._validation_warnings(
            requested,
            selected_attraction=selected_attraction,
            selected_topic=selected_topic,
            selected_route=selected_route,
        )

        clarification, clarification_warnings = await self._multi_target_clarification(
            query,
            attractions,
            published_mentions,
        )
        if clarification is not None:
            warnings.extend(clarification_warnings)
            resolved = self._selection_from(
                requested,
                mode="free_chat",
                attraction_id=None,
                topic_key=selected_topic.key if selected_topic is not None else None,
                route_id=None,
            )
            return ResolvedInteraction(
                selection=resolved,
                scope=None,
                resolution_source="query",
                active_subject=None,
                warnings=tuple(warnings),
                clarification=clarification,
            )

        if explicit_attraction is not None:
            if selected_attraction is not None and (
                len(explicit_attractions) > 1
                or selected_attraction.id != explicit_attraction.id
            ):
                warnings.append("query_entity_overrode_selection")
            if len(explicit_attractions) > 1:
                resolved = self._selection_from(
                    requested,
                    mode="free_chat",
                    attraction_id=None,
                    topic_key=selected_topic.key if selected_topic is not None else None,
                    route_id=None,
                )
                return ResolvedInteraction(
                    selection=resolved,
                    scope=RetrievalScope(source_entry_ids=tuple(item.id for item in explicit_attractions)),
                    resolution_source="query",
                    active_subject=None,
                    warnings=tuple(warnings),
                )
            resolved = self._selection_from(
                requested,
                mode="attraction",
                attraction_id=explicit_attraction.id,
                topic_key=selected_topic.key if selected_topic is not None else None,
                route_id=None,
            )
            return ResolvedInteraction(
                selection=resolved,
                # An attraction named in the current turn is an explicit
                # source boundary.  Keep subject scope for follow-up/history
                # turns, where related evidence may still be expanded.
                scope=RetrievalScope(source_entry_id=explicit_attraction.id),
                resolution_source="query",
                active_subject=explicit_attraction.title,
                warnings=tuple(warnings),
            )

        selected_result = await self._resolve_valid_selection(
            requested,
            selected_attraction=selected_attraction,
            selected_topic=selected_topic,
            selected_route=selected_route,
            warnings=warnings,
        )
        if selected_result is not None:
            return selected_result

        history_mentions = self._find_attraction_mentions(
            context.last_subject if context else None, attractions, retain_shared_spans_for=self.reviewed_entry_ids,
        )
        history_spans = {(start, end) for _entry, start, end in history_mentions}
        same_name = len(history_spans) != len(history_mentions)
        history_ids = {entry.id for entry, _, _ in history_mentions}
        unclear_locker_subject = (len(history_ids) > 1 and not self.reviewed_locker_entry_ids.isdisjoint(history_ids)
                                  and may_ask_locker_location(query))
        if same_name or unclear_locker_subject:
            warning = "ambiguous_attraction_name" if same_name else "ambiguous_history_attraction"
            return ResolvedInteraction(
                selection=self._selection_from(
                    requested, mode="free_chat", attraction_id=None,
                    topic_key=selected_topic.key if selected_topic is not None else None, route_id=None,
                ),
                scope=None,
                resolution_source="history",
                active_subject=None,
                warnings=(*warnings, warning),
                clarification=_AMBIGUOUS_ATTRACTION_REPLY if same_name else _AMBIGUOUS_HISTORY_REPLY,
            )
        if history_mentions:
            history_attraction = history_mentions[0][0]
            resolved = self._selection_from(
                requested,
                mode="attraction",
                attraction_id=history_attraction.id,
                topic_key=selected_topic.key if selected_topic is not None else None,
                route_id=None,
            )
            return ResolvedInteraction(
                selection=resolved,
                scope=RetrievalScope(subject_entry_id=history_attraction.id),
                resolution_source="history",
                active_subject=history_attraction.title,
                warnings=tuple(warnings),
            )

        return ResolvedInteraction(
            selection=self._selection_from(
                requested,
                mode="free_chat",
                attraction_id=None,
                topic_key=selected_topic.key if selected_topic is not None else None,
                route_id=None,
            ),
            scope=None,
            resolution_source="default",
            active_subject=None,
            warnings=tuple(warnings),
        )

    async def _resolve_valid_selection(
        self,
        requested: SelectionContext,
        *,
        selected_attraction,
        selected_topic,
        selected_route,
        warnings: list[str],
    ) -> ResolvedInteraction | None:
        if requested.mode == "attraction" and selected_attraction is not None:
            resolved = self._selection_from(
                requested,
                mode="attraction",
                attraction_id=selected_attraction.id,
                topic_key=selected_topic.key if selected_topic is not None else None,
                route_id=None,
            )
            return ResolvedInteraction(
                selection=resolved,
                # A current UI selection is an explicit source boundary, just
                # like an attraction named in the query.  History-only
                # follow-ups below intentionally retain subject scope so
                # related evidence can still be expanded.
                scope=RetrievalScope(source_entry_id=selected_attraction.id),
                resolution_source="selection",
                active_subject=selected_attraction.title,
                warnings=tuple(warnings),
            )

        if requested.mode == "topic" and selected_topic is not None:
            resolved = self._selection_from(
                requested,
                mode="topic",
                attraction_id=None,
                topic_key=selected_topic.key,
                route_id=None,
            )
            category = TOPIC_CATEGORY_MAP.get(selected_topic.key)
            scope = RetrievalScope(category=category) if category else None
            return ResolvedInteraction(
                selection=resolved,
                scope=scope,
                resolution_source="selection",
                active_subject=selected_topic.label,
                warnings=tuple(warnings),
            )

        if requested.mode == "route" and selected_route is not None:
            resolved = self._selection_from(
                requested,
                mode="route",
                attraction_id=None,
                topic_key=None,
                route_id=selected_route.id,
            )
            route_entry = await self.knowledge_repository.find_route_overview(selected_route.title)
            scope = RetrievalScope(source_entry_id=route_entry.id) if route_entry is not None else RetrievalScope(category="游览路线")
            return ResolvedInteraction(
                selection=resolved,
                scope=scope,
                resolution_source="selection",
                active_subject=selected_route.title,
                warnings=tuple(warnings),
            )

        return None

    async def _validate_attraction(self, attraction_id: int | None) -> KnowledgeEntry | None:
        if attraction_id is None:
            return None
        return await self.knowledge_repository.get_attraction(attraction_id)

    async def _validate_topic(self, topic_key: str | None):
        if topic_key is None:
            return None
        return await self.quick_topic_repository.get_enabled(topic_key)

    async def _validate_route(self, route_id: str | None):
        if route_id is None:
            return None
        return await self.route_repository.get(route_id)

    @staticmethod
    def _validation_warnings(
        requested: SelectionContext,
        *,
        selected_attraction,
        selected_topic,
        selected_route,
    ) -> list[str]:
        warnings: list[str] = []
        if requested.attraction_id is not None and selected_attraction is None:
            warnings.append("invalid_attraction_id")
        if requested.topic_key is not None and selected_topic is None:
            warnings.append("invalid_topic_key")
        if requested.route_id is not None and selected_route is None:
            warnings.append("invalid_route_id")
        return warnings

    @staticmethod
    def _selection_from(
        requested: SelectionContext,
        *,
        mode: str,
        attraction_id: int | None,
        topic_key: str | None,
        route_id: str | None,
    ) -> SelectionContext:
        return SelectionContext(
            mode=mode,
            attraction_id=attraction_id,
            topic_key=topic_key,
            route_id=route_id,
            interests=requested.interests,
            audience_type=requested.audience_type,
            available_hours=requested.available_hours,
            avoid_crowded=requested.avoid_crowded,
        )

    @classmethod
    def _find_attraction_mentions(
        cls,
        text: str | None,
        attractions: list[KnowledgeEntry],
        *,
        retain_shared_spans_for: frozenset[int] = frozenset(),
    ) -> list[tuple[KnowledgeEntry, int, int]]:
        normalized = (text or "").strip().casefold()
        if not normalized:
            return []

        matches: list[tuple[int, int, int, KnowledgeEntry]] = []
        for attraction in attractions:
            raw_aliases = getattr(attraction, "aliases", "") or ""
            aliases = [item.strip() for item in str(raw_aliases).split("|") if item.strip()]
            title = getattr(attraction, "title", "") or ""
            terms = {str(title).strip(), *aliases}
            for term in terms:
                folded = term.casefold()
                if not folded:
                    continue
                start = 0
                while (position := normalized.find(folded, start)) >= 0:
                    matches.append((-len(folded), position, getattr(attraction, "id", 0), attraction))
                    start = position + 1

        if not matches:
            return []
        matches.sort(key=lambda item: (item[0], item[1], item[2] if isinstance(item[2], int) else 0))
        occupied: dict[tuple[int, int], int] = {}
        accepted: list[tuple[KnowledgeEntry, int, int]] = []
        for negative_length, position, entry_id, attraction in matches:
            end = position - negative_length
            span = (position, end)
            existing_id = occupied.get(span)
            if existing_id is not None:
                if existing_id != entry_id and (
                    existing_id in retain_shared_spans_for or entry_id in retain_shared_spans_for
                ):
                    accepted.append((attraction, position, end))
                continue
            if any(position < used_end and used_start < end for used_start, used_end in occupied):
                continue
            occupied[span] = entry_id
            accepted.append((attraction, position, end))
        return accepted

    @classmethod
    def _unique_mentioned_entries(
        cls,
        mentions: list[tuple[KnowledgeEntry, int, int]],
    ) -> list[KnowledgeEntry]:
        entries: list[KnowledgeEntry] = []
        seen_ids: set = set()
        for attraction, _start, _end in mentions:
            key = getattr(attraction, "id", None)
            if key is None:
                key = id(attraction)
            if key in seen_ids:
                continue
            seen_ids.add(key)
            entries.append(attraction)
        return entries

    @classmethod
    def _find_attractions(
        cls,
        text: str | None,
        attractions: list[KnowledgeEntry],
    ) -> list[KnowledgeEntry]:
        return cls._unique_mentioned_entries(cls._find_attraction_mentions(text, attractions))

    @classmethod
    def _find_attraction(
        cls,
        text: str | None,
        attractions: list[KnowledgeEntry],
    ) -> KnowledgeEntry | None:
        matches = cls._find_attractions(text, attractions)
        return matches[0] if matches else None

    async def _multi_target_clarification(
        self,
        query: str,
        published: list[KnowledgeEntry],
        published_mentions: list[tuple[KnowledgeEntry, int, int]],
    ) -> tuple[str | None, tuple[str, ...]]:
        unavailable_mentions = await self._unavailable_attraction_mentions(
            published,
            published_mentions,
            query,
        )
        published_entries = self._unique_mentioned_entries(published_mentions)
        comparison = is_comparison_query(query)

        if unavailable_mentions:
            return _INCOMPLETE_TARGET_REPLY, (
                "comparison_targets_incomplete",
                "withdrawn_attraction_target",
            )

        published_spans = [(start, end) for _entry, start, end in published_mentions]
        if len(set(published_spans)) != len(published_spans):
            return _AMBIGUOUS_ATTRACTION_REPLY, ("ambiguous_attraction_name",)
        missing_known_terms = self._missing_known_attraction_terms(query, published_spans)
        if missing_known_terms:
            return _INCOMPLETE_TARGET_REPLY, (
                "comparison_targets_incomplete",
                "missing_attraction_target",
            )

        if published_mentions and self._has_unverified_coordination(query, published_mentions):
            # A complete one-attraction service question can contain commas
            # without introducing a new attraction operand.
            if (len(published_entries) != 1 or published_entries[0].id not in self.reviewed_locker_entry_ids
                    or not is_single_locker_question(query, published_entries[0].title)):
                return _INCOMPLETE_TARGET_REPLY, ("missing_attraction_target",)

        if comparison:
            operand_spans = self._comparison_operand_spans(query)
            published_spans = [(start, end) for _entry, start, end in published_mentions]
            if not operand_spans or any(
                not any(start < p_end and p_start < end for p_start, p_end in published_spans)
                for start, end in operand_spans
            ):
                return _INCOMPLETE_COMPARISON_REPLY, ("comparison_targets_incomplete",)
            if len(published_entries) < 2:
                return _INCOMPLETE_COMPARISON_REPLY, ("comparison_targets_incomplete",)
            if len(published_entries) > MAX_MULTI_ATTRACTION_TARGETS:
                return _COMPARISON_LIMIT_REPLY.format(
                    count=len(published_entries),
                    limit=MAX_MULTI_ATTRACTION_TARGETS,
                ), ("comparison_exceeds_retrieval_limit",)
            return None, ()

        if len(published_entries) > MAX_MULTI_ATTRACTION_TARGETS:
            return _COMPARISON_LIMIT_REPLY.format(
                count=len(published_entries),
                limit=MAX_MULTI_ATTRACTION_TARGETS,
            ), ("comparison_exceeds_retrieval_limit",)
        return None, ()

    @staticmethod
    def _has_unverified_coordination(query, mentions) -> bool:
        """Check coordinated fragments without guessing names for unmatched text."""
        text = (query or "").strip()
        # Coordinators in the requested comparison dimensions or in separate
        # instruction clauses do not introduce another attraction operand.
        for clause in re.finditer(r"[^：:。！？?！；;\n]+", text):
            start, end = clause.span()
            clause_spans = [(left - start, right - start) for _, left, right in mentions
                            if start <= left < right <= end]
            if clause_spans and GuidedSelectionResolver._clause_has_unverified_coordination(clause[0], clause_spans):
                return True
        return False

    @staticmethod
    def _clause_has_unverified_coordination(text: str, spans: list[tuple[int, int]]) -> bool:
        boundary = _COORDINATION_END_RE.search(text, spans[0][1])
        # Retain any later named target in the same clause. A predicate after
        # the last named target ends its operand list.
        if boundary and boundary.start() >= spans[-1][1]:
            text = text[:boundary.start()]
        separators = [m for m in _COORDINATOR_RE.finditer(text)
                      if not any(m.start() < end and start < m.end() for start, end in spans)]
        # A comma can separate clauses as well as entities. Treat a nonempty,
        # noun-like fragment as ambiguous, not as a proven attraction.
        for m in re.finditer(r"[，,]", text):
            if any(m.start() < end and start < m.end() for start, end in spans):
                continue
            remainder = text[m.end():].strip()
            candidate = _COORDINATED_PREDICATE_RE.split(remainder, maxsplit=1)[0].strip()
            if not candidate or _COMMA_CLAUSE_RE.match(remainder):
                continue
            separators.append(m)
        separators.sort(key=lambda m: m.start())
        if not separators:
            return False
        boundaries = [(0, separators[0].start())]
        boundaries.extend((left.end(), right.start()) for left, right in zip(separators, separators[1:]))
        boundaries.append((separators[-1].end(), len(text)))
        for start, end in boundaries:
            if any(start < p_end and p_start < end for p_start, p_end in spans):
                continue
            fragment = _COORDINATED_PREFIX_RE.sub("", text[start:end].strip())
            if _RELATION_QUESTION_RE.match(fragment) or _PERSON_ACTION_RE.match(fragment):
                continue
            fragment = _COORDINATED_PREDICATE_RE.split(fragment, maxsplit=1)[0].strip(" 的 \t\r\n")
            fragment = re.sub(r"(?:如何|怎么样|方便吗)$", "", fragment)
            if fragment and not _RELATIONAL_FRAGMENT_RE.fullmatch(fragment):
                return True
        return False

    async def _unavailable_attraction_mentions(
        self,
        published: list[KnowledgeEntry],
        published_mentions: list[tuple[KnowledgeEntry, int, int]],
        query: str,
    ) -> list[tuple[KnowledgeEntry, int, int]]:
        lister = getattr(self.knowledge_repository, "list_all", None)
        if not callable(lister):
            return []
        try:
            entries = await lister()
        except Exception:
            return []
        if not entries:
            return []
        published_ids = {
            getattr(entry, "id", None)
            for entry in published
            if getattr(entry, "id", None) is not None
        }
        unavailable: list[KnowledgeEntry] = []
        seen: set = set()
        for entry in entries:
            if getattr(entry, "category", None) != "景点信息":
                continue
            entry_id = getattr(entry, "id", None)
            if entry_id is not None and entry_id in published_ids:
                continue
            withdrawn = getattr(entry, "withdrawn_at", None) is not None
            unpublished = getattr(entry, "published_revision_id", None) is None
            if not (withdrawn or unpublished):
                continue
            key = entry_id if entry_id is not None else id(entry)
            if key in seen:
                continue
            seen.add(key)
            unavailable.append(entry)

        published_spans = [(start, end) for _entry, start, end in published_mentions]
        matched: list[tuple[KnowledgeEntry, int, int]] = []
        for entry, start, end in self._find_attraction_mentions(query, unavailable):
            if any(start < p_end and p_start < end for p_start, p_end in published_spans):
                continue
            matched.append((entry, start, end))
        return matched

    @classmethod
    def _missing_known_attraction_terms(
        cls,
        query: str,
        covered_spans: list[tuple[int, int]],
    ) -> list[tuple[int, int]]:
        normalized = (query or "").strip().casefold()
        if not normalized:
            return []
        matches: list[tuple[int, int]] = []
        for term in _KNOWN_ATTRACTION_TERMS:
            folded = term.casefold()
            if not folded:
                continue
            start = 0
            while (position := normalized.find(folded, start)) >= 0:
                matches.append((-len(folded), position))
                start = position + 1
        if not matches:
            return []
        matches.sort()
        occupied = list(covered_spans)
        missing: list[tuple[int, int]] = []
        for negative_length, position in matches:
            end = position - negative_length
            if any(position < used_end and used_start < end for used_start, used_end in occupied):
                continue
            occupied.append((position, end))
            missing.append((position, end))
        return missing

    @classmethod
    def _comparison_operand_spans(cls, query: str) -> list[tuple[int, int]]:
        text = (query or "").strip()
        if not text or not is_comparison_query(text):
            return []
        leading = _LEADING_COMPARE_RE.match(text)
        left_start = leading.end() if leading else 0
        remainder = text[left_start:]
        boundary = _CLAUSE_BOUNDARY_RE.search(remainder)
        left_end = boundary.start() if boundary else len(remainder)
        for marker in _OPERAND_END_MARKERS:
            position = remainder.find(marker)
            if position >= 0 and position < left_end:
                left_end = position
        left = _TRAILING_COMPARE_PARTICLES_RE.sub("", remainder[:left_end])
        if not left.strip():
            return []
        spans: list[tuple[int, int]] = []
        segment_start = 0
        for match in _OPERAND_SEPARATOR_RE.finditer(left):
            segment = (left_start + segment_start, left_start + match.start())
            if text[segment[0]:segment[1]].strip(" \t\r\n，,。？?！!；;"):
                spans.append(segment)
            segment_start = match.end()
        tail = (left_start + segment_start, left_start + len(left))
        if text[tail[0]:tail[1]].strip(" \t\r\n，,。？?！!；;"):
            spans.append(tail)
        return spans

    async def find_attraction_by_candidates(self, candidate_titles: list[str]) -> KnowledgeEntry | None:
        """用视觉识别的候选景点名匹配知识库中的真实景点。"""
        if not candidate_titles:
            return None
        attractions = await self.knowledge_repository.list_by_category("景点信息")
        for title in candidate_titles:
            if not isinstance(title, str) or not title.strip():
                continue
            entry = self._find_attraction(title.strip(), attractions)
            if entry is not None:
                return entry
        return None
