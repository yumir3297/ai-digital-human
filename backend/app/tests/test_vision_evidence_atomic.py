from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.schemas.chat import VisionConfirmation, VisionContext
from app.schemas.selection import SelectionContext
from app.services.itinerary.catalog import PublishedAttraction, PublishedAttractionCatalog
from app.services.qa.guided_selector import GuidedSelectionResolver, ResolvedInteraction
from app.services.qa.vision_evidence import resolve_vision_evidence
from app.services.rag.base import RetrievalScope


class StubCatalog:
    def __init__(self, entries=(), *, error: Exception | None = None) -> None:
        self.entries = list(entries)
        self.error = error
        self.calls: list[str] = []

    async def list_for_site(self, site_id: str):
        self.calls.append(site_id)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(entries=self.entries)


def _catalog_entry(**overrides):
    values = {
        "site_id": "lingshan",
        "spot_code": "LS-01",
        "entry_id": "42",
        "published_revision_id": "revision-1",
        "title": "灵山梵宫",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _confirmation(**overrides) -> VisionConfirmation:
    values = {
        "site_id": "lingshan",
        "spot_code": "LS-01",
        "published_revision_id": "revision-1",
    }
    values.update(overrides)
    return VisionConfirmation(**values)


def _resolved(
    *,
    source: str = "selection",
    attraction_id: int = 9,
    subject: str = "五明桥",
) -> ResolvedInteraction:
    return ResolvedInteraction(
        selection=SelectionContext(
            mode="attraction",
            attraction_id=attraction_id,
            topic_key="history",
            interests=["architecture"],
            audience_type="family",
            available_hours=3,
            avoid_crowded=True,
        ),
        scope=RetrievalScope(source_entry_id=attraction_id),
        resolution_source=source,
        active_subject=subject,
    )


def test_confirmed_catalog_entry_updates_selection_scope_and_subject_together():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title == "灵山梵宫"
        assert result.resolved.selection.mode == "attraction"
        assert result.resolved.selection.attraction_id == 42
        assert result.resolved.selection.route_id is None
        assert result.resolved.scope == RetrievalScope(source_entry_id=42)
        assert result.resolved.active_subject == "灵山梵宫"
        assert result.resolved.resolution_source == "selection"
        # Visitor preferences survive the atomic subject change.
        assert result.resolved.selection.topic_key == "history"
        assert result.resolved.selection.interests == ["architecture"]
        assert result.resolved.selection.audience_type == "family"
        assert result.resolved.selection.available_hours == 3
        assert result.resolved.selection.avoid_crowded is True
        # The context event sent to the client must carry the same new selection.
        event_selection = result.resolved.to_event_data()["selection"]
        assert event_selection["attraction_id"] == 42

    asyncio.run(scenario())


def test_confirmed_choice_works_with_the_real_published_catalog_model():
    class Source:
        async def list_published_attractions(self, site_id: str):
            assert site_id == "lingshan"
            return [
                PublishedAttraction(
                    site_id="lingshan",
                    spot_code="LS-01",
                    entry_id="42",
                    published_revision_id="revision-1",
                    title="灵山梵宫",
                )
            ]

    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=PublishedAttractionCatalog(Source()),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title == "灵山梵宫"
        assert result.resolved.selection.attraction_id == 42
        assert result.resolved.scope == RetrievalScope(source_entry_id=42)
        assert result.resolved.active_subject == "灵山梵宫"

    asyncio.run(scenario())


def test_confirmed_visual_choice_drives_the_next_turn_instead_of_the_old_attraction():
    async def scenario():
        knowledge = StubKnowledgeRepository(
            [
                SimpleNamespace(id=9, title="五明桥", aliases="", category="景点信息"),
                SimpleNamespace(id=42, title="灵山梵宫", aliases="", category="景点信息"),
            ]
        )
        selector = GuidedSelectionResolver(
            knowledge_repository=knowledge,
            quick_topic_repository=StubQuickTopicRepository(),
            route_repository=StubRouteRepository(),
        )
        confirmed = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        previous = await selector.resolve(
            "它建于什么时候？",
            SelectionContext(mode="attraction", attraction_id=9),
        )
        assert previous.active_subject == "五明桥"

        followup = await selector.resolve("它建于什么时候？", confirmed.resolved.selection)
        assert followup.selection.attraction_id == 42
        assert followup.scope == RetrievalScope(source_entry_id=42)
        assert followup.active_subject == "灵山梵宫"

    asyncio.run(scenario())


def test_cross_site_confirmation_is_rejected_without_catalog_lookup_or_fallback():
    async def scenario():
        catalog = StubCatalog([_catalog_entry()])
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation(site_id="another-park")),
            _resolved(),
            vision_catalog=catalog,
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.confirmed_title is None
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        assert result.resolved.selection.attraction_id == 9
        assert catalog.calls == []

    asyncio.run(scenario())


def test_confirmation_without_configured_site_is_rejected_without_lookup():
    async def scenario():
        catalog = StubCatalog([_catalog_entry()])
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=catalog,
            vision_site_id=None,
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.confirmed_title is None
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        assert catalog.calls == []

    asyncio.run(scenario())


def test_revision_mismatch_after_republish_is_stale_without_fallback_scope():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation(published_revision_id="old-revision")),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry(published_revision_id="revision-2")]),
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        assert result.resolved.selection.attraction_id == 9

    asyncio.run(scenario())


def test_catalog_entry_from_another_site_is_not_adopted():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry(site_id="another-park")]),
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.resolved.selection.attraction_id == 9
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "entry_id",
    ["", "0", "-1", "not-a-number", None, "²", "４２", " 42", "42 "],
)
def test_malformed_or_missing_catalog_identity_is_not_adopted(entry_id):
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry(entry_id=entry_id)]),
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.confirmed_title is None
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        assert result.resolved.selection.attraction_id == 9

    asyncio.run(scenario())


@pytest.mark.parametrize("title", ["", "   ", None])
def test_catalog_entry_without_title_is_not_adopted(title):
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry(title=title)]),
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.confirmed_title is None
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None

    asyncio.run(scenario())


def test_catalog_lookup_failure_fails_closed_without_inventing_an_attraction():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(),
            vision_catalog=StubCatalog(error=RuntimeError("catalog unavailable")),
            vision_site_id="lingshan",
        )

        assert result.error_code == "vision_confirmation_stale"
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        assert result.resolved.selection.attraction_id == 9

    asyncio.run(scenario())


def test_explicit_query_attraction_wins_over_a_different_image_confirmation():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(
                candidate_attractions=["灵山梵宫"],
                confirmation=_confirmation(),
            ),
            _resolved(source="query", attraction_id=9),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title is None
        assert result.resolved.selection.attraction_id == 9
        assert result.resolved.scope == RetrievalScope(source_entry_id=9)
        assert result.resolved.active_subject == "五明桥"
        assert result.resolved.resolution_source == "query"

    asyncio.run(scenario())


def test_explicit_query_matching_the_confirmed_spot_keeps_query_resolution():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation()),
            _resolved(source="query", attraction_id=42, subject="灵山梵宫"),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title == "灵山梵宫"
        assert result.resolved.selection.attraction_id == 42
        assert result.resolved.scope == RetrievalScope(source_entry_id=42)
        assert result.resolved.active_subject == "灵山梵宫"
        assert result.resolved.resolution_source == "query"

    asyncio.run(scenario())


def test_stale_confirmation_does_not_block_an_explicit_query_attraction():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(confirmation=_confirmation(published_revision_id="old-revision")),
            _resolved(source="query", attraction_id=9),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title is None
        assert result.resolved.selection.attraction_id == 9
        assert result.resolved.scope == RetrievalScope(source_entry_id=9)
        assert result.resolved.active_subject == "五明桥"

    asyncio.run(scenario())


def test_unconfirmed_vision_does_not_adopt_candidates_or_reuse_previous_scope():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(
                candidate_attractions=["灵山梵宫"],
                retrieval_query="佛教建筑",
            ),
            _resolved(),
            vision_catalog=StubCatalog([_catalog_entry()]),
            vision_site_id="lingshan",
        )

        assert result.error_code is None
        assert result.confirmed_title is None
        assert result.resolved.scope is None
        assert result.resolved.active_subject is None
        # The unconfirmed image must not become the selected entity.
        assert result.resolved.selection.mode == "attraction"
        assert result.resolved.selection.attraction_id == 9
        assert result.resolved.selection.interests == ["architecture"]
        assert "vision_scope_unconfirmed" in result.resolved.warnings

    asyncio.run(scenario())


def test_unconfirmed_vision_does_not_discard_an_explicit_query_attraction():
    async def scenario():
        result = await resolve_vision_evidence(
            VisionContext(candidate_attractions=["灵山梵宫"]),
            _resolved(source="query", attraction_id=9),
            vision_catalog=None,
            vision_site_id=None,
        )

        assert result.error_code is None
        assert result.confirmed_title is None
        assert result.resolved.scope == RetrievalScope(source_entry_id=9)
        assert result.resolved.active_subject == "五明桥"
        assert "vision_scope_unconfirmed" not in result.resolved.warnings

    asyncio.run(scenario())


def test_absent_vision_context_leaves_resolution_untouched():
    async def scenario():
        resolved = _resolved()
        catalog = StubCatalog(error=AssertionError("catalog must not be queried"))

        result = await resolve_vision_evidence(
            None,
            resolved,
            vision_catalog=catalog,
            vision_site_id="lingshan",
        )

        assert result.resolved is resolved
        assert result.confirmed_title is None
        assert catalog.calls == []

    asyncio.run(scenario())


class StubKnowledgeRepository:
    def __init__(self, entries) -> None:
        self.entries = list(entries)

    async def list_by_category(self, category: str):
        return list(self.entries) if category == "景点信息" else []

    async def get_attraction(self, attraction_id: int):
        return next((entry for entry in self.entries if entry.id == attraction_id), None)


class StubQuickTopicRepository:
    async def get_enabled(self, topic_key: str):
        return None


class StubRouteRepository:
    async def get(self, route_id: str):
        return None
