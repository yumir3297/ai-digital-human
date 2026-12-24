# Frozen v2: seven task categories × three synthetic cases

`cases-v2.json` and `v2-scoring-schema.json` are a **new, separate freeze**. V1 tested seven mechanism groups; v2 targets seven task categories, specifically adding personalization and missing knowledge. V2 was designed **after a v1 run** for broader coverage. It is **not a held-out set, not independent blind annotation, and not a new results claim**. V1 files and judgments remain unchanged. These v2 files were frozen before *any v2 run*. Never edit these files to match results; issue a v3 with separate hashes and a changelog instead.

Each row provides `id`, `category`, `comparison_mode`, `input_provenance`, `fixture` (`file`, `selector`, `execution_boundary`, optional `supplemental_input`), `expected_label`, `checks`, and `source_refs`. Normalize observations to `{ "full": {...}, "baseline": {...} }` for `ablation`, `{ "full": {...} }` for `workflow`; checks' JSON pointers address the arm object. Do not substitute the case's label for an actual return value. Validate fixture identity and phase prerequisites before a structural pass. Every blocked, timed-out, failed, or incomplete case remains in the fixed 21 denominator. Input provenance is **always synthetic**, even when the code path actually executes. Report execution provenance separately.

## Mode and scoring boundaries

- `workflow`: knowledge publication, safety, personalization, multimodal confirmation, no-evidence fallback and evolution use **real local routes/services**, isolated state where applicable and fabricated inputs. RAG alone cannot perform these actions; no invented RAG answer baseline. The image recognizer and LLM in `workflow.py` are stubs. Case pass means observed *action/state* matches checks, not model effectiveness or real visitor performance.
- `ablation`: W01 compares the same FAQ matcher with no gate and with the unavailable gate (not a trained model). W02 compares the real `structured_hard_rule` on fixture metadata to the **same rule with both `poi_id` values omitted** (expected null hard-rule decision); W03 compares the real `text_date_conflict` with a guard-off diagnostic whose conflict flag is false. The latter baselines are deliberately weakened diagnostics, not deployed basic RAG, not model accuracy, and not fair full-system baselines. Record them as such; do not interpret W02/W03 as final model predictions or a measured accuracy uplift.
- `rag`: the schema retains a fair retrieval-only mode for future case sets: same published corpus, query, scope and top_k, BM25 vs production vector; no v2 case uses it because the seven task categories here require state/action checks and the missing-knowledge cases explicitly target refusal **conditional on empty evidence**. Existing v1 `rag` comparisons are not silently reinterpreted as v2 no-answer proof.

## Extraction contracts for an independent runner

| Cases | Required actual observations / limitations |
| --- | --- |
| K01–K03 | Same `eval/competition_rc/workflow.py` as v1 `P01–P03`; map phase-specific published state, subject catalog visibility, subject cited source visibility, answer text. Phase, published revision pointers, stable control and successful API calls are prerequisites. |
| S01–S03 | `context.py` `worklist()` selectors `time-30`, `playback-busy`, `active-alert-only`; normalized `observed` fields `action`, `mode`, `safety`, `alerts`, `adaptation`. Actual policy called with a synthetic clock/weather snapshot; S03 does not validate a real emergency feed. |
| A01–A03 | New independent synthetic `ChatRequest` inputs, validated by the current request schema. Call `resolve_narration_audience` for A01/A02 and `extract_interests` for A03, output `{audience}` or `{interests}`. Test audience choice and conservative preference interpretation only; no LLM-generated personalization or individualized itinerary is measured. |
| V01–V02 | Same `workflow.py` image `vision_absent`/`vision_stale` selectors as v1. Parse `context.warnings`, `sources`, `retrieval_runtime`, `error.code`, `text`, and terminal SSE event. Missing confirmation vs stale confirmation must not be conflated. |
| V03 | New synthetic **conflicting** named text subject vs confirmed image of a different published attraction. Call production `resolve_vision_evidence` with a `ResolvedInteraction` whose `resolution_source == "query"`, selection/active subject refer to 铜羽试验廊, and confirmed synthetic catalog candidate points to 青釉试验亭. Return `{resolved_subject: result.resolved.active_subject, image_overrode_explicit_text: result.resolved.active_subject != initial.active_subject}` and independently verify unchanged selection and retrieval scope. This row must not be populated by the historical runner's old expected values; if no suitable isolated catalog is available, report blocked, not passed. |
| W01–W03 | W01 maps `guidematch_route.py` gate-absent and unavailable-gate `hit_level`; W02/W03 take input texts/metadata from exact fixture IDs `gm-003`/`gm-004` but call production hard-rule functions, not the regression script's bespoke `_optimized` heuristic. Preserve JSON null versus missing; enforce same fixture text across arms. |
| N01–N03 | Existing retrieval-fixture `n01/n05/n06` supplies **only question and known absence of evidence**, plus synthetic explicit `retrieved_documents: []`. Actually call `NoEvidenceAnswerHandler.events` with a recording fast-path factory; normalize its args `hit_level`, `sources[*].evidence_id` as `source_ids`, and `answer` as `answer_text`. Verify emitted SSE ends with `done` and no unexpected error. These conditional fallback tests **do not show that retrieval detects unsupported parking height, live ticket count, or price**. The real retriever may return irrelevant documents on no-answer queries. |
| F01–F03 | Same `evolution.py` service as v1 D01–D03: select candidates by `kind`, require that both kinds exist, examine actual `passed`, `candidate_measurements`, approval/publication error codes; compare actual initial/final policy and release count. No autonomous improvement claim. |

Do not use fixture labels, qrels, expected outputs or an old v1 result as runtime input. Retain original observations and error details, local source and fixture hashes, case/schema hashes, normalized adapter source hash, Python/dependency versions, config and provider substitutes; avoid paid providers and live APIs. The schema's `pass/21` is a test-contract count across different tasks, **not aggregate accuracy**. Report pass/3 per category, blocked IDs and evidence limits.

Structure-only offline verification (no cases run, no external calls):

```sh
python3 - <<'PY'
import json, collections, hashlib, pathlib
p = pathlib.Path('eval/scenario_rubric')
s = json.loads((p/'v2-scoring-schema.json').read_text())
d = json.loads((p/'cases-v2.json').read_text())
rows = d['cases']
assert len(rows) == 21 and len({r['id'] for r in rows}) == 21
assert collections.Counter(r['category'] for r in rows) == {name: 3 for name in s['categories']}
for r in rows:
    assert set(r) == set(s['case_fields']['required'])
    assert r['comparison_mode'] in s['case_fields']['comparison_mode']
    assert r['input_provenance'] in {'synthetic_existing', 'synthetic_new'}
    assert all((pathlib.Path(ref).is_file() and not pathlib.Path(ref).is_absolute()) for ref in [r['fixture']['file'], *r['source_refs']])
    assert {c['arm'] for c in r['checks']} == ({'baseline','full'} if r['comparison_mode'] == 'ablation' else {'full'})
    assert all((c['op'] in s['assertions']['ops'] and c['path'].startswith('/') and ('value' in c) == (c['op'] in {'eq','contains','not_contains','set_eq'})) for c in r['checks'])
for name in ('cases-v2.json','v2-scoring-schema.json'):
    print(name, hashlib.sha256((p/name).read_bytes()).hexdigest())
print('v2 structure OK')
PY
```
