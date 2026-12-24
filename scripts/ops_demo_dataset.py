"""Build deterministic synthetic operations records without opening any files or database."""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")
SCALES = {"light": (40, 20, 10, 6), "full": (4000, 2000, 1000, 80)}

# Each scenario has a stable subject, a route through the visit, and grounded
# excerpts from fictional demonstration material. No live service claims.
JOURNEYS = (
    ("family", ("亲子", "九龙灌浴"), "九龙灌浴", (
        ("我们带孩子来，想看九龙灌浴，怎么安排比较轻松？", "把九龙灌浴当作主站，前后只选一个就近景点，把休息时间留出来。"),
        ("快到九龙灌浴了，要怎么跟小朋友解释这个名字？", "可以先让孩子找出龙形喷水装置，再用一句话讲这是佛诞故事的场景。"),
        ("小朋友觉得九龙灌浴很有意思，还能给我讲讲画面里的故事吗？", "整个场景以佛诞典故为线索，可以顺着水景和莲花的变化观察叙事。"),
        ("看完九龙灌浴孩子累了，后面怎么少走一点？", "把休息和返程放在前面，是否继续游览以孩子体力和现场导览为准。"),
    )),
    ("senior", ("慢游", "无障碍"), "长辈慢游", (
        ("带长辈来，想走平缓一点，出发前先确认什么？", "先向游客中心确认无障碍通行条件，再按长辈体力决定今天的站点数。"),
        ("老人走不动了，我有点担心，接下来怎么走比较稳妥？", "先停下休息，再请现场人员指引可通行的平缓路线。"),
        ("我没听明白，去看大佛非得走台阶吗？", "先区分远观和近距离参观，再向现场人员确认当天可走的路线。"),
        ("我们打算早点回去，怎么安排比较省体力？", "不再增加景点，找就近工作人员确认返程动线及可用设施。"),
    )),
    ("culture", ("灵山梵宫", "建筑艺术"), "梵宫建筑", (
        ("我对灵山梵宫的建筑感兴趣，进去先看哪里？", "先看整体空间，再观察装饰细部与陈设。"),
        ("到了梵宫，观察穹顶时有什么线索？", "抬头观察穹顶构图，再比较光线和装饰层次。"),
        ("梵宫里的陈设该怎么欣赏？", "结合展签看作品的材质、题材与摆放位置。"),
        ("刚看完梵宫，怎么给同行的人总结这段讲解？", "用空间、光线和陈设三个关键词回顾，具体说明以现场展签为准。"),
    )),
    ("general", ("灵山大佛", "摄影"), "灵山大佛", (
        ("我想看灵山大佛，第一次看有什么观察顺序？", "先远看整体轮廓，再留意手势与衣纹。"),
        ("灵山大佛有多高？", "灵山大佛通高88米。"),
        ("大佛的手势有什么看点？", "可观察两手的姿势与方向，具体解释以现场说明为准。"),
        ("看完大佛想和家人合影，取景时要注意什么？", "找不阻碍游览通行的开阔位置，并遵守现场拍摄提示。"),
    )),
    ("leisure", ("五灯湖", "散步"), "五灯湖慢游", (
        ("我们想去五灯湖附近散步，怎样留足休息时间？", "少排一个站点，把湖边散步和休息放在同一个行程段。"),
        ("到五灯湖了，可以怎么欣赏周围的布景？", "顺着水面观察倒影与周边空间，在允许停留处慢慢看。"),
        ("散步后想找地方坐一下，应该留意什么？", "看看现场是否有开放的休息区，不在通道上停留。"),
        ("走累了想结束今天的行程，怎样少绕路？", "先看目前所在位置，再按现场导览选择返程方向。"),
    )),
    ("culture", ("五印坛城", "建筑艺术"), "五印坛城", (
        ("我想看五印坛城，参观之前先了解什么？", "先从整体造型入手，再结合现场导览理解建筑主题。"),
        ("到五印坛城后，可以从哪些角度看装饰？", "观察外部轮廓、色彩和装饰图案之间的关系。"),
        ("刚才讲得有点复杂，能简单说说怎么看五印坛城吗？", "先看外形，再看图案；想知道图案的含义时再读展签。"),
        ("离开五印坛城前，还有什么值得回头看一眼？", "从允许停留的地方回看整体轮廓，对照刚才观察到的细部。"),
    )),
)
FOLLOW_UPS = (
    (("到九龙灌浴前，怎么让孩子先猜一猜会看到什么？", "让孩子先找龙和莲花，看看它们在故事里怎样出现。"),
     ("小朋友只顾着看水，怎么把他的注意力拉回故事？", "请孩子选一个最喜欢的画面，再问他觉得那个画面发生了什么。"),
     ("准备离开九龙灌浴了，有什么适合一家人一起回顾的问题？", "可以各选一个印象最深的画面，比较大家看到的细节。")),
    (("长辈想慢慢走，什么时候该把后面的景点减掉？", "一旦感到疲劳就减少后续站点，把时间留给休息与返程。"),
     ("我们休息过了，怎么判断要不要再去看大佛？", "先问长辈是否愿意继续，选择能随时折返的线路。"),
     ("不打算继续走了，向工作人员问路时怎么描述位置？", "报出最近的导览牌、路口或建筑标志，并说明需要少台阶的路线。")),
    (("进梵宫前，怎么向朋友解释为什么要先看整体？", "先了解空间怎样组织，再看局部装饰才容易理解它和整体的关系。"),
     ("刚才看到的两处装饰，怎么比较它们的做法？", "分别看材质、纹样和位置，最后结合展签核对。"),
     ("想把梵宫的参观笔记写短些，该记下哪几项？", "记下空间印象、一个装饰细节和相应的展签线索。")),
    (("远看灵山大佛，先找哪些轮廓细节？", "先看衣纹、站姿和双手的轮廓，再留意各部分的比例。"),
     ("离大佛近一些以后，还值得看哪些细节？", "可以对照先前远看到的轮廓，进一步观察衣纹和手势。"),
     ("想留一张能记住游览过程的照片，该拍什么？", "可以选择一个印象最深的细部，同时留意参观区域的拍摄提示。")),
    (("在五灯湖想多待一会儿，该从行程里删掉什么？", "优先删去绕路且并非必看的站点，保留足够返程时间。"),
     ("我们看到湖面倒影了，接下来想慢慢走，怎么安排？", "沿现场允许通行的区域慢走，遇到拥堵就提前折返。"),
     ("在湖边休息完，需要确认哪些返程信息？", "先确认当前位置和出口方向，再向现场人员核对可用动线。")),
    (("参观五印坛城前，怎么分辨整体造型和局部装饰？", "先看建筑的外轮廓，再把视线移到局部色彩与图案。"),
     ("五印坛城的颜色和纹样一起看，有什么简单方法？", "先选一处装饰，分别记下主色和重复出现的图案。"),
     ("离开前想留一条关于五印坛城的游览笔记，怎么写？", "用一句话记下整体造型，再补一个印象深的局部细节。")),
)

# Alternate intents for the four visit stages, based on the project's demo
# FAQ and showcase material (backend/app/db/bootstrap_{demo,showcase}_data.py).
ALTERNATE_STEPS = (
    (("看完九龙灌浴还能带孩子去看什么？", "可以把百子戏弥勒作为备选，是否继续以体力和现场开放为准。"),
     ("九龙灌浴莲花中升起来的是谁？", "这是太子佛像，莲花和喷水装置共同呈现佛诞典故。"),
     ("九龙灌浴的水柱是在讲哪一段？", "龙形装置喷水表现九龙吐水为太子沐浴的情节。"),
     ("孩子问这个是喷泉还是故事表演，怎么答？", "它用喷泉、音乐和动态装置讲故事，喷泉是表演的一部分。")),
    (("一家人走路速度不一样，游览前怎么商量？", "先约定会合地点和休息节奏，有长辈同行时把可折返性放在前面。"),
     ("长辈想远看大佛，不想一定走到跟前，可以吗？", "可以先考虑远观，按现场导览选择能停留且方便折返的位置。"),
     ("我没听懂，问无障碍路线时要说清哪些事？", "告诉工作人员当前位置、目标景点，以及能否走台阶、是否使用轮椅。"),
     ("老人今天已经走累了，能先把哪些安排放掉？", "先取消可选的远距离站点，留出休息与返程时间。")),
    (("如果只有十几分钟看梵宫，先看什么比较值？", "先看空间布局和穹顶，再选一处装饰配合展签细看。"),
     ("刚进灵山梵宫，怎么找到建筑讲解的重点？", "观察大厅的空间组织，然后用穹顶和陈设各找一个例子。"),
     ("梵宫适合只看建筑不听完整讲解吗？", "可以按整体空间、装饰、陈设的顺序参观，细节可从现场展签补充。"),
     ("想回去查梵宫里看到的作品，当时该记什么？", "记下展签上的名称和作品所在区域，方便之后核对。")),
    (("第一次看灵山大佛，远处先注意什么？", "从站姿和整体比例入手，再看衣纹和两只手的方向。"),
     ("大佛的88米包括底下的莲花座吗？", "包括。资料中佛体高79米，莲花座高9米，合计88米。"),
     ("为什么隔远一点也值得看看灵山大佛？", "远处更容易观察完整轮廓和比例，走近后适合补看手势和衣纹。"),
     ("大佛看完了，想给朋友讲一两个细节该讲什么？", "可以先说整体高度，再选一个自己观察到的手势或衣纹细节。")),
    (("只想散步不赶景点，五灯湖这一段怎么安排？", "给湖边停留和返程留出余量，不必把附近景点都排进去。"),
     ("五灯湖的倒影适合从什么角度观察？", "可以在允许停留的位置换个角度，比较水面倒影和岸边布景。"),
     ("五灯湖这里人多，想慢一点走怎么办？", "按现场通行提示走，先让出通道，找可停留处再观景。"),
     ("在湖边坐了一会儿，怕回去绕路，先核对什么？", "先确认所在岸段和出口方向，再对照现场导览。")),
    (("五印坛城主要展示哪一类文化？", "这里展示藏传佛教文化，包括唐卡及坛城艺术。"),
     ("五印坛城的‘坛城’指的是建筑本身吗？", "坛城也是藏传佛教的艺术题材，这里可结合立体坛城展示和建筑观察。"),
     ("在五印坛城看到唐卡时，先看哪些地方？", "先看画面构图和色彩，再结合展签辨认题材。"),
     ("参观完坛城，怎么区分刚才看到的唐卡和建筑装饰？", "按展签区分绘画作品和建筑上的装饰，再分别记录一个细节。")),
)

LIVE_QUESTIONS = (
    ("接驳车下一班几点发车", "接驳车还要等多久", "实用信息"),
    ("九龙灌浴会临时取消吗", "九龙灌浴现在正常演出吗", "实用信息"),
    ("还有可以借用的轮椅吗", "轮椅现在还能借到吗", "实用信息"),
    ("停车场还有空位吗", "现在车停在哪个停车场还有位", "实用信息"),
    ("梵宫需要排多久的队", "梵宫目前等候时间是多久", "实用信息"),
    ("现场行李寄存柜还有空位吗", "现在还能现场寄存行李吗", "实用信息"),
    ("游客中心的饮水点还能用吗", "现在还可以到游客中心接水吗", "实用信息"),
    ("无障碍通道有临时施工吗", "无障碍通道现在还开放吗", "实用信息"),
)
CONTEXTS = ("今天", "这个周末", "下雨时", "上午入园时", "午饭后", "傍晚", "节假日", "带孩子入园时", "和长辈同行时", "团队抵达时")
FIXED_QUESTIONS = (
    ("本机演练的亲子集章卡在哪里领取？", "演练用的亲子集章卡到哪里拿？", "实用信息"),
    ("本机演练的建筑观察卡怎么使用？", "演练用的建筑观察卡有哪些步骤？", "景点信息"),
)
RESOLVED_QUESTIONS = (
    ("rain-route", "下雨时怎样调整室内游览路线？", "碰上下雨怎么安排室内游览？", "游览路线",
     "先核对室内场馆开放和预约规则，再沿开放动线游览；遇到临时调整向现场工作人员确认。都不开放时不要在户外勉强赶路。"),
    ("guide-booking", "怎样咨询人工讲解预约？", "想约人工讲解要先准备什么？", "实用信息",
     "准备到访日期、人数、预计停留时长和语言需求，向游客中心咨询人工讲解的预约方式及当天可用时段。"),
)
POLICY_PREFIX = {
    "clarify": "我换个简单的说法。", "reassure": "先把眼下能做的事理清。",
    "service_recovery": "抱歉这次没能直接解决您的问题。",
}
HIT_PATHS = ("cache", "faq_exact", "faq_fuzzy", "rag")
LATENCY = {"cache": (40, 150), "faq_exact": (85, 230), "faq_fuzzy": (130, 390),
           "rag": (500, 2600), "rag_insufficient": (420, 1450)}


def utc_text(local: datetime) -> str:
    return local.replace(tzinfo=SHANGHAI).astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds")


def source_for(title: str, snippet: str, *, faq: bool = False) -> dict:
    kind = "答疑卡" if faq else "游览手册"
    return {"title": f"本机合成{kind} · {title}", "source": "synthetic-demo", "snippet": snippet, "synthetic": True}


def normalized_question(raw: str) -> str:
    # Match the punctuation handling for these authored inputs so asking the
    # canonical sample again can refer to the same stored blind-spot key.
    return re.sub(r"[？?！!，,。]+", " ", raw).strip()


def build_chat(rng, sid, when, query, normalized, answer, hit, emotion, sources) -> dict:
    voice = rng.random() < 0.29
    audio = None
    if voice and rng.random() < 0.82:
        audio = ("confused" if emotion == "neutral" else "anxious") if rng.random() < 0.18 else emotion
    conflict = audio not in (None, emotion, "neutral") and emotion != "neutral"
    fused = audio if emotion == "neutral" and audio is not None else emotion
    intensity = {"neutral": (0.12, 0.28), "positive": (0.42, 0.67), "confused": (0.40, 0.68),
                 "anxious": (0.56, 0.83), "dissatisfied": (0.49, 0.78)}
    strategy = "neutral"
    if hit in ("rag", "rag_insufficient"):
        if fused == "dissatisfied":
            strategy = "service_recovery"
        elif fused == "anxious" and (hit == "rag_insufficient" or rng.random() < 0.72):
            strategy = "reassure"
        elif fused == "confused" or (hit == "rag_insufficient" and rng.random() < 0.38):
            strategy = "clarify"
        elif fused == "positive" and hit == "rag":
            strategy = "positive"
    if strategy in POLICY_PREFIX:
        answer = POLICY_PREFIX[strategy] + answer
    confidence_range = (0.42, 0.69) if conflict else (0.72, 0.97)
    return {"session_id": sid, "raw_query": query, "normalized_query": normalized, "answer": answer,
            "hit_level": hit, "sources": sources,
            "latency_ms": rng.randint(*LATENCY[hit]) + (rng.randint(100, 470) if voice else 0),
            "input_mode": "voice" if voice else "text", "text_emotion": emotion, "audio_emotion": audio,
            "fused_emotion": fused, "emotion_confidence": round(rng.uniform(*confidence_range), 3),
            "emotion_intensity": round(rng.uniform(*intensity[fused]), 3), "emotion_conflict": conflict,
            "emotion_modalities": ["text", "audio"] if audio is not None else ["text"],
            "response_strategy": strategy, "created_at": utc_text(when)}


def build_slots(rng, day, session_count, cutoff):
    first = day - timedelta(days=29)
    days = [first + timedelta(days=i) for i in range(30)]
    counts = []
    for _ in range(session_count // 2):
        size = rng.choice((3, 4, 5, 5, 5))
        counts.extend((size, 10 - size))
    rng.shuffle(counts)
    hours, weights = (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18), (3, 7, 12, 11, 7, 8, 12, 10, 8, 4, 2)
    # Leave time for the remaining turns and delayed ratings before the cutoff.
    last_start = cutoff - timedelta(minutes=42)
    today_hours = [(hour, weight) for hour, weight in zip(hours, weights)
                   if datetime.combine(day, time(hour)) <= last_start]
    if not today_hours:
        days.pop()
    traffic = [(1.6 if d.weekday() >= 5 else 1) *
               (sum(weight for _, weight in today_hours) / sum(weights) if d == day else 1) for d in days]
    visits = days + rng.choices(days, traffic, k=session_count - len(days))
    rng.shuffle(visits)
    slots = []
    for i, (visit, count) in enumerate(zip(visits, counts)):
        visit_hours, visit_weights = zip(*today_hours) if visit == day else (hours, weights)
        start = datetime.combine(visit, time(rng.choices(visit_hours, visit_weights)[0]))
        span = min(3599, int((last_start - start).total_seconds())) if visit == day else 3599
        start += timedelta(seconds=rng.randint(0, span))
        when = start
        for turn in range(count):
            if turn:
                when += timedelta(seconds=rng.randint(43, 375))
            slots.append((when, i, turn, count))
    return sorted(slots)


def schedule_blind_spots(rng, day, blind_count, slots):
    # Use at most one middle turn per session; arrival and departure still
    # belong to the same visitor journey.
    cutoff = datetime.combine(day - timedelta(days=12), time.min)
    middle = [slot for slot in slots if slot[2] == slot[3] // 2]
    past = [slot for slot in middle if slot[0] < cutoff]
    recent = [slot for slot in middle if cutoff < slot[0] and slot[0].date() < day]
    rng.shuffle(past)
    rng.shuffle(recent)
    plans, spots, faqs = {}, [], []
    for index, (key, canonical, alternate, category, answer) in enumerate(RESOLVED_QUESTIONS):
        count = ((4, 2) if blind_count == 6 else (34, 19))[index]
        faq_id = f"ops-demo-history-{key}"
        sources = [source_for(canonical, answer, faq=True)]
        spotted = [past.pop() for _ in range(count)]
        resolved_at = utc_text(cutoff)
        aliases = [canonical, alternate, normalized_question(canonical), normalized_question(alternate)]
        faqs.append({"id": faq_id, "category": category, "aliases": aliases, "answer": answer,
                     "sources": [source["title"] for source in sources], "created_at": resolved_at})
        for raw, slot in zip((canonical, alternate), (recent.pop(), recent.pop())):
            plans[slot] = (raw, normalized_question(canonical), answer, "faq_exact", "neutral", sources)
        spots.append(blind_record(plans, spotted, canonical, alternate, category, faq_id=faq_id, resolved_at=resolved_at))

    candidates = past + recent
    rng.shuffle(candidates)
    cases = [(f"{context}，{q}？", f"{context}，{alternate}？", category)
             for context in CONTEXTS for q, alternate, category in LIVE_QUESTIONS]
    cases.insert(0, FIXED_QUESTIONS[0])
    cases.insert(3, FIXED_QUESTIONS[1])
    for index, (canonical, alternate, category) in enumerate(cases[:blind_count - len(spots)]):
        count = (8, 5, 3, 1)[index] if blind_count == 6 else max(1, 64 // (1 + index // 2))
        today_slot = next((slot for slot in middle if slot[0].date() == day), None) if index == 0 else None
        spotted = [candidates.pop() for _ in range(count - (today_slot is not None))]
        if today_slot is not None:
            spotted.append(today_slot)
        spots.append(blind_record(plans, spotted, canonical, alternate, category))
    return plans, spots, faqs


def blind_record(plans, spotted, canonical, alternate, category, *, faq_id=None, resolved_at=None):
    spotted.sort()
    raw_queries = (canonical, alternate)
    normalized = normalized_question(canonical)
    for index, slot in enumerate(spotted):
        raw = raw_queries[index % len(raw_queries)]
        emotion = ("neutral", "confused", "anxious", "dissatisfied")[index % 4]
        plans[slot] = (raw, normalized, "现有资料不能确认您问的情况，请以游客中心或现场公告为准。",
                       "rag_insufficient", emotion, [])
    return {"normalized_query": normalized, "raw_query_samples": list(raw_queries[:len(spotted)]),
            "status": "resolved" if faq_id else "open", "category": category, "hit_count": len(spotted),
            "first_seen_at": utc_text(spotted[0][0]), "last_seen_at": utc_text(spotted[-1][0]),
            "resolution_type": "faq" if faq_id else None, "resolved_faq_id": faq_id,
            "resolved_knowledge_id": None, "resolved_at": resolved_at}


def build_feedback(rng, chats, day, count):
    # Reserve some recent feedback, then sample by path across the window.
    # Blind responses can be useful; slower or irrelevant successful answers
    # can still be rated poorly. Leave other answers unrated.
    today = utc_text(datetime.combine(day, time.min))
    week = utc_text(datetime.combine(day - timedelta(days=6), time.min))
    by_path = defaultdict(list)
    for chat in chats:
        by_path[chat["hit_level"]].append(chat)
    negative_reasons = {
        "accuracy": "希望再核对一下资料。", "detail": "还想知道具体该去哪里确认。",
        "recommendation": "建议没太贴合我们的游览安排。", "latency": "这次等得有点久。",
    }
    quotas = {hit: max(1, round(count * fraction)) for hit, fraction in
              (("rag_insufficient", 0.18), ("cache", 0.10), ("faq_exact", 0.20), ("faq_fuzzy", 0.15))}
    quotas["rag"] = count - sum(quotas.values())
    sampled = []
    for hit, pool in by_path.items():
        same_day = [chat for chat in pool if chat["created_at"] >= today]
        recent = [chat for chat in pool if week <= chat["created_at"] < today]
        quota = quotas[hit]
        reserve = rng.sample(same_day, min(len(same_day), max(1, quota // 30)))
        if recent and len(reserve) < quota:
            reserve.extend(rng.sample(recent, min(len(recent), max(1, quota // 7), quota - len(reserve))))
        selected = {chat["id"] for chat in reserve}
        remaining = [chat for chat in pool if chat["id"] not in selected]
        sampled.extend(reserve + rng.sample(remaining, min(len(remaining), quota - len(reserve))))
    if len(sampled) < count:
        selected = {chat["id"] for chat in sampled}
        sampled.extend(rng.sample([chat for chat in chats if chat["id"] not in selected], count - len(sampled)))
    # Give even the smallest scale a useful feedback filter: high-friction
    # misses merit a review, alongside at least one successful response.
    least_helpful = max((chat for chat in sampled if chat["hit_level"] == "rag_insufficient"),
                        key=lambda chat: chat["latency_ms"])
    most_helpful = min((chat for chat in sampled if chat["sources"]), key=lambda chat: chat["latency_ms"])
    ratings = []
    for chat in sorted(sampled, key=lambda c: c["id"]):
        hit = chat["hit_level"]
        slow = chat["latency_ms"] > 1900
        probability = 0.60 if hit == "rag_insufficient" else 0.25 if slow else 0.11
        negative = rng.random() < probability
        if chat is least_helpful or chat is most_helpful:
            negative = chat is least_helpful
        reason = None
        if negative:
            reasons = ("detail", "recommendation") if hit == "rag_insufficient" else ("accuracy", "detail", "recommendation")
            reason = "latency" if slow and rng.random() < 0.65 else rng.choice(reasons)
        comment = negative_reasons[reason] if negative else ("知道下一步该到哪里确认了。" if hit == "rag_insufficient" else "信息清楚，方便接着游览。")
        created = datetime.fromisoformat(chat["created_at"]) + timedelta(seconds=rng.randint(8, 240))
        ratings.append({"chat_log_id": chat["id"], "session_id": chat["session_id"], "rating": "negative" if negative else "positive",
                        "reason_code": reason, "comment": comment, "is_demo": True,
                        "created_at": created.isoformat(sep=" ", timespec="microseconds")})
    return ratings


def build_dataset(day: date, scale: str = "full", *, cutoff: datetime | None = None) -> dict:
    """Build reproducible Shanghai records through a local, naive cutoff."""
    if scale not in SCALES:
        raise ValueError("scale must be light or full")
    cutoff = cutoff or datetime.combine(day + timedelta(days=1), time.min)
    rng = random.Random(f"ops-demo-v3:{day.isoformat()}:{scale}")
    sessions, profile_count, feedback_count, blind_count = SCALES[scale]
    slots = build_slots(rng, day, sessions, cutoff)
    plans, spots, faqs = schedule_blind_spots(rng, day, blind_count, slots)
    journey_choices = [rng.randrange(len(JOURNEYS)) for _ in range(sessions)]
    chats, visitors = [], []
    for log_id, slot in enumerate(slots, 1):
        when, session, turn, count = slot
        sid = f"ops-demo:{session:05d}"
        journey = journey_choices[session]
        audience, tags, subject, steps = JOURNEYS[journey]
        if slot in plans:
            chat = build_chat(rng, sid, when, *plans[slot])
        else:
            early, middle, late = FOLLOW_UPS[journey]
            expanded = (steps[0], early, steps[1], middle, steps[2], late, steps[3])
            step = turn * (len(expanded) - 1) // (count - 1)
            alternate = step % 2 == 0 and rng.random() < 0.44
            query, answer = ALTERNATE_STEPS[journey][step // 2] if alternate else expanded[step]
            lookup = step == 2 and journey in (0, 3, 5)
            hit = rng.choices(HIT_PATHS, (14, 48, 16, 22) if lookup else
                              (10, 13, 17, 60) if step in (0, 3, 6) else (17, 24, 16, 43))[0]
            emotion = ("confused" if any(term in query for term in ("没听", "有点复杂")) else
                       "anxious" if any(term in query for term in ("担心", "怕回去")) else
                       "positive" if "有意思" in query or (step >= 4 and rng.random() < 0.15) else "neutral")
            sources = [source_for(subject, answer, faq=hit.startswith("faq"))]
            chat = build_chat(rng, sid, when, query, normalized_question(query), answer, hit, emotion, sources)
        chat["id"] = log_id
        chats.append(chat)
        if turn == count - 1 and session < profile_count:
            visitors.append({"session_id": sid, "audience_type": audience, "preference_tags": list(tags),
                             "last_seen_at": chat["created_at"]})
    return {"synthetic": True, "seed_date": day.isoformat(), "previous_period": None,
            "chats": chats, "visitors": visitors, "feedback": build_feedback(rng, chats, day, feedback_count),
            "blind_spots": spots, "faqs": faqs}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--scale", choices=SCALES, default="light")
    args = parser.parse_args()
    json.dump(build_dataset(args.date, args.scale), sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
