"""Target the conflict branches and citation-key gap found in independent review."""

import asyncio
import unittest
from unittest.mock import patch

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa import stream_evidence_run
from eval.competition_rc.object_chain_acceptance import match_evidence
from eval.competition_rc.semantic_support_acceptance import FixedCandidates, observe


NEED = {"object": "guide-map-label", "attribute": "opening-time", "conditions": {"day": "weekday"}}


def link(target):
    return {"links": [{"from": NEED["object"], "to": target, "conditions": NEED["conditions"]}], "facts": []}


def fact(target, value):
    return {"links": [], "facts": [{**NEED, "object": target, "value": value}]}


class ObjectChainConflictTests(unittest.TestCase):
    def test_same_condition_links_disagree_on_object(self):
        self.check_conflict([link("east"), link("west"), fact("east", "08:00")], "conflicting_links")

    def test_same_object_and_condition_facts_disagree(self):
        self.check_conflict([link("east"), fact("east", "08:00"), fact("east", "09:00")], "conflicting_facts")

    def check_conflict(self, candidates, reason):
        result = match_evidence(NEED, candidates)
        self.assertEqual(result.outcome, reason)
        self.assertEqual(result.indexes, ())


class CitationKeyObservationTests(unittest.TestCase):
    def test_wrong_citation_keys_fail_even_with_matching_document_order(self):
        original_retrieve = stream_evidence_run.retrieve_evidence
        rag = FixedCandidates(["东门八点开。", "西门九点开。"])
        stub = OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub"))

        for keys, expected_indexes in ((["证据2", "证据1"], [1, 0]), (["异常键", "证据2"], [None, 1])):
            async def mutate_keys(*args, **kwargs):
                evidence = await original_retrieve(*args, **kwargs)
                for source, key in zip(evidence.sources, keys, strict=True):
                    source["evidence_id"] = key
                return evidence

            with self.subTest(keys=keys), patch.object(stream_evidence_run, "retrieve_evidence", mutate_keys):
                result = asyncio.run(observe("两扇门分别几点开？", rag, stub))
                self.assertFalse(result["aligned"])
                self.assertEqual(result["sse_indexes"], [0, 1])
                self.assertEqual(result["sse_evidence_ids"], keys)
                self.assertEqual(result["final_citation_indexes"], expected_indexes)
