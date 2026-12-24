"""Offline structure and provenance checks for the frozen rubric; never execute cases."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = Path(__file__).resolve().parent
OPERATORS = {"eq", "contains", "not_contains", "set_eq", "empty", "nonempty", "absent", "array"}
SCENARIOS = {"retrieval", "publication", "vision", "cass", "guidematch", "guideloop", "dynevo"}


def load(name):
    raw = (DIRECTORY / name).read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def check():
    schema, schema_hash = load("scoring-schema.json")
    data, case_hash = load("cases-v1.json")
    cases = data["cases"]
    assert schema["status"] == data["status"] == "frozen_before_results"
    assert schema["schema_version"] == data["schema_version"] == 1
    assert len(cases) == schema["case_count"] == 21
    assert len({case["id"] for case in cases}) == 21
    assert Counter(case["scenario"] for case in cases) == {name: 3 for name in SCENARIOS}
    fixtures = json.loads((ROOT / "eval/competition_rc/retrieval-fixture.json").read_text())
    documents = {doc["id"] for doc in fixtures["documents"]}
    retrieval_cases = {case["id"]: case for case in fixtures["cases"]}

    for case in cases:
        assert set(case) == set(schema["case_required"]), case["id"]
        assert case["data_class"] == "synthetic_fixture"
        assert case["scenario"] in SCENARIOS
        expected_mode = {"retrieval": "rag", "guidematch": "ablation"}.get(case["scenario"], "workflow")
        assert case["comparison_mode"] == expected_mode, case["id"]
        assert isinstance(case["expected_label"], str) and case["expected_label"]
        for path in [case["input"]["fixture_file"], *case["source_refs"]]:
            assert not Path(path).is_absolute() and ".." not in Path(path).parts
            assert (ROOT / path).is_file(), (case["id"], path)
        assert case["input"]["boundary"] and case["input"]["fixture_selector"]
        assert case["checks"]
        required_arms = {"full"} if expected_mode == "workflow" else {"full", "baseline"}
        assert {item["arm"] for item in case["checks"]} == required_arms
        for item in case["checks"]:
            assert set(item) in ({"arm", "path", "op"}, {"arm", "path", "op", "value"})
            assert item["path"].startswith("/") and item["op"] in OPERATORS
            assert ("value" in item) == (item["op"] in {"eq", "contains", "not_contains", "set_eq"})
        if expected_mode == "rag":
            selector = case["input"]["fixture_selector"]
            assert selector["case_id"] in retrieval_cases
            assert selector["relevant_ids"] == retrieval_cases[selector["case_id"]]["relevant"]
            assert set(selector["relevant_ids"]) <= documents
    print(f"OK: 21 synthetic cases, 3 per scenario; cases sha256={case_hash}; schema sha256={schema_hash}")


if __name__ == "__main__":
    check()
