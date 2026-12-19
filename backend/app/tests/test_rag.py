from app.schemas.chat import ConversationContext
from app.services.rag.query_rewriter import QueryRewriter


def test_query_rewriter_normalizes_colloquial_query_without_duplicating_subject() -> None:
    rewriter = QueryRewriter()

    rewritten = rewriter.rewrite("灵山大佛啥时候建的来着", ConversationContext(last_subject="灵山大佛"))

    assert rewritten.count("灵山大佛") == 1
    assert "时间" in rewritten
