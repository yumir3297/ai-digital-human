"""Dependency-free contract checks for the frozen-result adapter."""

import unittest

from score_existing import check, rag_metrics, pointer


class ScoreExistingTests(unittest.TestCase):
    def test_zero_answer_evidence_is_not_a_refusal(self):
        self.assertEqual(rag_metrics(["irrelevant"], []), {
            "no_answer_any_evidence": True, "irrelevant_evidence_count": 1,
        })

    def test_missing_or_wrong_typed_fields_fail(self):
        with self.assertRaises(KeyError):
            pointer({"answer": None}, "/missing")
        self.assertFalse(check(0, {"op": "eq", "value": False}))
        self.assertFalse(check(["x", "x"], {"op": "array"}))

    def test_metrics_keep_original_qrels(self):
        self.assertEqual(rag_metrics(["wrong", "target", "wrong"], ["target"]), {
            "precision_at_5": 0.2, "recall_at_5": 1.0, "mrr_at_5": 0.5,
        })


if __name__ == "__main__":
    unittest.main()
