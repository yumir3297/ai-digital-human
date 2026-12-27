# Frozen seven-scenario protocol (v1)

Frozen cases: `cases-v1.json`; frozen scoring contract: `scoring-schema.json`. Both were committed **before any run using this rubric** in local commit `67ab9eb`, based on `0ad5f67a51426f30a73e8060e757990f10929401`. Public commit `6348d76` contains byte-identical copies. Do not edit either file after viewing run results. A revision must get a new filename/version, rationale and hashes, keeping the original for comparison. Neither file reports observed performance.

## Runner interface

Each case identifies a pre-existing fixture and selector; never feed `expected_label`, `checks` or qrels into the model, retriever, policy or application. Run exactly 21 IDs, preserve every exception, unavailable dependency and mismatched value. Record `case_set_sha256` and `schema_sha256` over the raw file bytes, source commit, fixture hashes, local model weights hash if used, actual imported production modules, runtime versions, fixed clock/seeds, arm order, observed output, pass/fail/blocked reason and individual scoring details. Record whether an execution was **actually performed** and whether its **input was synthetic** independently. Do not copy old reported passes as this experiment's results.

`source_refs` are audit pointers, not necessarily complete transitive dependencies. Cases refer to `eval/competition_rc` runner fixtures but this rubric does not require modifying those runners or production code. An independent adapter may select and normalize their outputs. If their result format is inadequate, add an independent runner in another branch, and retain the untouched rubric. An absent executable path is a blocked case, not a synthetic success.

| Mode | Controls and interpretation |
| --- | --- |
| `rag` | Same published 20-document synthetic corpus, query, context, qrels, and `top_k=5` in both arms. `baseline` is prebuilt full-corpus BM25 over published chunks; `full` uses production-default vector retrieval. Output `evidence_ids` in rank order and compute both arms' P@5, R@5 and MRR@5 from the frozen `relevant_ids`. `R03` has empty qrels: score only whether unrelated evidence was returned; never credit a generated refusal that was not evaluated. A successful structure check is *not* a relevance pass. BM25 does not incur vector-query cost, so latency is descriptive only, not a fair production-cost comparison. |
| `ablation` | FAQ route with the same matcher and request. `baseline` has no GuideMatch gate; `full` has the unavailable gate. This is a fail-closed routing comparison, **not** a measured checkpoint or trained semantic model. Keep cache and candidate inputs aligned; `null` route means leave the FAQ fast path, not necessarily show a clarification to the visitor. |
| `workflow` | Execute local production route/service with synthetic input, isolated state, stubs where fixture says so. No contrived RAG answer baseline: a static retriever cannot publish/revoke knowledge, confirm images, enforce safety or govern review. Score the standalone action/state expectation, and report no improvement percentage. |

All labels are synthetic and authored with fixture awareness, not independently annotated held-out user cases. Production code invocation is actual local execution but upstream weather, image hints, generation, publication records, approvals, and user signals may still be synthetic. Vision stubs do not establish recognition accuracy, and DynEvo preview/gating does not demonstrate an autonomously improved policy. Compare only within a task and arm; do not aggregate an overall system accuracy or infer visitor benefit. Previous historical vision expectations conflict with the current explicit-text priority; these cases deliberately select the current candidate's confirmation/no-confirmation/expired-confirmation contract rather than silently rewriting historical results.

## Normalized results and extraction

Every mode returns `{ "full": {...} }`; `rag` and `ablation` also return `{ "baseline": {...} }`. JSON pointer checks resolve **within an arm**, not at the top level. Missing properties fail except `absent`. JSON `null` is different from missing. Set comparisons reject duplicates. No exception is silently scored as `null`.

- `rag`: `full` and `baseline` each return `{ "evidence_ids": ["fixture-document-id", ...] }` ordered by retrieval rank. Capture *all* returned IDs, including irrelevant ones, and the actual retrieval backend. `R01/R02/R03` map to `s01/o01/n05` in `retrieval-fixture.json` and `retrieval.py` trial `evidence[*].id`. The expected label describes the human qrel judgment, **not** a mandatory hit.
- `ablation`: each arm returns `{ "hit_level": "faq_exact" | "faq_fuzzy" | null }`, taken from `guidematch_route.py` rows `arms.gate_absent.hit_level` and `arms.gate_unavailable.hit_level`; do not relabel the unavailable gate as a working model.
- `cass`: `{ "action", "mode", "weather", "alerts", "adaptation", "safety" }` from the selected `context.py` row `observed`, which is the actual route's projected output. The clock, weather observations and alerts are fixed synthetic inputs.
- `publication`: extract a **phase-specific** `subject_published_revision_id` from `workflow.py` `entry_snapshots[phase]`, `subject_catalog_visible` by presence of `SPOT` in `http[phase + "_catalog"].response.items`, `subject_source_visible` by entry ID in `chat[phase].sources`, and `answer_text` from `chat[phase].text`. Never count the continuously published OTHER_SPOT control as the subject. Reject if a required phase/entry or visitor response is missing.
- `vision`: selected `chat` field is `workflow.py` `chat[selector.chat]`; `warning_codes` comes from `context.warnings`, `source_ids` from `sources[*].entry_id`, `source_snippets` from `sources[*].snippet`, `retrieval_executed` from `retrieval_runtime.retrieval_executed`, `error_code` from `error.code`, `answer_text` from `text`. For `vision_stale` require an actual SSE terminal error, not merely a missing answer. Confirmed revision must be current and the published corpus unchanged.
- `guideloop`: selected `chat` yields `decision` from `context.guide_loop.decision`, `hit_level` from `done.hit_level`, `source_ids` from `sources[*].evidence_id`, `answer_text` from `text`. The selected `guide_visitor_confirmed` state must follow replay and live operator confirmation; selected withdrawn state must follow a tombstone and second operator confirmation. Never expose admin replay as an ordinary visitor result.
- `dynevo`: `D01` and `D02` select `evolution.py` `evaluations[*]` by `kind`, not array position: `passed` -> `evaluation_passed`, `candidate_measurements`, `approve.code` -> `approve_code`, `publish.code` -> `publish_code`. `D03` maps `initial_policy == final_policy` to `policy_unchanged`, plus `release_count`. Preserve candidate failures and an empty candidate list as failed prerequisites; never treat vacuous success as a pass.

The `rag` case checks only require a valid ID array, so return the rank metrics **alongside** the case structural pass. All `workflow` result fields are extracts from real responses or stored state, not freely invented labels. The adapter must reject missing provenance, failed HTTP/runner exit, wrong revision, or any unexpected error even if a partial projection happens to match. Keep normalization code and its hash with the result bundle so an independent reviewer can reconstruct the projection.

## Offline verification of frozen fixtures

From the repository root, no dependencies or external calls required:

```sh
python3 eval/scenario_rubric/verify_frozen.py
shasum -a 256 eval/scenario_rubric/cases-v1.json eval/scenario_rubric/scoring-schema.json
```

In a full Git clone, compare the working files with the public baseline (no output and exit code 0 means both match):

```sh
git diff --exit-code 6348d76 -- eval/scenario_rubric/cases-v1.json eval/scenario_rubric/scoring-schema.json
```

The validator checks structure and fixture pointers only. It deliberately does **not** run cases, score observed responses, invoke models or create result files.
