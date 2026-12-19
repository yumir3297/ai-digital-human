from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.selection import SelectionContext


# 预设路线关键词：全部路线诉求统一走“后端预设路线”口径，不再区分动态/静态。
# 原 dynamic_route 关键词（天气、客流、避峰、时长等）并入此表，由 RecommendEngine
# 按偏好从预设路线模板中选取，不再依赖外部编排服务。
ROUTE_KEYWORDS = {
    "路线",
    "路线推荐",
    "推荐路线",
    "规划路线",
    "线路",
    "游览线",
    "游览路线",
    "攻略",
    "怎么走",
    "怎么逛",
    "一日游",
    "半日",
    "朝圣",
    "带老人",
    "带小孩",
    "亲子游",
    "亲子路线",
    "老人",
    "避开人流",
    "避开人群",
    "避峰",
    "下雨",
    "天气",
    "客流",
    "拥挤",
    "实时",
    "动态",
    "三个小时",
    "3个小时",
    "半天",
    "帮我规划",
    "推荐",
    "两小时",
    "2小时",
    "一小时",
    "1小时",
}




COMPARISON_MARKERS = (
    "有什么区别",
    "有何区别",
    "的区别",
    "区别",
    "差异",
    "不同之处",
    "有什么不同",
    "有何不同",
    "哪个更",
    "哪一个更",
    "哪种更",
    "哪座更",
    "哪个好",
    "哪个更好",
    "哪个高",
    "哪个更高",
    "哪个大",
    "哪个更大",
    "哪个值得",
    "哪一个好",
    "哪一个高",
    "哪一个大",
    "哪座更高",
    "哪座更大",
    "谁更",
    "谁更高",
    "谁更大",
    "谁高",
    "谁大",
    "更值得",
    "不一样",
    "异同",
    "相差",
    "相比",
    "比起来",
    "比起",
    "怎么选",
    "怎么挑",
    "选哪个",
    "对比",
    "比较",
)

_COMPARISON_PREFIX = re.compile(
    r"(?:^|[，,。？?\s]|请|帮我|麻烦|想要?|能不能|可以)比较"
    r"(?!舒服|适合|好|差|多|少|快|慢|难|容易|喜欢|值得|重要|方便|凉快|累|远|近|大|小|高|低|长|短|新|旧|美|有趣|安静|热闹|便宜|贵|早|晚)"
)
_COMPARISON_SUFFIX = re.compile(r"比较(?:一下|下)?(?:[？?。！!]?\s*)$")

_NAVIGATION_MARKERS = (
    "怎么走",
    "怎么去",
    "怎么到",
    "如何走",
    "如何去",
    "如何到",
    "怎么前往",
    "前往",
    "导航",
    "带我去",
    "路线",
    "路线推荐",
    "规划路线",
    "游览路线",
    "线路",
    "攻略",
    "怎么逛",
    "怎么坐车",
    "步行",
    "入口在哪",
    "出口在哪",
    "停车场在哪",
    "在哪里",
    "在哪",
    "位置",
)


def is_comparison_query(query: str | None) -> bool:
    """Return whether the visitor is explicitly comparing multiple subjects."""
    text = (query or "").strip()
    if not text:
        return False
    if "对比" in text:
        return True
    if any(marker in text for marker in (
        "区别", "差异", "不同之处", "有什么不同", "有何不同", "不一样",
        "异同", "相差", "相比", "比起来", "比起", "更值得", "谁更",
        "谁更高", "谁更大", "谁高", "谁大", "怎么选", "怎么挑", "选哪个",
    )):
        return True
    if any(marker in text for marker in (
        "哪个更", "哪一个更", "哪种更", "哪座更", "哪个好", "哪个更好",
        "哪个高", "哪个更高", "哪个大", "哪个更大", "哪个值得",
        "哪一个好", "哪一个高", "哪一个大", "哪座更高", "哪座更大",
    )):
        return True
    if re.search(r"[\u4e00-\u9fff]{2,}比(?!较|如|起|方|率|赛|分)", text):
        return True
    if "哪个" in text and any(sep in text for sep in ("和", "与", "跟", "、", "还是")):
        return True
    return bool(_COMPARISON_PREFIX.search(text) or _COMPARISON_SUFFIX.search(text))


def is_navigation_query(query: str | None) -> bool:
    """Return whether the query asks for navigation, directions, or location."""
    text = (query or "").strip()
    if not text:
        return False
    return any(marker in text for marker in _NAVIGATION_MARKERS)


@dataclass(frozen=True, slots=True)
class IntentDecision:
    intent: str
    confidence: float
    matched_keywords: tuple[str, ...] = ()


class IntentRouter:
    """把游客提问归类为“预设路线”或“景区问答”两类。"""

    def detect(self, query: str, selection: SelectionContext | None = None) -> IntentDecision:
        normalized = (query or "").strip()
        if not normalized:
            return IntentDecision(intent="static_qa", confidence=0.0)

        if is_comparison_query(normalized):
            return IntentDecision(
                intent="static_qa",
                confidence=0.8,
                matched_keywords=("comparison",),
            )

        # 主动选择了“规划路线”模式：直接进入预设路线分支。
        if selection is not None and selection.mode == "route":
            return IntentDecision(
                intent="static_route",
                confidence=0.9,
                matched_keywords=("selection:route",),
            )

        route_hits = tuple(keyword for keyword in ROUTE_KEYWORDS if keyword in normalized)
        if route_hits:
            confidence = 0.85 if len(route_hits) >= 2 else 0.7
            return IntentDecision(
                intent="static_route",
                confidence=confidence,
                matched_keywords=route_hits,
            )

        return IntentDecision(intent="static_qa", confidence=0.55)
