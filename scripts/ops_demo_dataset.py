"""Deterministic synthetic operations records; does not access any database.

This module deliberately has no application imports and never reads .env.
It is a dataset building block, not a database initializer or a launcher.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


SCENARIOS = (
    ("灵山大佛有多高？", "灵山大佛通高88米。", "cache", "neutral"),
    ("请问灵山大佛高度是多少？", "灵山大佛通高88米。", "faq_exact", "neutral"),
    ("九龙灌浴的看点是什么？", "九龙灌浴以佛诞典故为叙事核心。", "faq_fuzzy", "positive"),
    ("九龙灌浴有什么寓意？", "九龙灌浴以佛诞典故为叙事核心。", "rag", "positive"),
    ("梵宫有什么看点？", "可以从建筑空间和佛教艺术陈设欣赏梵宫。", "rag", "positive"),
    ("带老人怎么安排游览？", "建议减少往返和台阶，先向游客中心确认当天无障碍信息。", "rag", "anxious"),
)

SHANGHAI = ZoneInfo("Asia/Shanghai")
BLIND_TOPICS = ("临时演出安排", "园区接驳车班次", "停车场实时余位", "雨天活动调整", "无障碍设施维护", "游客中心临时服务", "现场寄存空位", "节庆预约政策", "餐饮临时营业", "团队入园临时安排")
BLIND_VARIANTS = ("今天的信息", "本周的信息", "周末的信息", "最新通知", "临时调整", "现场安排", "预约说明", "服务情况")


def utc_text(local: datetime) -> str:
    return local.replace(tzinfo=SHANGHAI).astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds")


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
    blind_queries = [f"{topic}的{variant}是什么" for variant in BLIND_VARIANTS for topic in BLIND_TOPICS][:blind_count]
    blind_logs = {query: [] for query in blind_queries}
    for i in range(turns):
        session = i % sessions
        session_id = f"ops-demo:{session:05d}"
        # Weekends receive more observations without creating future timestamps.
        while True:
            current = first + timedelta(days=rng.randrange(30))
            if current.weekday() >= 5 or rng.random() < 0.65:
                break
        # Give the seed day a deterministic timestamp that is visible even
        # immediately after local midnight. Earlier days show a busier daytime.
        when = datetime.combine(current, datetime.min.time())
        if current != day:
            hour = rng.choices((8, 10, 12, 14, 16, 19), (4, 9, 6, 10, 7, 2))[0]
            when += timedelta(
                hours=hour, minutes=rng.randrange(60), seconds=rng.randrange(60),
            )
        query, answer, hit, emotion = rng.choice(SCENARIOS)
        if i < blind_count * 3:
            query = blind_queries[i % blind_count]
            answer = "目前没有可靠的实时资料，请以景区当日公告和现场咨询为准。"
            hit, emotion = "rag_insufficient", rng.choice(("neutral", "confused", "anxious"))
        created = utc_text(when)
        sources = [] if hit == "rag_insufficient" else [{"title": "合成演示资料：" + ("灵山大佛" if "大佛" in query else "景区游览说明"), "source": "synthetic-demo", "snippet": answer, "synthetic": True}]
        chats.append({"id": i + 1, "session_id": session_id, "raw_query": query,
                      "normalized_query": query, "answer": answer, "hit_level": hit,
                       "sources": sources, "latency_ms": rng.randint(80, 420) if hit in {"cache", "faq_exact", "faq_fuzzy"} else rng.randint(450, 2400),
                      "fused_emotion": emotion, "created_at": created})
        if hit == "rag_insufficient":
            blind_logs[query].append(created)
        if i < feedback:
            negative = hit == "rag_insufficient" or rng.random() < 0.12
            ratings.append({"chat_log_id": i + 1, "session_id": session_id,
                            "rating": "negative" if negative else "positive",
                            "reason_code": rng.choice(("accuracy", "detail", "recommendation", "latency", "other")) if negative else None,
                            "is_demo": True, "created_at": created})
    last_seen = {}
    for chat in chats:
        sid = chat["session_id"]
        last_seen[sid] = max(last_seen.get(sid, ""), chat["created_at"])
    for i in range(profiles):
        sid = f"ops-demo:{i:05d}"
        visitors.append({"session_id": sid, "audience_type": ("family", "senior", "general")[i % 3],
                         "last_seen_at": last_seen[sid]})
    blind_spots = [{"normalized_query": query, "status": "open", "hit_count": len(times),
                    "first_seen_at": min(times), "last_seen_at": max(times)} for query, times in blind_logs.items()]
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
