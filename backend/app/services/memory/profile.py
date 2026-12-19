"""把结构化游客记忆渲染成可注入 system prompt 的短文本。

设计约束：
- 这是"语气与信息顺序"的输入，不是景区事实来源；
- 必须短（默认 ≤ 8 个景点），避免挤占证据预算；
- 首访且无任何信号时返回空串，不产生任何 system prompt 噪声；
- 旧记录可能来自普通提问或界面选择，不能当作真实到访。历史 visit_count 可能只是
  会话数，因此不渲染"第 N 次到访"，避免让模型说出未经确认的到访事实。
"""

from __future__ import annotations

AUDIENCE_PREFERENCE_LABEL: dict[str, str] = {
    "child": "希望用孩子能听懂的方式讲解",
    "expert": "希望听到更专业、更深入的细节",
}

MAX_ATTRACTIONS_IN_PROMPT = 8
MAX_TAGS_IN_PROMPT = 6


def build_memory_prompt(
    memory: dict | None,
    *,
    max_attractions: int = MAX_ATTRACTIONS_IN_PROMPT,
    max_tags: int = MAX_TAGS_IN_PROMPT,
) -> str:
    if not memory or not isinstance(memory, dict):
        return ""

    attractions = _clean_list(memory.get("visited_attractions"), max_attractions)
    tags = _clean_list(memory.get("preference_tags"), max_tags)
    # 旧数据里同一景点常同时出现在两个字段，不重复占用预算。
    tags = [tag for tag in tags if tag not in attractions]

    if not attractions and not tags:
        return ""

    lines: list[str] = ["【游客记忆】（来自此前对话记录，可能不完整或不准确）"]
    if attractions:
        lines.append(
            "此前对话中提到过："
            + "、".join(attractions)
            + "。这些可能只是提问、计划或话题，不代表游客实际来过。"
        )
    if tags:
        lines.append(
            "此前对话或选择中出现过的偏好线索："
            + "、".join(tags)
            + "。这些可能只是普通提问，不能直接当作已确认的长期偏好。"
        )

    preference = AUDIENCE_PREFERENCE_LABEL.get(str(memory.get("narration_audience") or ""), "")
    if preference:
        lines.append(f"讲解偏好：{preference}（若游客本轮明确更改，以本轮为准）。")

    lines.append(
        "以上记忆只用于调整语气与信息顺序：不要声称游客已经来过、正在游览或看过某个景点，"
        "也不要把记忆当作景区事实依据；游客本轮明确表达或否定优先于旧记录，不要生硬复述整份记录。"
    )
    return "\n".join(lines)


def _clean_list(raw, limit: int) -> list[str]:
    if limit <= 0 or raw is None or isinstance(raw, str):
        return []
    if not isinstance(raw, (list, tuple, set)):
        return []
    items: list[str] = []
    for item in raw:
        value = str(item).strip()
        if value and value not in items:
            items.append(value)
        if len(items) >= limit:
            break
    return items
