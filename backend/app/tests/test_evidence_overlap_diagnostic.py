"""Guard against interpreting topical overlap as evidence support."""

from app.tests.evidence_overlap_diagnostic import best_coverage, summarize


def test_overlap_is_sentence_local_and_topical_absence_can_still_overlap():
    document = {"title": "观景台开放", "content": "观景台19:30开放。门票价格没有公布。"}
    # A venue and a time in one sentence, and a price in the next, cannot
    # certify the requested price, even though they share topical tokens.
    unrelated_price = best_coverage("观景台19:30门票价格是多少？", document)
    direct_time = best_coverage("观景台19:30开放吗？", document)
    assert 0 < unrelated_price < direct_time < 1


def test_frozen_rubric_is_not_replaced_by_overlap_cutoffs():
    fixture = {"documents": [
        {"id": "gold", "title": "园区入口", "content": "园区入口可借童车。"},
        {"id": "topic", "title": "园区入口", "content": "园区入口可借童车，费用尚未公布。"},
    ], "cases": [
        {"id": "a", "query": "园区入口能借童车吗？"},
        {"id": "n", "query": "园区入口借童车需要多少钱？"},
    ]}
    run = {"cases": [
        {"id": "a", "kind": "answerable", "retrieval": ["gold"], "gold": ["gold"]},
        {"id": "n", "kind": "no-answer", "retrieval": ["topic"], "gold": []},
    ]}
    report = summarize(run, fixture, [], [])
    assert report["count"] == 2
    assert report["answerable"] == report["no_answer"] == 1
    assert report["cutoffs"][0]["no_answer_wrongly_accepted"] == 1
