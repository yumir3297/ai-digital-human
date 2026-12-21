"""Run from repository root; deterministic local regression, no provider."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, '.')
sys.path.insert(0, 'backend')
from app.services.qa.guidematch_gate import structured_hard_rule, text_date_conflict
from eval.scripts.guidematch_regression import _baseline, _optimized

path = Path('eval/testset/guide_match_test.json')
cases = json.loads(path.read_text())
rows = []
for case in cases:
    hard = structured_hard_rule({'poi_id': case.get('poi_id')}, {'poi_id': case.get('candidate_poi_id')})
    date = text_date_conflict(case['query'], case['candidate'])
    rows.append({'id': case['id'], 'expected': case['label'], 'baseline': _baseline(case),
                 'regression_heuristic': _optimized(case), 'production_structured_rule': hard,
                 'production_date_conflict': date,
                 'production_gate_date_decision': 'clarify' if not hard and date else None})
print(json.dumps({'dataset': str(path), 'dataset_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                  'note': 'Synthetic fixed cases; regression heuristic is not full production GuideMatch model. Both arms same input. No real providers.',
                  'rows': rows}, ensure_ascii=False, indent=2))
