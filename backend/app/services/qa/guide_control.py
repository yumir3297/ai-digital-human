from __future__ import annotations

from app.schemas.chat import GuideNarrationControl

_INTEREST_LABELS = {
    "history": "历史",
    "nature": "自然",
    "architecture": "建筑",
    "culture": "文化",
    "family": "亲子",
    "photography": "摄影",
    "food": "饮食",
}
def build_guide_control_guidance(control: GuideNarrationControl | None) -> str | None:
    """Turn bounded narration controls into non-factual expression guidance.

    The result is only appended to the model prompt. It must never be used for
    intent routing, target selection, retrieval, FAQ matching, or as a factual
    assertion about weather, location, visits, or a next stop.
    """

    if control is None:
        return None
    parts = [
        "本条为系统表达要求，不是游客陈述，也不是景点事实或检索依据。",
    ]
    # A short decision or a short budget always wins over a longer suggestion.
    # Remaining time is not itself a promise that a narration lasts that long.
    if control.style == "short_narration" or control.time_budget == "short":
        parts.append("采用约 45 秒的简短现场讲解。")
    elif control.style == "full_narration" or control.time_budget in {"standard", "extended"}:
        parts.append("采用完整但简洁的现场讲解。")
    parts.append(
        "围绕一个容易理解的主题组织讲解，先回应游客的问题，"
        "选取资料中与主题相关的少量事实；适合时可提出一个可跳过的观察问题。"
        "观察建议不得假设游客在现场、景物可见或现场安全，"
        "资料不足时如实说明，不必凑足事实或强行互动。"
    )
    if control.interests:
        labels = [_INTEREST_LABELS[item] for item in control.interests if item in _INTEREST_LABELS]
        if labels:
            parts.append(f"在不偏离资料重点的前提下，可侧重{'、'.join(labels)}。")
    if control.weather_adaptation == "precipitation":
        parts.append("讲解保持利落，避免要求游客长时间驻足；不要陈述或推断天气实况。")
    if control.simulated:
        parts.append("相关情境为演示数据，不得声称来自实时监测。")
    parts.append(
        "只依据已发布资料讲解当前景点；不要声称游客已经到访，"
        "不要推断未提供的天气、室内外属性、开放状态或安全状态。"
    )
    return "".join(parts)
