"""Run from backend/: python -m unittest discover -s tests -p 'test_conversation_v2_pilot.py'."""
import unittest

from app.services.llm.prompt_builder import (
    CONVERSATION_PROMPT_VERSION, EVIDENCE_RULES, SYSTEM_PROMPT_VERSION,
    EvidencePromptBuilder,
)
from app.services.qa.social_ack import social_acknowledgement
from app.services.rag.base import RetrievedDocument


class ConversationV2PilotTests(unittest.TestCase):
    def test_pure_social_only(self):
        for query in ("你好", "  谢谢你！ ", "多谢。"):
            self.assertIsNotNone(social_acknowledgement(query))
        for query in ("谢谢，门票多少钱", "你好，梵宫怎么走", "好", "别讲了", "谢谢？",
                      "谢谢你，我受伤了", "今天天气真好", "我累了", "你好，请介绍大佛"):
            self.assertIsNone(social_acknowledgement(query), query)

    def test_prompt_default_and_opt_in(self):
        doc = RetrievedDocument(title="景点", source="已发布资料", content="测试事实",
                                snippet="测试事实", score=1.0)
        old = EvidencePromptBuilder().build("请介绍景点", [doc], audience="child")
        new = EvidencePromptBuilder(conversation_v2_enabled=True).build(
            "请介绍景点", [doc], audience="child")
        self.assertEqual(old.version, SYSTEM_PROMPT_VERSION)
        self.assertEqual(new.version, CONVERSATION_PROMPT_VERSION)
        self.assertIn(EVIDENCE_RULES, old.messages[0]["content"])
        self.assertIn("你只能从下面【参考资料】中获取景区事实", new.messages[0]["content"])
        self.assertIn("严禁改动任何事实", new.messages[0]["content"])
        self.assertNotIn("你的回答必须严格分成两段", new.messages[0]["content"])
        self.assertEqual(old.evidence, new.evidence)
        self.assertEqual(old.messages[1], new.messages[1])


if __name__ == "__main__":
    unittest.main()
