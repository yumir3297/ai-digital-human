"""Non-frozen, synthetic probes for a prospective reviewed support relation.

The need slots and claim records are authored independently of retrieval; these
tests do not claim to parse natural-language questions or verify human review.
"""

from eval.competition_rc.structured_support_probe import Claim, Need, supporting_documents
from app.services.rag.base import RetrievedDocument


def document(entry_id: int, revision_id: str, text: str) -> RetrievedDocument:
    return RetrievedDocument(
        title=f"资料{entry_id}", content=text, snippet=text,
        source="合成公示", entry_id=entry_id, revision_id=revision_id,
    )


def test_supported_weekend_opening_kept_but_rain_omission_not_inferred():
    article = document(71, "rev-a", "云岬古道观景平台周六10:00开放。")
    claims = [Claim(
        subject_id=71, attribute="opening_time", conditions=(("day", "saturday"),),
        entry_id=71, revision_id="rev-a", quote="云岬古道观景平台周六10:00开放。",
    )]
    assert supporting_documents([article], claims, [Need(71, "opening_time", (("day", "saturday"),))]) == [article]
    assert supporting_documents([article], claims, [Need(71, "weather_closure", (("weather", "rain"),))]) == []


def test_conditions_must_match_and_no_cross_subject_or_cross_attribute_substitution():
    article = document(71, "rev-a", "云岬古道观景平台周六10:00开放。")
    claim = Claim(71, "opening_time", (("day", "saturday"),), 71, "rev-a", article.content)
    assert supporting_documents([article], [claim], [Need(71, "opening_time", (("day", "sunday"),))]) == []
    assert supporting_documents([article], [claim], [Need(72, "opening_time", (("day", "saturday"),))]) == []
    assert supporting_documents([article], [claim], [Need(71, "ticket_price", (("day", "saturday"),))]) == []
    assert supporting_documents([article], [claim], [Need(71, "opening_time")]) == []


def test_explicit_comparison_requires_verified_attribute_for_both_entities():
    left = document(71, "rev-a", "云岬古道观景平台有无障碍坡道。")
    right = document(72, "rev-b", "溪湾栈道观景平台只有台阶。")
    needs = [Need(71, "step_free_platform"), Need(72, "step_free_platform")]
    left_claim = Claim(71, "step_free_platform", (), 71, "rev-a", left.content)
    right_claim = Claim(72, "step_free_platform", (), 72, "rev-b", right.content)
    assert supporting_documents([left, right], [left_claim], needs) == []
    assert supporting_documents([left, right], [left_claim, right_claim], needs) == [left, right]
    assert supporting_documents([left, right], [left_claim, right_claim], [needs[0]]) == [left]


def test_evidence_quote_and_published_revision_must_match_no_inferred_claim():
    current = document(71, "rev-new", "云岬古道观景平台周日11:00开放。")
    need = Need(71, "opening_time", (("day", "sunday"),))
    old = Claim(71, "opening_time", (("day", "sunday"),), 71, "rev-old", current.content)
    fabricated = Claim(71, "opening_time", (("day", "sunday"),), 71, "rev-new", "云岬古道周日免费开放。")
    assert supporting_documents([current], [old, fabricated], [need]) == []
    assert supporting_documents([current], [Claim(71, "opening_time", (("day", "sunday"),), 71,
                                                  "rev-new", current.content)], [need]) == [current]
    withdrawn = document(71, "rev-new", current.content)
    assert supporting_documents([withdrawn], [old, fabricated], [need]) == []


def test_reviewed_slots_cannot_be_replaced_by_unaudited_generated_claims():
    article = document(71, "rev-a", "云岬古道观景平台周六10:00开放。")
    # Deliberately FALSE metadata accompanied by a literal, but unrelated,
    # quote. The probe cannot check whether this claim was actually reviewed.
    fabricated = Claim(71, "weather_closure", (("weather", "rain"),),
                       71, "rev-a", article.content)
    assert supporting_documents([article], [fabricated],
                                [Need(71, "weather_closure", (("weather", "rain"),))]) == [article]
