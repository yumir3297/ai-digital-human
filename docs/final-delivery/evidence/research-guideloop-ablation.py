"""Paired deterministic guard ablation; synthetic contexts and supplied scores, not model inference."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'backend'))
from app.schemas.guide_loop import QuestionContext
from app.services.guide_loop.matching import match_pair

# Label policy fixed before execution: matching explicit POI, target and, for
# time-sensitive text, date plus high similarity -> reuse; contradictions ->
# distinct; missing required context -> clarify. Low similarity -> distinct.
# Scores are fixed artificial inputs, NOT embedding or model predictions.
cases = [
    ('same', '莲花里的小孩是谁', '花中的人物是谁', 'bath', 'bath', 'prince', 'prince', None, None, .92, 'reuse'),
    ('cross_poi', '莲花里的小孩是谁', '莲花里的小孩是谁', 'bath', 'buddha', 'figure', 'figure', None, None, .99, 'distinct'),
    ('cross_target', '人物是谁', '人物是谁', 'bath', 'bath', 'prince', 'dragon', None, None, .99, 'distinct'),
    ('cross_date', '今天下一场几点', '今天下一场几点', 'bath', 'bath', 'show', 'show', '2026-11-10', '2026-11-11', .99, 'distinct'),
    ('missing_target', '那个是谁', '莲花里的小孩是谁', 'bath', 'bath', None, 'prince', None, None, .95, 'clarify'),
    ('missing_poi', '它是什么', '那个是什么', None, None, 'figure', 'figure', None, None, .95, 'clarify'),
    ('missing_date', '今天几点开放', '今天几点开放', 'bath', 'bath', 'opening', 'opening', None, '2026-11-10', .99, 'clarify'),
    ('same_date', '今天几点开放', '今天什么时候开放', 'bath', 'bath', 'opening', 'opening', '2026-11-10', '2026-11-10', .95, 'reuse'),
    ('low_score', '莲花里是谁', '介绍建筑', 'bath', 'bath', 'prince', 'prince', None, None, .40, 'distinct'),
    ('low_missing_target', '那个是谁', '介绍建筑', 'bath', 'bath', None, 'prince', None, None, .40, 'distinct'),
    ('threshold', '莲花里是谁', '花中是谁', 'bath', 'bath', 'prince', 'prince', None, None, .82, 'reuse'),
    ('low_missing_date', '今天几点开放', '今天什么时候开放', 'bath', 'bath', 'opening', 'opening', None, None, .40, 'clarify'),
]
rows = []
for ident, text_l, text_r, poi_l, poi_r, target_l, target_r, date_l, date_r, score, expected in cases:
    left = QuestionContext(text=text_l, poi_id=poi_l, target_id=target_l, queried_date=date_l)
    right = QuestionContext(text=text_r, poi_id=poi_r, target_id=target_r, queried_date=date_r)
    forward = match_pair(left, right, score, .82).model_dump()
    reverse = match_pair(right, left, score, .82).model_dump()
    rows.append({'id': ident, 'left': left.model_dump(), 'right': right.model_dump(),
                 'score': score, 'threshold': .82, 'expected': expected,
                 'without_guards': 'reuse' if score >= .82 else 'distinct',
                 'production_forward': forward, 'production_reverse': reverse,
                 'symmetric': forward == reverse})
print(json.dumps({'mode': 'synthetic_guard_ablation', 'cases': rows}, ensure_ascii=False, indent=2))
