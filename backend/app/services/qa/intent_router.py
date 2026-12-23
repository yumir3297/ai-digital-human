from __future__ import annotations

from dataclasses import dataclass

from app.schemas.selection import SelectionContext


WEATHER_TERMS = ("天气", "下雨", "下雪", "气温", "降雨")
CROWD_TERMS = ("客流", "拥挤", "人多", "人少", "排队")
FACILITY_TERMS = ("卫生间", "洗手间", "厕所", "停车场", "游客中心", "服务台", "医务室", "出口", "无障碍通道")
ARRANGEMENT_TERMS = ("门票", "票价", "票务", "开放", "开门", "关门", "闭园", "停演", "演出", "轮椅", "无障碍")

# 天气、客流是规划时的附带条件，单独出现时不能触发预设路线。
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

ROUTE_PLANNING_TERMS = ("路线", "线路", "行程", "攻略", "规划", "怎么逛", "一日游", "半日游", "怎么玩")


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

        live_hits = tuple(term for term in (*WEATHER_TERMS, *CROWD_TERMS) if term in normalized)
        has_planning_request = any(term in normalized for term in ROUTE_PLANNING_TERMS)
        is_service_question = live_hits or any(term in normalized for term in (*FACILITY_TERMS, *ARRANGEMENT_TERMS))
        if not has_planning_request and is_service_question:
            return IntentDecision(intent="static_qa", confidence=0.7, matched_keywords=live_hits)

        # 对其他问题保留游客主动选择的“规划路线”模式。
        if selection is not None and selection.mode == "route":
            return IntentDecision(
                intent="static_route",
                confidence=0.9,
                matched_keywords=("selection:route",),
            )

        route_hits = tuple(keyword for keyword in ROUTE_KEYWORDS if keyword in normalized)
        if route_hits or has_planning_request:
            route_hits = route_hits + live_hits
            confidence = 0.85 if len(route_hits) >= 2 else 0.7
            return IntentDecision(
                intent="static_route",
                confidence=confidence,
                matched_keywords=route_hits,
            )

        return IntentDecision(intent="static_qa", confidence=0.55)
