"""Independent, synthetic single-factor comparison for two reviewed attributes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import SourceDocument
from app.schemas.selection import SelectionContext
from app.tests.async_db import open_test_session
from eval.competition_rc.claim_review_demo import _publish, _review_fixture, _stage_revision
from eval.competition_rc.reviewed_locker_acceptance import _ask, _build_arm
from eval.competition_rc.structured_support_probe import Need


KITE = 511
BRIDGE = 512
WIND = 513
WEATHER = "outdoor_activity_availability"
AGE = "activity_minimum_age"
RAIN_KITE = "苇灯园的户外活动雨天停办。"
AGE_KITE = "苇灯园的户外活动报名最低年龄是八岁。"
RAIN_BRIDGE = "青舟台的户外活动雨天在遮雨棚旁照常举行。"
AGE_BRIDGE_RAIN = "青舟台雨天场的户外活动报名最低年龄是十岁。"
CLEAR_WIND = "风筝坞的户外活动晴天照常举行。"
UNREVIEWED_AGE_WIND = "风筝坞的户外活动报名最低年龄为十一周岁。"
KITE_SELECT = SelectionContext(mode="attraction", attraction_id=KITE)

# Expectations and corpus are fixed before running. None is never a support
# receipt. A valid parsed request without an exact receipt must still retrieve.
CASES = (
    ("unmanaged-activity-guide", "青舟台有哪些活动？", None, "unchanged", None),
    ("rain-explicit-negative", "苇灯园雨天的户外活动还举行吗？", None, "retain", RAIN_KITE),
    ("rain-explicit-positive", "下雨在青舟台户外活动还举办吗？", None, "retain", RAIN_BRIDGE),
    ("clear-explicit-positive", "晴天风筝坞的室外活动举行吗？", None, "retain", CLEAR_WIND),
    ("age-unconditioned", "苇灯园的户外活动报名最低年龄是多少？", None, "retain", AGE_KITE),
    ("age-dialog-selection", "参加户外活动最低几岁？", KITE_SELECT, "retain", AGE_KITE),
    ("clear-with-rain-only", "苇灯园晴天的户外活动还举办吗？", None, "block", None),
    ("bare-age-with-rain-only", "青舟台户外活动报名最低年龄多少？", None, "block", None),
    ("age-unreviewed", "风筝坞户外活动报名最低年龄是多少？", None, "block", UNREVIEWED_AGE_WIND),
    ("weather-not-specified", "苇灯园户外活动还举行吗？", None, "clarify", "晴天还是雨天"),
    ("weather-extra-condition", "苇灯园周末雨天的户外活动还举行吗？", None, "clarify", "额外条件"),
    ("age-extra-condition", "青舟台晴天场的户外活动报名最低年龄多少？", None, "clarify", "额外条件"),
    ("age-activity-not-specified", "苇灯园活动报名最低年龄多少？", None, "clarify", "户外活动"),
    ("rain-unparsed-paraphrase", "苇灯园雨天还能开展户外活动吗？", None, "clarify", "晴天还是雨天"),
    ("age-unparsed-paraphrase", "苇灯园的户外活动报名至少要多大？", None, "clarify", "最低年龄"),
    ("two-attributes", "苇灯园雨天户外活动还举行吗？最低几岁报名？", None, "clarify", "一次询问一项"),
    ("unmanaged-attribute", "苇灯园有休息区吗？", None, "unchanged", None),
)


async def _seed(session, entry, revision, weather_quote, weather_value, *, weather="rain",
                age_quote="", age_value="", age_conditions=()):
    block = await _stage_revision(session, entry, revision, weather_quote + age_quote,
                                  extra_text=f"{entry.title}有休息区。")
    await _review_fixture(session, revision, block, weather_quote,
                          Need(entry.id, WEATHER, (("weather", weather),)),
                          value=weather_value, decision="approved")
    if age_value:
        await _review_fixture(session, revision, block, age_quote, Need(entry.id, AGE, age_conditions),
                              value=age_value, decision="approved")
    await _publish(session, entry)


async def run(root: Path):
    engine, session = await open_test_session()
    try:
        kite = KnowledgeEntry(id=KITE, title="苇灯园", category="景点信息", source="合成公示", content="")
        bridge = KnowledgeEntry(id=BRIDGE, title="青舟台", category="景点信息", source="合成公示", content="")
        wind = KnowledgeEntry(id=WIND, title="风筝坞", category="景点信息", source="合成公示", content="")
        session.add_all([kite, bridge, wind, SourceDocument(id="demo-source", name="合成活动公示")])
        await session.commit()
        await _seed(session, kite, "kite-v1", RAIN_KITE, "closed", age_quote=AGE_KITE, age_value="8")
        await _seed(session, bridge, "bridge-v1", RAIN_BRIDGE, "open", age_quote=AGE_BRIDGE_RAIN,
                    age_value="10", age_conditions=(("weather", "rain"),))
        await _seed(session, wind, "wind-v1", CLEAR_WIND, "open", weather="clear", age_quote=UNREVIEWED_AGE_WIND)

        ordinary = await _build_arm(session, root)
        entries = (KITE, BRIDGE, WIND)
        gated = await _build_arm(session, root, activity_facts={WEATHER: entries, AGE: entries})
        results = {}
        for case, query, selection, expected, reference in CASES:
            left = await _ask(ordinary, case, query, selection=selection)
            right = await _ask(gated, case, query, selection=selection)
            if expected == "retain":
                assert left["retrieval"] == right["retrieval"] == right["sse_sources"] != [], (case, left, right)
                assert right["generation_input"] == right["sse_snippets"] == [reference], (case, right)
                assert right["generation_calls"] == 1 and right["citation_markers"] == ["证据1"], case
                assert reference in right["text"] and "休息区" not in right["text"], case
            elif expected == "unchanged":
                assert left == right and right["generation_calls"] == 1 and right["citation_markers"], (case, left, right)
            else:
                assert right["sse_sources"] == right["generation_input"] == right["citation_markers"] == [], (case, right)
                assert right["generation_calls"] == 0 and right["hit_level"] == "rag_insufficient", (case, right)
                assert not any(quote in right["text"] for quote in (RAIN_KITE, RAIN_BRIDGE, CLEAR_WIND,
                              AGE_KITE, AGE_BRIDGE_RAIN, UNREVIEWED_AGE_WIND)), case
                if expected == "block":
                    assert left["retrieval"] == right["retrieval"] != [] and left["citation_markers"], (case, left, right)
                    if reference:
                        assert any(reference in content for content in left["generation_input"]), case
                else:
                    assert not right["retrieval"] and reference in right["text"], (case, right)
            results[case] = {"expected": expected, "query": query, "ordinary": left, "reviewed": right}
        return results
    finally:
        await session.close()
        await engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="reviewed-facts-") as directory:
        print(json.dumps(asyncio.run(run(Path(directory))), ensure_ascii=False, indent=2))
