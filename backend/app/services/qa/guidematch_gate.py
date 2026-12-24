"""Optional local GuideMatch inference for FAQ candidates."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import logging
import threading
import re
from datetime import date

logger = logging.getLogger(__name__)


def structured_hard_rule(left_meta, right_meta):
    for key in ("poi_id", "target_id", "queried_date"):
        left = str((left_meta or {}).get(key) or "").strip()
        right = str((right_meta or {}).get(key) or "").strip()
        if left and right and left != right:
            return "distinct"
        if bool(left) != bool(right):
            return "clarify"
    return None


def text_date_conflict(query, candidate):
    # Normalize explicit dates before comparing: different spellings of the
    # same day must not suppress a valid reuse decision.
    pattern = r"(?<!\d)(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?!\d)"
    relative = r"前天|昨天|今天|明天|后天|前(?:早|晚|夜)|昨(?:早|午|晚|夜)|今(?:早|晨|午|晚|夜)|明(?:早|晨|午|晚|夜)|后(?:早|晚|夜)"

    def dates(text):
        text = re.sub(r"(前天|昨天|今天|明天|后天)(早上|上午|中午|下午|晚上|夜里)",
                      lambda match: match[1][0] + {"早上": "早", "上午": "早", "中午": "午", "下午": "午", "晚上": "晚", "夜里": "夜"}[match[2]], text)
        absolute = set()
        for year, month, day in re.findall(pattern, text):
            try:
                absolute.add(date(int(year), int(month), int(day)).isoformat())
            except ValueError:
                # Invalid dates should never be equated with a valid day.
                absolute.add((year, month, day))
        return absolute | set(re.findall(relative, text))

    left, right = dates(query), dates(candidate)
    return bool((left or right) and left != right)


def answer_scope_conflict(query: str, candidate: str) -> bool:
    """Reject explicit, mutually exclusive answer qualifiers before inference.

    These are answer-defining slots, not similarity scores. Do not infer a slot
    from an absent word: paraphrases without an explicit conflict still reach
    the model (or the normal FAQ evidence path).
    """
    left, right = query.lower(), candidate.lower()
    for values in (("寄存", "租借"), ("当天", "提前一天")):
        left_values = {value for value in values if value in left}
        right_values = {value for value in values if value in right}
        if left_values and right_values and left_values.isdisjoint(right_values):
            return True
    ticket = re.compile(r"(?:能否|可以|能|可)(退|改)(?:票|吗|呢|？|\?)")
    if "票" in left and "票" in right:
        left_ticket, right_ticket = set(ticket.findall(left)), set(ticket.findall(right))
        if left_ticket and right_ticket and left_ticket.isdisjoint(right_ticket):
            return True
    floors = re.compile(r"(地下|地上)?([一二三四五六七八九\d]+)层")
    numerals = {char: str(number) for number, char in enumerate("一二三四五六七八九", 1)}

    def floor_slots(text):
        return {(direction or "地上", "".join(numerals.get(char, char) for char in number))
                for direction, number in floors.findall(text)}

    left_floors, right_floors = floor_slots(left), floor_slots(right)
    return bool(left_floors and right_floors and left_floors.isdisjoint(right_floors))


class GuideMatchGate:
    def __init__(self, model_dir: str, device: str = "cuda", reuse_threshold: float = 0.70, min_confidence: float = 0.40):
        import torch
        from torch import nn
        from transformers import AutoConfig, AutoModel, AutoTokenizer

        if device not in {"cpu", "cuda"}:
            raise ValueError("GuideMatch device must be cpu or cuda")
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("GuideMatch CUDA unavailable; choose CPU explicitly for local testing")
        self.device = device
        self.reuse_threshold = reuse_threshold
        self.min_confidence = min_confidence

        root = Path(model_dir)
        config = AutoConfig.from_pretrained(str(root / "encoder_config"), local_files_only=True)

        class Model(nn.Module):
            def __init__(self):
                super().__init__()
                self.encoder = AutoModel.from_config(config)
                n = int(config.hidden_size)
                self.label_head = nn.Sequential(nn.Linear(n, n), nn.GELU(), nn.Dropout(0.15), nn.Linear(n, 3))
                self.reason_head = nn.Sequential(nn.Linear(n, n // 2), nn.GELU(), nn.Dropout(0.15), nn.Linear(n // 2, 6))

            def forward(self, **tokens):
                pooled = self.encoder(**tokens).last_hidden_state[:, 0]
                return self.label_head(pooled)

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(str(root / "tokenizer"), local_files_only=True)
        self.model = Model()
        checkpoint = torch.load(root / "model.pt", map_location="cpu", weights_only=True)
        self.model.load_state_dict(checkpoint["state_dict"], strict=True)
        self.model.to(device)
        self.model.eval()
        self.lock = threading.Lock()

    def decide(self, query: str, candidate: str, left_meta=None, right_meta=None) -> str:
        hard = structured_hard_rule(left_meta, right_meta)
        if hard:
            return hard
        if text_date_conflict(query, candidate):
            return "clarify"
        if answer_scope_conflict(query, candidate):
            return "distinct"
        tokens = self.tokenizer([query], [candidate], padding=True, truncation=True, max_length=128, return_tensors="pt")
        tokens = {key: value.to(self.device) for key, value in tokens.items()}
        with self.lock, self.torch.inference_mode():
            probabilities = self.model(**tokens).softmax(dim=-1)[0].tolist()
        winner = max(range(3), key=probabilities.__getitem__)
        if winner == 0:
            if probabilities[0] >= self.reuse_threshold:
                return "reuse"
            alternative = max((1, 2), key=probabilities.__getitem__)
            return ("reuse", "distinct", "clarify")[alternative] if probabilities[alternative] >= self.min_confidence else "clarify"
        return ("reuse", "distinct", "clarify")[winner] if probabilities[winner] >= self.min_confidence else "clarify"


@lru_cache(maxsize=1)
def load_gate(model_dir: str, device: str = "cuda", reuse_threshold: float = 0.70, min_confidence: float = 0.40):
    try:
        return GuideMatchGate(model_dir, device, reuse_threshold, min_confidence)
    except Exception:
        logger.exception("GuideMatch unavailable; non-exact FAQ reuse is disabled")
        return UnavailableGate()


class UnavailableGate:
    def decide(self, query, candidate):
        return "clarify"
