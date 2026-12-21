"""Conservative, fact-free social fast path for the opt-in conversation pilot."""
from __future__ import annotations

# Exact matches only. Do not handle short affirmations, mixed requests, safety,
# stops, route confirmations or situational claims in this pilot.
_REPLIES = {
    "你好": "你好呀，很高兴陪你游览。",
    "您好": "您好，很高兴陪您游览。",
    "嗨": "嗨，很高兴见到你。",
    "谢谢": "不客气，祝你玩得开心。",
    "谢谢你": "不客气，祝你玩得开心。",
    "谢谢您": "不客气，祝您玩得开心。",
    "多谢": "不客气。",
}


def social_acknowledgement(query: str) -> str | None:
    """Return a brief acknowledgement only for an exact, pure social utterance."""
    normalized = query.strip().rstrip("。！!，,~～").strip()
    return _REPLIES.get(normalized)
