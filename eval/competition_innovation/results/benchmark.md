# 离线代码级小规模合成对照结果

> **数据声明**：所有测试场景均为人工合成；景点名/问题文本仅取自仓库 `data/processed` 贴近真实措辞。
> 非独立标注、非保留集；未调用网络模型或付费服务；不宣称任何真实用户效果。

## 运行环境与来源

- 生成时间（UTC）：`2026-12-21T16:13:49.774192+00:00`
- 代码提交：`c9af839b46fe526a408b8fc6602cc7da6680213e`（工作区存在未提交改动：`True`）
- Runner 文件：`eval/competition_innovation/run_benchmark.py`
- Runner SHA-256：`0b64d2c92740e33c3c8e9048da092bd19c06a9526b4077690125363940ed2321`
- 运行命令：`/Users/yumir/RuanJianBei/backend/.venv/bin/python /Users/yumir/RuanJianBei-experiment/eval/competition_innovation/run_benchmark.py --repo-root /Users/yumir/RuanJianBei-experiment --output-dir eval/competition_innovation/results --strict`
- Python：`3.13.16`（`/Users/yumir/RuanJianBei/backend/.venv/bin/python`）
- 依赖版本：`pydantic=2.11.7, sqlalchemy=2.0.43, aiosqlite=0.22.1, pytest=8.4.1`
- 数据来源 SHA-256：
  - `data/processed/knowledge_entries.json`：`45f0db3bdf1912b8858de3d49d6dcdb2383ecc20d6472758e59e0d57a9913beb`
  - `data/processed/faq_entries.json`：`d13a319994642d96961a4ddecfec13c1b4816e52b41ca8b5585c58a704863f2a`
- 被测源码 SHA-256：
  - `backend/app/services/guide_loop/matching.py`：`a96534b65f57fa45282e8bf5ef0ae059fa3abd59e71277f7409afc33bdccb07a`
  - `backend/app/services/guide_context/policy.py`：`432fab079c831b06a26ad4207e07731285b26652f3e5483143473929f3183f16`
  - `backend/app/services/qa/vision_evidence.py`：`5b77a1242f2d2e779e1b31a04b2de69a466dab3248a319c34923439204c74799`
  - `backend/app/services/knowledge/visibility.py`：`388bf7b0bbc61701a19f93141d2f1572aaa4a12c1a7bf50aa10cc62db8f49357`
  - `backend/app/services/itinerary/catalog.py`：`a256181de8400ff86d551bb4006f9ade9a425f2d6e1531406de49c6b18218dee`
  - `backend/app/schemas/guide_loop.py`：`c67c07e1bceee42205ee35f20e504e922f3448eb3b078e1c640c9c829ad783e6`
  - `backend/app/schemas/chat.py`：`ba304d7895256d5bbba213a20a42f10cb7aa8aa5d377c8d35adc46af14aafde0`
- 仓库状态说明：评测目录为本地未跟踪新增资料，不包含在现有提交 `c9af839` 中；复现命令中的 `/Users/yumir/...` 路径为本机专用。
- 分母规则：各模块分母为运行前由用例定义确定的可评分样本集合；意外异常与评分错误计为失败且不缩小分母；matching 的预期异常用例单列统计。
- 严格门禁结果：通过
- 严格门禁覆盖范围（不等于全字段校验）：严格门禁仅覆盖各模块处理组的预定义已评分项与异常/评分错误：matching 的主判定（决策/预期异常）和 reason_code；policy 的主判定和选定的 evidence_status.weather/alerts 字段；vision 的结构化 scope_entry_id/active_subject/vision_scope_unconfirmed/error_code/confirmed_title 主判定；visibility 的过滤结果主判定；以及意外异常与评分阶段错误。不覆盖输出全部字段（如 policy 的 reasons/suggestions/data_mode/evidence_refs、matching 的 score 回显等），也不覆盖 vision_evidence 的 treatment.logged_exception 与 knowledge_visibility 的 summary.read_epoch 诊断字段。
- 不参与门禁的诊断字段：`vision_evidence.treatment.logged_exception`（生产 logger ERROR 日志捕获）与 `knowledge_visibility.summary.read_epoch`（隔离内存库读取 epoch）；仅作诊断记录，不参与匹配判定或严格门禁。

## 分模块对照汇总（模块间不可比）

> 各模块的任务、预定义预期和判定标准不同，下表仅用于各模块内规则分支回归记录，**禁止跨模块比较或汇总总体正确率**。

| 模块 | 被测入口 | 用例数 | 预定可评分 | 处理组匹配预定义预期 | 基线对照匹配预定义预期 | 处理组意外异常 | 处理组失败用例 | 独立评分失败 ID |
|---|---|---:|---:|---|---|---:|---|---|
| `guide_loop_matching` | `match_pair` | 17 | 15 | 15/15 = 100.00% | 7/15 = 46.67% | 0 | 无 | reason_code: 无 |
| `guide_context_policy` | `make_decision` | 22 | 22 | 22/22 = 100.00% | 15/22 = 68.18% | 0 | 无 | evidence_status: 无 |
| `vision_evidence` | `resolve_vision_evidence` | 12 | 12 | 12/12 = 100.00% | 3/12 = 25.00% | 0 | 无 | 不适用 |
| `knowledge_visibility` | `VisibilityService` | 17 | 17 | 17/17 = 100.00% | 4/17 = 23.53% | 0 | 无 | 不适用 |

## 逐模块指标与观察

### `guide_loop_matching`

- 目标：`backend/app/services/guide_loop/matching.py::match_pair`
- 对照基线（护栏移除/简化对照）：护栏移除/简化对照基线：仅按合成相似度单阈值判定 reuse/distinct，不执行范围/日期/目标/异常输入校验
- 解释边界：基于合成相似度分数的 match_pair 护栏回归（规则分支检查），不是语义模型评测，也不是实际对话分簇实验。
- 用例数：17（全部标记 `synthetic`）；预定可评分分母：15
- 处理组失败用例：无（主判定）
- 基线失败用例（主判定，10 个）：cross_poi_high_similarity_distinct, same_poi_cross_target_distinct, date_conflict_distinct, missing_date_clarify, time_sensitive_both_dates_missing_clarify, unknown_scope_missing_poi_clarify, unknown_scope_both_missing_poi_clarify, missing_target_clarify, invalid_score_nan_raises, invalid_score_above_range_raises
- 处理组评分阶段错误数（scoring_error_count）：0
- 处理组决策匹配：15/15 = 100.00%；原因码匹配：15/15 = 100.00%
- 处理组原因码独立失败用例：无
- 处理组预期异常单列：2/2 = 100.00%；运行异常数（含预期异常）：2；意外异常数：0
- 基线对照决策匹配：7/15 = 46.67%；基线原因码匹配：0/15 = 0.00%；基线意外异常数：0
- 说明：决策与原因码分母为预先定义的全部可评分用例；主判定（决策/预期异常）与原因码分别记录独立失败 ID 并分别受严格门禁检查；意外异常按失败计入同一分母；预期异常用例单列，不计入决策分母；评分阶段异常按逐例 scoring_error 记录并计为失败。

### `guide_context_policy`

- 目标：`backend/app/services/guide_context/policy.py::make_decision`
- 对照基线（护栏移除/简化对照）：规则移除/简化对照基线：固定常规讲解，始终返回 full_narration/standard_context，不读取剩余时间、播放占用、主动开关或选定天气状态
- 解释边界：仅在选定的合成天气状态下检查 make_decision 的规则分支与部分 evidence_status 字段；不是完整证据新鲜度评测，也不代表真实天气服务效果。
- 用例数：22（全部标记 `synthetic`）；预定可评分分母：22
- 处理组失败用例：无（主判定）
- 基线失败用例（主判定，7 个）：remaining_exactly_30_short, remaining_15_short, playback_busy_defer, proactive_disabled_with_busy, proactive_disabled_default, valid_severe_alert_safety_priority, valid_precipitation_adaptation
- 处理组评分阶段错误数（scoring_error_count）：0
- 处理组主判定匹配：22/22 = 100.00%
- 处理组选定天气状态 evidence_status 字段检查：18/18 = 100.00%（分母为预先定义的 18 个含这些字段期望的合成用例；仅覆盖选定天气状态，不能称为完整证据新鲜度正确率）
- 处理组选定 evidence_status 字段独立失败用例：无
- 处理组意外异常数：0
- 基线对照主判定匹配：15/22 = 68.18%；基线意外异常数：0
- 说明：主判定覆盖 action、原因码、安全事件数、天气适配与规则编号，分母为全部预先定义可评分用例；已评分输出先做明确类型校验（decision/action/reason_codes/rule_ids/safety_events/weather_adaptation/evidence_status，其中 safety_events 必须为 list 且元素为 dict），类型不符记为逐例 scoring_error 并计为失败而不按 0 事件通过；selected_evidence_field_accuracy 仅检查预先选定的 18 个合成用例中的 evidence_status.weather/alerts 字段，这些样本未覆盖全部天气/证据状态，不能称为完整证据新鲜度正确率；主判定与选定 evidence_status 字段分别记录独立失败 ID 并分别受严格门禁检查；意外异常或评分错误按失败计入原分母；严格门禁不覆盖未评分输出字段（如 reasons、suggestions、data_mode、evidence_refs 等）与诊断字段。

### `vision_evidence`

- 目标：`backend/app/services/qa/vision_evidence.py::resolve_vision_evidence`
- 对照基线（护栏移除/简化对照）：约束移除/简化对照基线：盲信图像候选/按 spot_code 忽略景区与版本绑定，不检查发布状态、编号合法性或目录异常
- 解释边界：仅验证结构化 scope/active_subject 绑定与确认约束分支；不验证视觉识别精度，也不验证视觉证据对后续检索结果的实际影响。
- 用例数：12（全部标记 `synthetic`）；预定可评分分母：12
- 处理组失败用例：无（主判定）
- 基线失败用例（主判定，9 个）：unconfirmed_image_candidate_rejected, wrong_site_confirmation_stale, stale_revision_confirmation_stale, unknown_spot_confirmation_stale, absent_spot_confirmation_stale, non_numeric_entry_id_confirmation_stale, zero_entry_id_confirmation_stale, catalog_exception_confirmation_stale, site_id_none_confirmation_stale
- 处理组评分阶段错误数（scoring_error_count）：0
- 处理组结构化 scope 解析匹配：12/12 = 100.00%
- 基线对照组结构化 scope 解析匹配：3/12 = 25.00%
- 处理组意外异常数：0
- 诊断记录（不参与严格门禁）：treatment.logged_exception 为 True 的用例：catalog_exception_confirmation_stale
- 目录与确认信息：人工合成 fixture；仅验证结构化 scope 解析，非视觉识别或检索影响评测
- 说明：视觉目录与确认信息全部为人工合成 fixture；仅验证确认/版本约束后的结构化 scope、active_subject 与错误分支，不验证视觉识别精度、检索召回或对后续检索结果的实际影响；目录中不存在的条目仅模拟合成目录缺席，未单独构造可区分真实下架状态的记录；treatment.logged_exception 仅为捕获生产 logger 输出的诊断记录，不参与匹配判定或严格门禁；意外异常或评分错误按失败计入预先定义分母。

### `knowledge_visibility`

- 目标：`backend/app/services/knowledge/visibility.py::VisibilityService`
- 对照基线（护栏移除/简化对照）：过滤移除对照基线：直接接受全部静态缓存引用，不检查发布状态、撤回状态或修订版本
- 解释边界：静态快照过滤规则检查（把缓存引用对照持久化发布状态过滤），不是缓存失效实验，也不验证缓存命中、过期驱逐或线上数据库。
- 用例数：17（全部标记 `synthetic`）；预定可评分分母：17
- 处理组失败用例：无（主判定）
- 基线失败用例（主判定，13 个）：chunk_old_revision_reject, chunk_null_revision_reject, chunk_withdrawn_entry_reject, chunk_unpublished_entry_reject, chunk_stale_published_revision_reject, chunk_mixed_current_and_stale, chunk_nonexistent_reject, chunk_wrong_entry_reference_reject, pair_old_revision_reject, pair_withdrawn_reject, pair_unpublished_reject, pair_stale_revision_reject, pair_nonexistent_reject
- 处理组评分阶段错误数（scoring_error_count）：0
- 处理组静态快照过滤匹配：17/17 = 100.00%
- 基线对照静态快照过滤匹配：4/17 = 23.53%
- 处理组意外异常数：0
- 诊断记录（不参与严格门禁）：隔离内存数据库读取 epoch：`7`
- 说明：使用独立内存 SQLite 数据库与人工合成的旧版/新版/撤回/未发布记录；验证静态发布快照下的引用过滤规则，不验证缓存失效机制或端到端检索时效；summary.read_epoch 仅作为诊断记录，不参与严格门禁；意外异常或评分错误按失败计入预先定义分母。

## 失败案例记录

### `guide_loop_matching`
- 处理组未匹配期望/意外异常（主判定）：无
- 对照组未匹配期望/意外异常（主判定）：cross_poi_high_similarity_distinct, same_poi_cross_target_distinct, date_conflict_distinct, missing_date_clarify, time_sensitive_both_dates_missing_clarify, unknown_scope_missing_poi_clarify, unknown_scope_both_missing_poi_clarify, missing_target_clarify, invalid_score_nan_raises, invalid_score_above_range_raises
- 处理组原因码独立失败用例：无
- 对照组原因码独立失败用例：same_spot_same_question_reuse, same_spot_open_same_date_reuse, cross_poi_high_similarity_distinct, same_poi_cross_target_distinct, date_conflict_distinct, missing_date_clarify, time_sensitive_both_dates_missing_clarify, non_time_sensitive_missing_date_reuse, low_similarity_same_scope_distinct, low_similarity_cross_poi_guard_first, unknown_scope_missing_poi_clarify, unknown_scope_both_missing_poi_clarify, missing_target_clarify, threshold_equal_reuse, threshold_just_below_distinct
- 评分阶段错误：无
- 执行异常（标注是否预期异常）：
  - `invalid_score_nan_raises` / `treatment`（预期异常）：ValueError: score must be a finite value between 0 and 1
  - `invalid_score_above_range_raises` / `treatment`（预期异常）：ValueError: score must be a finite value between 0 and 1
- 其中意外异常：无

### `guide_context_policy`
- 处理组未匹配期望/意外异常（主判定）：无
- 对照组未匹配期望/意外异常（主判定）：remaining_exactly_30_short, remaining_15_short, playback_busy_defer, proactive_disabled_with_busy, proactive_disabled_default, valid_severe_alert_safety_priority, valid_precipitation_adaptation
- 处理组选定 evidence_status 字段独立失败用例：无
- 评分阶段错误：无
- 执行异常：无
- 其中意外异常：无

### `vision_evidence`
- 处理组未匹配期望/意外异常（主判定）：无
- 对照组未匹配期望/意外异常（主判定）：unconfirmed_image_candidate_rejected, wrong_site_confirmation_stale, stale_revision_confirmation_stale, unknown_spot_confirmation_stale, absent_spot_confirmation_stale, non_numeric_entry_id_confirmation_stale, zero_entry_id_confirmation_stale, catalog_exception_confirmation_stale, site_id_none_confirmation_stale
- 评分阶段错误：无
- 执行异常：无
- 其中意外异常：无

### `knowledge_visibility`
- 处理组未匹配期望/意外异常（主判定）：无
- 对照组未匹配期望/意外异常（主判定）：chunk_old_revision_reject, chunk_null_revision_reject, chunk_withdrawn_entry_reject, chunk_unpublished_entry_reject, chunk_stale_published_revision_reject, chunk_mixed_current_and_stale, chunk_nonexistent_reject, chunk_wrong_entry_reference_reject, pair_old_revision_reject, pair_withdrawn_reject, pair_unpublished_reject, pair_stale_revision_reject, pair_nonexistent_reject
- 评分阶段错误：无
- 执行异常：无
- 其中意外异常：无

## 限制与诚实声明

- 所有场景均为人工合成、非独立标注、非保留集，不能代表真实游客分布或线上效果。
- matching 是基于合成相似度分数的 match_pair 护栏回归，不是语义模型评测，也不是实际对话分簇实验。
- 各基线为护栏移除/刻意简化对照，仅用于检查规则分支，不代表任何现有产品基线；不同模块的比率不可横向比较。
- policy 仅检查选定的合成天气状态与部分 evidence_status.weather/alerts 字段，样本未覆盖全部天气/证据状态，不能称为完整证据新鲜度正确率；policy 已评分输出做明确类型校验（含 safety_events 必须为 list），类型不符按逐例 scoring_error 失败，但未对未评分输出字段做完整 schema 校验。
- vision 仅验证确认/版本约束后的结构化 scope/active_subject 解析，不验证视觉识别精度、检索召回或对后续检索结果的实际影响；目录缺席用例只模拟合成目录中无该条目，未单独构造可区分真实下架状态的记录。
- visibility 是隔离内存库上的静态发布快照过滤检查，不是缓存失效、缓存命中或端到端检索时效实验。
- 计时为单次本机 CPython 调用耗时，未做重复统计或显著性检验，不用于性能结论。
- 天气、预警、视觉目录、知识库记录均为合成 fixture；未验证真实外部服务、数据库迁移或视觉模型精度。
- 异常按预先定义规则处理：意外异常与评分错误计为失败并保留在预定分母中；matching 预期异常单列；无有效样本时比率输出 null 而非 0。
- 严格门禁不代表全字段校验：仅覆盖已评分项与异常/评分错误，不覆盖输出全部字段；vision 的 treatment.logged_exception 与 visibility 的 summary.read_epoch 仅为诊断记录，不参与门禁。
- 处理组来源检查仅核对关键模块已加载 __file__ 位于 --repo-root/backend 下；runner 与源码文件 SHA-256 仅记录供审计，不校验已加载代码/字节码与磁盘文件或预期提交哈希一致，也不覆盖全部依赖文件。
- input_sha256 仅哈希报告中记录的用例 input JSON，未独立抓取或比对处理组与基线运行时实际参数/对象；基线按设计可能忽略部分输入字段。
- 畸形输出在评分阶段尽量按逐例 scoring_error 记录并继续；若输出在调用/归一化阶段抛错或无法 JSON 序列化，则按逐例执行 error 记录，仍不保证覆盖所有任意 Python 对象类型。
- 评测文件当前为未跟踪本地新增文件，不包含在现有提交 c9af839 中；复现命令中的 /Users/yumir/... 路径为本机专用。
- 逐例输入、输出、异常、评分错误、计时详见同目录 `benchmark.json` 与 `cases.csv`；耗时仅记录单次调用，不用于性能比较。
- 真实调用与输入边界：处理组直接导入并调用当前 worktree 的生产函数；基线为独立实现的简化对照，按同一用例记录构造调用参数，但基线按设计可能忽略部分输入字段；`input_sha256` 仅对报告中用例的 `input` 记录计算哈希，未独立抓取或比对两组运行时实际参数/对象。
- 来源与哈希边界：运行前检查 4 个关键模块已加载 `__file__` 位于指定 `--repo-root/backend` 下；runner 与源码文件 SHA-256 仅记录供审计，不校验已加载代码/字节码与磁盘文件或预期提交哈希一致。
- 严格模式：使用 `--strict` 时，所有结果文件写出后，若处理组存在主判定失败、matching 原因码独立失败、policy 选定 evidence_status 字段独立失败、意外异常或评分阶段错误，CLI 返回非零退出码（2）；结果文件仍保留。该门禁不覆盖输出全部字段，也不覆盖 vision 的 logged_exception 与 visibility 的 read_epoch 诊断字段。
