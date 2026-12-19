from __future__ import annotations

import re

from app.schemas.chat import ChatRequest


_LINGSHAN_ATTRACTIONS = [
    "灵山大佛", "大佛", "灵山梵宫", "梵宫", "九龙灌浴", "五印坛城",
    "坛城", "五明桥", "五智门", "五灯湖", "佛教文化博览馆", "佛足坛",
    "拈花堂", "拈花广场", "无尽意斋", "曼飞龙塔", "梵天花海",
    "大照壁", "灵山大照壁", "百子戏弥勒", "祥符禅寺",
    "菩提大道", "阿育王柱", "降魔浮雕", "香月花街", "鹿鸣谷",
    "灵山胜境", "灵山",
]
_SORTED_ATTRACTIONS = tuple(sorted(_LINGSHAN_ATTRACTIONS, key=len, reverse=True))

_PERSONA_AUDIENCE_MAP = {"hanfu": "culture", "monk": "culture", "modern": "free"}
_TOPIC_AUDIENCE_HINTS = {
    "family": "family", "blessing": "culture", "history": "culture",
    "architecture": "culture", "routes": "free", "dining": "leisure",
    "practical": "general",
}

# 只有游客明确表达偏好时才把问题里的景点记成兴趣。普通询问（“大佛在哪里”）
# 只是检索对象，不能当作“喜欢/去过”。第三人称、假设、转述、疑问和否定都要留在
# 正向兴趣之外；有歧义时宁可不记，避免把别人的偏好写进游客画像。
_POSITIVE_PREFERENCE_CUES = (
    "喜欢", "偏爱", "偏好", "感兴趣", "想看", "想去看", "想去", "期待", "吸引我",
)
_NEGATIVE_PREFERENCE_CUES = (
    "不喜欢", "不太喜欢", "不大喜欢", "不是很喜欢",
    "不想", "不想看", "不想去",
    "不感兴趣", "不太感兴趣", "不大感兴趣", "没兴趣", "没有兴趣",
    "别推荐", "不要推荐", "讨厌", "反感", "避开", "不去", "不看",
    "不用推荐", "无需推荐",
)
_QUESTION_PREFERENCE_CUES = (
    "喜不喜欢", "是否喜欢", "是不是喜欢", "感不感兴趣", "想不想",
    "是否", "是不是", "还是", "难道",
    "谁", "哪", "什么", "怎么", "为什么", "多少", "吗", "呢",
)
_EXCLUSION_CUES = ("除了", "除开", "不含", "不包括", "排除")
_HYPOTHETICAL_MARKERS = (
    "如果", "要是", "假如", "倘若", "假设", "假使", "万一", "的话",
    "比如", "例如", "譬如", "设想", "想象", "若是", "若要",
)
_REPORTED_CUES = (
    "听说", "据说", "传说", "有人说", "别人说", "朋友说", "他说", "她说",
    "他们说", "她们说", "你说", "您说", "网上说", "导游说", "工作人员说",
    "介绍说", "告诉我", "跟我说", "告诉他", "告诉她", "告诉他们",
    "转述", "原话",
)
_THIRD_PARTY_REPORT = re.compile(
    r"(?:他|她|他们|她们|我?朋友|我?孩子|家人|别人|有人|大家|谁|您|你)"
    r"(?:们)?(?:都|也|很|特别|比较|最|就|还)?"
    r"(?:说|告诉|表示|认为|觉得|提到|介绍|推荐|希望|建议)(?!的)"
)
# 通用保守否定：否定词 + 程度/情态词后紧跟正向偏好词。
# 覆盖“不太想去 / 不怎么喜欢 / 不是很感兴趣 / 没那么喜欢 / 不是特别喜欢”等变体。
_NEGATED_POSITIVE = re.compile(
    r"(?:(?:不|没|别|勿|未)"
    r"(?:太|大|怎么|是|很|特别|特|非常|咋|那么|这么|有|要|会|能|再|愿意|"
    r"打算|觉得|都|也|想|可能|至于|算|够|多|十分)*|算不上|谈不上|说不上)"
    r"(?=(?:喜欢|偏爱|偏好|感兴趣|想看|想去看|想去|期待|吸引我))"
)
_SELF_SUBJECT_MARKERS = ("我们", "咱们", "我", "咱", "本人")
_NON_SELF_SUBJECT_MARKERS = (
    "你们", "您", "你", "他们", "她们", "他", "她",
    "朋友", "好友", "友人", "闺蜜", "哥们", "兄弟", "姐妹",
    "孩子", "小孩", "娃", "老人", "家人",
    "父母", "妈妈", "爸爸", "妈", "爸", "爹", "娘",
    "儿子", "女儿", "哥", "姐", "弟", "妹",
    "叔", "姨", "舅", "爷", "奶", "伯", "婶", "嫂",
    "同事", "同学", "室友", "同伴", "同行", "队友", "团友",
    "别人", "大家", "有人", "谁", "游客", "导游", "工作人员",
    "领导", "老板", "老师",
    "爱人", "老婆", "老公", "丈夫", "妻子", "先生", "太太",
    "对象", "伴侣", "男友", "女友", "男朋友", "女朋友", "亲戚", "对方", "人家",
)
_CLAUSE_SPLIT = re.compile(r"[，,。！？!?；;、\n]|但是|不过|可是|然而|但")


def infer_audience_type(request: ChatRequest) -> str:
    selection = request.selection
    if selection is not None:
        if selection.audience_type:
            return selection.audience_type
        if selection.mode == "topic" and selection.topic_key:
            return _TOPIC_AUDIENCE_HINTS.get(selection.topic_key, "general")
    if request.persona:
        return _PERSONA_AUDIENCE_MAP.get(request.persona, "general")
    return "general"


def extract_interests(request: ChatRequest) -> list[str]:
    """提取可安全写入游客画像的兴趣。

    来源只有两类：
    1. 前端显式选择（selection.interests）；若本轮文本明确否定同名项则不保留；
    2. 本轮明确表达偏好的句子中提到的景点。

    不再扫描整句中的所有景点名——问“灵山大佛在哪里”只是在提问，不代表偏好，
    更不能据此推断游客已经到访。
    """
    interests: list[str] = []
    selection = request.selection
    if selection is not None:
        for item in selection.interests:
            tag = str(item).strip()
            if not tag or tag in interests:
                continue
            if _is_negated_mention(tag, request.query):
                continue
            interests.append(tag)

    for attraction in _explicit_attraction_interests(request.query):
        if attraction not in interests:
            interests.append(attraction)
    return interests[:8]


def resolve_narration_audience(request: ChatRequest) -> str:
    """Resolve child/adult/expert narration without promoting route styles to expert."""
    if request.audience:
        return request.audience
    return "child" if infer_audience_type(request) == "family" else "adult"


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_SPLIT.split(text or "") if part.strip()]


def _is_negated_mention(term: str, text: str) -> bool:
    """Only a clear first-person negation may remove an explicit selection.

    “我朋友不喜欢大佛”“如果我不喜欢大佛”“他说我不喜欢大佛”都不是游客本人的
    明确否定，不能据此删除显式选择。
    """
    for clause in _clauses(text):
        if term not in clause or _blocks_self_preference(clause):
            continue
        position = _first_negative_position(clause)
        if position is not None and _subject_before(clause, position) == "self":
            return True
    return False


def _first_negative_position(clause: str) -> int | None:
    positions = [
        position
        for cue in _NEGATIVE_PREFERENCE_CUES
        if (position := clause.find(cue)) >= 0
    ]
    positions.extend(match.start() for match in _NEGATED_POSITIVE.finditer(clause))
    return min(positions) if positions else None


def _has_negative_preference(clause: str) -> bool:
    return _first_negative_position(clause) is not None


def _first_positive_cue(clause: str) -> tuple[int, str] | None:
    matches = [
        (position, cue)
        for cue in _POSITIVE_PREFERENCE_CUES
        if (position := clause.find(cue)) >= 0
    ]
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], -len(item[1])))
    return matches[0]


def _subject_before(clause: str, cue_start: int) -> str | None:
    """看偏好词之前最近的主语是“本人”还是他人。"""
    prefix = clause[:cue_start]
    markers: list[tuple[int, int, str]] = []
    for marker in _SELF_SUBJECT_MARKERS:
        start = 0
        while (position := prefix.find(marker, start)) >= 0:
            markers.append((position, position + len(marker), "self"))
            start = position + 1
    for marker in _NON_SELF_SUBJECT_MARKERS:
        start = 0
        while (position := prefix.find(marker, start)) >= 0:
            markers.append((position, position + len(marker), "other"))
            start = position + 1
    if not markers:
        return None
    markers.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    return markers[-1][2]


def _has_question_cue(clause: str) -> bool:
    for cue in _QUESTION_PREFERENCE_CUES:
        start = 0
        while (position := clause.find(cue, start)) >= 0:
            # “不怎么喜欢”里的“怎么”是否定的一部分，不是疑问。
            if cue == "怎么" and position > 0 and clause[position - 1] in "不没别勿未":
                start = position + 1
                continue
            return True
    return False


def _blocks_self_preference(clause: str) -> bool:
    if any(marker in clause for marker in _HYPOTHETICAL_MARKERS):
        return True
    if clause.startswith("若"):
        return True
    if _has_question_cue(clause):
        return True
    if any(cue in clause for cue in _REPORTED_CUES):
        return True
    return _THIRD_PARTY_REPORT.search(clause) is not None


def _explicit_attraction_interests(text: str) -> list[str]:
    found: list[str] = []
    previous_subject: str | None = None
    previous_self_positive = False
    pending_hypothetical = False
    for clause in _clauses(text):
        if _blocks_self_preference(clause):
            # 假设、疑问、他人转述会切断后文对“我”的继承。
            previous_subject = None
            previous_self_positive = False
            pending_hypothetical = any(marker in clause for marker in _HYPOTHETICAL_MARKERS)
            continue

        cue_info = _first_positive_cue(clause)
        if cue_info is None:
            # “我喜欢大佛、梵宫和九龙灌浴”会被“、”拆开；只有纯名词枚举才
            # 继承上一句的“我”。像“梵宫很壮观”这种带述谓的句子不继承，并
            # 切断后续继承，避免把后面无关的并列项算进来。
            is_bare = _is_bare_enumeration(clause)
            if previous_self_positive and is_bare:
                for attraction in _matched_attractions(clause):
                    if attraction not in found:
                        found.append(attraction)
            elif not is_bare:
                previous_self_positive = False
            continue

        cue_start, cue = cue_info
        if pending_hypothetical:
            # Hypothetical lead-ins are often split away by commas, e.g.
            # “如果要推荐的话，我喜欢梵宫会怎样”. Do not let the next
            # clause turn the quoted scenario into a real preference.
            pending_hypothetical = False
            previous_subject = None
            previous_self_positive = False
            continue
        subject = _subject_before(clause, cue_start)
        if subject is not None:
            previous_subject = subject

        if _has_negative_preference(clause) or any(
            marker in clause for marker in _EXCLUSION_CUES
        ):
            previous_self_positive = False
            continue

        is_self = subject == "self"
        # “我喜欢大佛，也喜欢梵宫”这类后句省略主语，继承上一句的“我”。
        is_self = is_self or (subject is None and previous_subject == "self")
        # “大佛很吸引我”把“我”放在偏好词里，是明确的本人感受。
        is_self = is_self or (cue == "吸引我" and subject is None)
        if not is_self:
            previous_self_positive = False
            continue

        previous_self_positive = True
        for attraction in _preference_attractions(clause, cue_start, cue):
            if attraction not in found:
                found.append(attraction)
    return found


def _is_bare_enumeration(clause: str) -> bool:
    """仅由景点名和并列连接词组成，才允许继承上一句的本人偏好。"""
    if _subject_before(clause, len(clause)) is not None:
        return False
    remaining = clause
    for attraction in _SORTED_ATTRACTIONS:
        remaining = remaining.replace(attraction, "")
    remaining = re.sub(r"\s+", "", remaining)
    remaining = re.sub(r"以及|还有|和|与|及|、", "", remaining)
    return remaining in {"", "等", "等等"}


def _matched_attractions(clause: str) -> list[str]:
    """Match attraction names without emitting overlapping aliases.

    “灵山大佛”同时命中“灵山/大佛/灵山大佛”，只保留最长的完整名称。
    """
    matches: list[tuple[int, int, str]] = []
    for term in _LINGSHAN_ATTRACTIONS:
        start = 0
        while (position := clause.find(term, start)) >= 0:
            matches.append((position, position + len(term), term))
            start = position + 1

    matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    selected: list[str] = []
    occupied: list[tuple[int, int]] = []
    for start, end, term in matches:
        if any(not (end <= used_start or start >= used_end) for used_start, used_end in occupied):
            continue
        selected.append(term)
        occupied.append((start, end))
    return selected


_NAVIGATION_INTENT_CUES = (
    "问路", "导航", "怎么走", "路线", "在哪儿", "在哪里", "怎么去", "到哪里",
)


def _preference_attractions(clause: str, cue_start: int, cue: str) -> list[str]:
    """Extract attraction names from the preference object, not its context."""
    if any(marker in clause[cue_start + len(cue):] for marker in _NAVIGATION_INTENT_CUES):
        return []
    after = clause[cue_start + len(cue):]
    after_matches = _matched_attractions(after)
    if after_matches:
        return after_matches
    # “大佛很吸引我” / “我对梵宫感兴趣” put the object before the cue.
    return _matched_attractions(clause[:cue_start])
