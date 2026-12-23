"""Deterministic synthetic operations records; does not access any database.

This module deliberately has no application imports and never reads .env.
It is a dataset building block, not a database initializer or a launcher.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, datetime, timedelta


SCENARIOS = (
    ("灵山大佛有多高？", "灵山大佛通高88米。", "cache", "neutral"),
    ("九龙灌浴有什么寓意？", "九龙灌浴以佛诞典故为叙事核心。", "rag", "positive"),
    ("梵宫有什么看点？", "可以从建筑空间和佛教艺术陈设欣赏梵宫。", "rag", "positive"),
    ("带老人怎么安排游览？", "建议减少往返和台阶，先向游客中心确认当天无障碍信息。", "rag", "anxious"),
    ("今天有什么临时活动？", "临时活动请以景区当日公告为准。", "miss", "neutral"),
    ("停车场还有空位吗？", "我没有实时余位信息，请按现场指引停车。", "miss", "confused"),
)


def build_dataset(day: date, scale: str = "full") -> dict:
    """Build the same synthetic records for the same date and scale.

    The window includes the supplied date and 29 preceding calendar days;
    no preceding-period records are manufactured.
    """
    if scale not in ("light", "full"):
        raise ValueError("scale must be light or full")
    rng = random.Random(f"ops-demo-v1:{day.isoformat()}:{scale}")
    sessions, turns, profiles, feedback, blind_count = (
        (4000, 20000, 2000, 1000, 80) if scale == "full" else (40, 200, 20, 10, 6)
    )
    chats = []
    visitors = []
    ratings = []
    first = day - timedelta(days=29)
    for i in range(turns):
        session = i % sessions
        session_id = f"ops-demo:{session:05d}"
        # Weekends receive more observations without creating future timestamps.
        while True:
            current = first + timedelta(days=rng.randrange(30))
            if current.weekday() >= 5 or rng.random() < 0.65:
                break
        when = datetime.combine(current, datetime.min.time()) + timedelta(
            hours=rng.choices((8, 10, 12, 14, 16, 19), (4, 9, 6, 10, 7, 2))[0],
            minutes=rng.randrange(60), seconds=rng.randrange(60),
        )
        query, answer, hit, emotion = rng.choice(SCENARIOS)
        chats.append({"id": i + 1, "session_id": session_id, "raw_query": query,
                      "normalized_query": query, "answer": answer, "hit_level": hit,
                      "fused_emotion": emotion, "created_at": when.isoformat()})
        if i < feedback:
            ratings.append({"chat_log_id": i + 1, "session_id": session_id,
                            "rating": "negative" if hit == "miss" else "positive",
                            "is_demo": True, "created_at": when.isoformat()})
    last_seen = {}
    for chat in chats:
        sid = chat["session_id"]
        last_seen[sid] = max(last_seen.get(sid, ""), chat["created_at"])
    for i in range(profiles):
        sid = f"ops-demo:{i:05d}"
        visitors.append({"session_id": sid, "audience_type": ("family", "senior", "general")[i % 3],
                         "last_seen_at": last_seen[sid]})
    blind_spots = [{"normalized_query": f"临时活动资料不足（合成样本{i + 1}）",
                    "status": "open", "hit_count": 1} for i in range(blind_count)]
    return {"synthetic": True, "seed_date": day.isoformat(), "previous_period": None,
            "chats": chats, "visitors": visitors, "feedback": ratings, "blind_spots": blind_spots}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--scale", choices=("light", "full"), default="light")
    args = parser.parse_args()
    json.dump(build_dataset(args.date, args.scale), __import__("sys").stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
