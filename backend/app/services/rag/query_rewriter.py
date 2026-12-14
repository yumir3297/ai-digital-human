from __future__ import annotations

import re

from app.schemas.chat import ConversationContext


class QueryRewriter:
    """清理口语并补齐上下文，不擅自把通用指代解析成某个具体景点。"""

    # 只有缺少主语的追问才补 last_subject，避免把“大佛”“那座塔”等
    # 通用指代强行绑定到对话里恰好选中的景点。
    # Do not treat every string beginning with “时间” as a follow-up: names
    # such as “时间博物馆” are explicit subjects, not subjectless questions.
    _FOLLOW_UP_PREFIXES = (
        "多高", "多长", "什么时候", "开放时间", "营业时间", "演出时间",
        "时间是多少", "时间安排", "时间怎么安排",
    )
    # “它”后确实接谓语时才补主题（如“它建于什么时候”“它位于哪里”“它采用什么结构”）。
    # 白名单逐字列出，未收录的写法（“它们”“它山堰”“它说的对吗”）一律保持原样：
    # 宁可少补，也不把“它字开头”的实体或复数指代误绑到上一轮主题。
    _IT_PREDICATE_OPENERS = (
        # 判断、存在、情态
        "有", "是", "在", "能", "可", "会", "要", "该", "让", "被",
        # 疑问与语气
        "怎", "为", "什", "啥", "多", "几", "呢", "吧", "的",
        # 常见追问谓语
        "建", "位", "采", "属", "开", "始", "叫", "占", "包", "代",
        "由", "用", "需", "得", "到", "来", "去", "做", "算", "值",
        "像", "又", "还", "也",
        # 属性、方位
        "长", "宽", "高", "深", "重", "名", "称",
        "距", "离", "面", "里", "内", "外", "上", "下", "周", "旁", "附",
        # 代词后常见的连接词（“它和/它比……”）
        "和", "跟", "与", "比",
    )
    _LEADING_IT = re.compile(
        rf"^它(?=\s*(?:{'|'.join(re.escape(op) for op in _IT_PREDICATE_OPENERS)}|$))"
    )
    # 指示代词仍用保守谓语集：“那个高塔”这类“代词+形容词+名词”不能被拆开补主题。
    _LEADING_DEMONSTRATIVE = re.compile(
        r"^(这个|那个)(?=\s*(?:有|是|在|能|可以|会|怎么|为什么|多|几|多少|啥|什么|呢|吧|的|$))"
    )

    def __init__(self) -> None:
        # 复合口语必须先于其组成部分替换，否则“多少来着”会被“来着”提前吃空。
        self.replacements = {
            "多少来着": "多少",
            "啥时候": "时间",
            "那个": "",
            "请问": "",
            "来着": "",
        }

    def rewrite(self, raw_query: str, context: ConversationContext | None = None) -> str:
        normalized = raw_query.strip()
        subject = (context.last_subject or "").strip() if context else ""
        if subject:
            normalized = self._resolve_reference(normalized, subject)

        for src, target in self.replacements.items():
            normalized = normalized.replace(src, target)

        normalized = re.sub(r"[？?！!，,。]+", " ", normalized)
        normalized = re.sub(r"\s+", " ", normalized).strip()

        is_bare_time_question = normalized == "时间"
        is_known_follow_up = normalized.startswith(self._FOLLOW_UP_PREFIXES)
        if subject and subject not in normalized and (is_bare_time_question or is_known_follow_up):
            normalized = f"{subject} {normalized}"

        return normalized or raw_query.strip()

    def _resolve_reference(self, text: str, subject: str) -> str:
        """仅当句首是无明确宾语的代词时，用上一轮主题替换。"""
        # 句子里已经点出上一轮主题（含“它和灵山大佛比……”）时不再拼接，避免重复。
        if subject in text:
            return text
        match = self._LEADING_IT.match(text) or self._LEADING_DEMONSTRATIVE.match(text)
        if match is None:
            return text
        return f"{subject}{text[match.end():]}"
