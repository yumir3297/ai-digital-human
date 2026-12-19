from app.services.memory.profile import build_memory_prompt


def _memory(**overrides):
    base = {
        "visitor_id": "v-1",
        "visit_count": 1,
        "visited_attractions": [],
        "preference_tags": [],
        "narration_audience": "adult",
    }
    base.update(overrides)
    return base


def test_returns_empty_for_missing_memory():
    assert build_memory_prompt(None) == ""
    assert build_memory_prompt({}) == ""


def test_returns_empty_for_first_visit_without_signals():
    assert build_memory_prompt(_memory(visit_count=1)) == ""


def test_legacy_attractions_are_rendered_without_claiming_real_visits():
    text = build_memory_prompt(_memory(visit_count=1, visited_attractions=["灵山大佛"]))
    assert "灵山大佛" in text
    assert "已经游览过" not in text
    assert "不代表游客实际来过" in text
    assert "欢迎回来" not in text, "首次到访不应说欢迎回来"


def test_repeat_visitor_no_longer_claims_visit_count_or_welcome_back():
    text = build_memory_prompt(
        _memory(visit_count=2, visited_attractions=["灵山大佛", "灵山梵宫"])
    )
    assert "第 2 次" not in text
    assert "欢迎回来" not in text
    assert "已经游览过" not in text
    assert "灵山大佛" in text
    assert "灵山梵宫" in text


def test_audience_preference_is_rendered_with_current_turn_priority():
    child = build_memory_prompt(
        _memory(visit_count=2, preference_tags=["佛教文化"], narration_audience="child")
    )
    assert "孩子能听懂" in child
    assert "若游客本轮明确更改，以本轮为准" in child
    # 仅有旧到访次数、没有任何可用信号时也不渲染，避免诱导模型复述到访。
    assert build_memory_prompt(_memory(visit_count=2, narration_audience="child")) == ""


def test_prompt_forbids_treating_memory_as_fact_or_claiming_visits():
    text = build_memory_prompt(
        _memory(visit_count=2, visited_attractions=["灵山大佛"], preference_tags=["灵山大佛"])
    )
    assert "不要把记忆当作景区事实依据" in text
    assert "不要声称游客已经来过、正在游览或看过某个景点" in text
    assert "游客本轮明确表达或否定优先于旧记录" in text
    assert text.count("灵山大佛") == 1, "旧数据里同一景点不应重复占用预算"


def test_attractions_and_tags_are_capped():
    many = [f"景点{i}" for i in range(20)]
    text = build_memory_prompt(_memory(visit_count=2, visited_attractions=many))
    assert "景点7" in text
    assert "景点8" not in text
    tags = [f"偏好{i}" for i in range(20)]
    text = build_memory_prompt(_memory(visit_count=2, preference_tags=tags))
    assert "偏好5" in text
    assert "偏好6" not in text


def test_malformed_memory_fields_do_not_crash_or_leak_characters():
    assert build_memory_prompt(
        {
            "visited_attractions": "灵山大佛",
            "preference_tags": 42,
            "narration_audience": None,
        }
    ) == ""
    assert build_memory_prompt("legacy-string") == ""
    assert build_memory_prompt({"visit_count": 9, "visited_attractions": [], "preference_tags": []}) == ""
