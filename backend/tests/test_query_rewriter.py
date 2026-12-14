"""QueryRewriter 回归测试：通用指代不得凭空绑定到具体景点。

可直接运行：
    python backend/tests/test_query_rewriter.py
也兼容 pytest：
    python -m pytest backend/tests/test_query_rewriter.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.schemas.chat import ConversationContext
from app.services.rag.query_rewriter import QueryRewriter


def _rewrite(query: str, last_subject: str | None = None) -> str:
    context = ConversationContext(last_subject=last_subject) if last_subject is not None else None
    return QueryRewriter().rewrite(query, context)


def test_explicit_attraction_name_is_not_rewritten_twice() -> None:
    assert _rewrite("灵山大佛有多高？") == "灵山大佛有多高"
    assert _rewrite("灵山大佛和灵山大佛") == "灵山大佛和灵山大佛"
    assert _rewrite("灵山大佛有多高？", last_subject="灵山大佛") == "灵山大佛有多高"


def test_rewrite_is_idempotent_for_explicit_name() -> None:
    once = _rewrite("灵山大佛有多高？")
    assert _rewrite(once) == once
    assert "灵山灵山" not in once


def test_generic_references_are_not_inferred_without_context() -> None:
    assert _rewrite("大佛有多高？") == "大佛有多高"
    assert _rewrite("那座塔在哪里？") == "那座塔在哪里"
    assert "灵山" not in _rewrite("大佛有多高？")
    assert "五印坛城" not in _rewrite("那座塔在哪里？")


def test_generic_references_do_not_override_a_different_selection() -> None:
    # 已选拈花湾时，“大佛”仍然是通用指代，不能改写成灵山大佛。
    assert _rewrite("大佛有多高？", last_subject="拈花湾") == "大佛有多高"
    assert _rewrite("那座塔有多高？", last_subject="拈花湾") == "那座塔有多高"
    # 明确说出的景点名优先，不能被上一轮主题覆盖。
    assert _rewrite("灵山大佛有多高？", last_subject="拈花湾") == "灵山大佛有多高"
    assert _rewrite("五印坛城有多高？", last_subject="灵山大佛") == "五印坛城有多高"


def test_context_is_used_only_for_subjectless_follow_ups() -> None:
    assert _rewrite("多高？", last_subject="灵山大佛") == "灵山大佛 多高"
    assert _rewrite("什么时候开放？", last_subject="五印坛城") == "五印坛城 什么时候开放"
    assert _rewrite("它有多高？", last_subject="五印坛城") == "五印坛城有多高"
    assert _rewrite("那个呢？", last_subject="灵山大佛") == "灵山大佛呢"
    # 带自身名词的“那座塔”仍保持原样，即使有 last_subject 也不猜景点。
    assert _rewrite("那座塔有多高？", last_subject="灵山大佛") == "那座塔有多高"


def test_standalone_pronoun_follow_ups_are_completed() -> None:
    # 独立的“它”后接谓语（建于/位于/采用等）时应补上一轮主题。
    assert _rewrite("它建于什么时候？", last_subject="灵山大佛") == "灵山大佛建于什么时候"
    assert _rewrite("它位于哪里？", last_subject="五印坛城") == "五印坛城位于哪里"
    assert _rewrite("它采用什么结构？", last_subject="灵山梵宫") == "灵山梵宫采用什么结构"
    assert _rewrite("它比梵宫高吗？", last_subject="灵山大佛") == "灵山大佛比梵宫高吗"
    # 补全结果再次改写时应保持稳定，不能重复拼接主题。
    once = _rewrite("它建于什么时候？", last_subject="灵山大佛")
    assert _rewrite(once, last_subject="灵山大佛") == once


def test_plural_pronoun_is_not_bound_to_single_subject() -> None:
    # “它们”是复数指代，不能当成“它”绑到单个景点上。
    assert _rewrite("它们建于什么时候？", last_subject="灵山大佛") == "它们建于什么时候"
    assert _rewrite("它们位于哪里？", last_subject="五印坛城") == "它们位于哪里"
    assert _rewrite("它们什么时候开放？", last_subject="五印坛城") == "它们什么时候开放"


def test_entity_starting_with_ta_is_not_split() -> None:
    # “它山堰”是以“它”开头的实体名，不能被当成代词拆开补主题。
    assert _rewrite("它山堰建于什么时候？", last_subject="灵山大佛") == "它山堰建于什么时候"
    assert _rewrite("它山堰位于哪里？", last_subject="五印坛城") == "它山堰位于哪里"


def test_explicit_topic_wins_over_leading_pronoun() -> None:
    # 句子已明确说出上一轮主题或另起主语时，不重复拼接、也不抢主题。
    assert _rewrite("它和灵山大佛哪个高？", last_subject="灵山大佛") == "它和灵山大佛哪个高"
    assert _rewrite("五印坛城它建于什么时候？", last_subject="灵山大佛") == "五印坛城它建于什么时候"
    # 未收录的谓语（“它说……”更可能指助手本人）保持原样，宁可少补。
    assert _rewrite("它说的对吗？", last_subject="灵山大佛") == "它说的对吗"


def test_existing_colloquial_normalization_is_preserved() -> None:
    assert _rewrite("请问那个大佛啥时候开放来着？") == "大佛时间开放"
    assert _rewrite("开放时间是多少来着？") == "开放时间是多少"
    assert _rewrite("多少来着？") == "多少"
    assert _rewrite("请问  大佛   有多高？？") == "大佛 有多高"


def test_explicit_entity_starting_with_followup_word_is_not_rewritten() -> None:
    assert _rewrite("时间博物馆有导航吗", last_subject="灵山大佛") == "时间博物馆有导航吗"


def _run_standalone() -> int:
    tests = [
        (name, value)
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]
    failures: list[tuple[str, BaseException]] = []
    for name, test in tests:
        try:
            test()
        except BaseException as exc:  # noqa: BLE001 - standalone runner reports every failure
            failures.append((name, exc))

    for name, exc in failures:
        print(f"FAIL {name}: {exc}")
    print(f"{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_run_standalone())
