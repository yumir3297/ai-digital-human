"""Identify requests for instantaneous inventory unavailable in static RAG.

This is an intentionally narrow capability boundary, not a general-purpose
fact-support or entailment classifier. It must never be used to decide whether
other retrieved documents answer a visitor's question.
"""

from __future__ import annotations

import re


_STOCK_NOUN = r"(?:票|座位|车位|停车位|库存|名额|空位|可用车辆)"
_NOW = r"(?:此刻|现在|目前|实时|眼下|当前|刚刚)"
_COUNT = r"(?:\d+|[一二两三四五六七八九十百]+|多少|几)"
_UNIT = r"(?:张|个|辆|位|份)"


def requires_live_inventory(query: str) -> bool:
    """True only for explicit current remaining/unsold resource counts.

    A static timetable may answer when ticket sales close, but not how many
    remain. Avoid conflating an event's remaining sessions with stock.
    """
    text = re.sub(r"\s+", "", query)
    if not re.search(_STOCK_NOUN, text):
        return False
    remaining = re.search(r"(?:还剩|剩余|余量|没卖|未售|可用|空着)", text)
    counting = re.search(rf"(?:{_COUNT}{_UNIT}|{_UNIT}{_COUNT}|多少|几个)", text)
    if not remaining or not counting:
        return False
    # "还剩几场" describes a schedule, not ticket or parking inventory.
    if re.search(r"还剩(?:多少|几)场", text):
        return False
    return bool(re.search(_NOW, text) or re.search(rf"还剩{_COUNT}{_UNIT}", text))
