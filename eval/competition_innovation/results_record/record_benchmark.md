# GuideLoopRepository.record 隔离 SQLite 合成对照结果

> **声明**：全部场景为固定种子合成 fixture，非独立标注、非保留集；本实验真实调用工作区 `GuideLoopRepository.record`，不调用网络/模型，不宣称真实语义聚类或游客收益。

## 环境、脚本与 fixture 哈希

- 生成时间（UTC）：`2026-12-21T18:19:57.856032+00:00`
- 代码提交：`c9af839b46fe526a408b8fc6602cc7da6680213e`（工作区未提交改动：`True`；评测文件为本地未跟踪新增资料，不包含在现有提交中）
- 脚本：`eval/competition_innovation/record_benchmark.py`；SHA-256：`d8748ee37e3ca16bb7616403ed2f6cdb02b46d8367fa94a7e3545a8c01955169`
- Fixture：`seed=20260501`；SHA-256：`243bfbe91b77637982d3208a99e0dc5575a8542104f54ab51891e3dcf0d48142`
- 运行命令：`/Users/yumir/RuanJianBei/backend/.venv/bin/python /Users/yumir/RuanJianBei-experiment/eval/competition_innovation/record_benchmark.py --repo-root /Users/yumir/RuanJianBei-experiment --output-dir eval/competition_innovation/results_record --seed 20260501 --strict`
- Python：`3.13.16`（`/Users/yumir/RuanJianBei/backend/.venv/bin/python`）
- SQLite：`3.53.4`；引擎：`sqlite+aiosqlite:///:memory:`；预检：`True`
- 依赖版本：`pydantic=2.11.7, sqlalchemy=2.0.43, aiosqlite=0.22.1, pytest=8.4.1`
- 隔离方式：每个用例、每个分支各自新建独立的 sqlite+aiosqlite:///:memory: 内存数据库并 Base.metadata.create_all；不落盘、不连接生产库、不执行迁移链也不验证 PostgreSQL 方言。处理组与对照严格串行执行，每请求步骤新建 AsyncSession（参照 backend get_db_session 的每请求新会话边界）。
- 会话边界：参照 backend/app/core/deps.py::get_db_session 的每请求新 AsyncSession 边界；实测若复用同一 AsyncSession 并在 rollback/重新加载后调用 list_cases→purge_expired，SQLite 返回的 naive datetime 与 timezone-aware cutoff 会在 SQLAlchemy ORM 同步评估中触发 TypeError('can\'t compare offset-naive and offset-aware datetimes')，因此本基准不复用该会话；该限制仅记录此 SQLite 内存路径，不代表已验证其它数据库或连接池行为。
- 对照全局替换方式：对照通过进程内对 app.repositories.guide_loop.match_pair 的全局符号替换实现（串行全局替换）：两分支在同一进程同一事件循环中串行运行，处理组完成后再执行对照，不能与并发请求/线程/并发基准同时运行；每个对照分支在 finally 中恢复原函数并由运行器校验符号身份，恢复失败会记入对照设计失败严格门禁。
- 输入边界：处理组与对照按同一用例的同一 steps fixture 字典顺序构造 ObservationCreate；input_sha256 仅对报告内用例 steps 计算哈希，未独立抓取或比对两组运行时实际参数对象，也未覆盖真实语义输入/并发请求/HTTP 层。
- 可复现边界：相同脚本、源码、data/processed 数据、依赖版本与 seed 下 fixture/预期内容确定性生成；整份结果仍包含 generated_at_utc、单次耗时、git dirty 状态与本机绝对路径，跨机器、依赖升级或数据/源码变更时不保证逐字节复现，也未提供容器锁或独立复跑校验。
- 评分范围（仅选定字段）：严格门禁只覆盖上述选定字段、列表结构与异常/阶段错误，不是完整输出 schema 或全字段校验；未评分字段（例如 observation 的 replay_id、session_key、text、unit_id、result_code、created_at，以及 list_cases 的 replay_ids、sample_questions、draft 等）不参与预期匹配或门禁。
- 签名比较范围：有效一致（valid_identical）仅表示上述所比较的 behavior_signature 相同，不代表全部输出字段、完整返回对象、未评分字段或全部持久化状态等价；未评分字段不在签名比较范围内。
- 未评分字段（不参与门禁）：`session_key, text, unit_id, result_code, replay_id, created_at, status field value (only status == 'ok' is required), sample_questions, replay_ids, draft_id, draft, verification, active_revision_id, step.output.event_id (observation event_id is scored in state/final state), observation ordering, elapsed_ms (diagnostic only)`
- 处理组：直接调用工作区 backend 的 GuideLoopRepository.record；API 式成功后 commit、ValueError 后 rollback；每步及 list_cases 前后状态均按预定义预期评分。
- 对照实现：同一 GuideLoopRepository.record 与 SQLite 流程；仅在 baseline 执行期间于进程内临时全局替换 app.repositories.guide_loop.match_pair 为只保留分数阈值、移除 poi/target/日期/缺失范围/缺失目标护栏的版本，finally 中恢复原函数；每个用例预定义了独立的对照预期行为（与处理组预期分开评分），对照异常、意外步骤/阶段错误与对照设计失败不计作预期差异并进入严格门禁；未修改生产文件。
- 数据来源 SHA-256：
  - `data/processed/knowledge_entries.json`：`45f0db3bdf1912b8858de3d49d6dcdb2383ecc20d6472758e59e0d57a9913beb`
  - `data/processed/faq_entries.json`：`d13a319994642d96961a4ddecfec13c1b4816e52b41ca8b5585c58a704863f2a`
- 被测源码 SHA-256：
  - `backend/app/repositories/guide_loop.py`：`82df72e9838947e3eae1dc8715023d4ed61b77c8c6fbb9e115209360af9bf093`
  - `backend/app/services/guide_loop/matching.py`：`a96534b65f57fa45282e8bf5ef0ae059fa3abd59e71277f7409afc33bdccb07a`
  - `backend/app/models/guide_loop.py`：`f277a67f36742b8ccf2cd5efa70316b28948b10bb6d673be5fd4a57eeab1175c`
  - `backend/app/schemas/guide_loop.py`：`c67c07e1bceee42205ee35f20e504e922f3448eb3b078e1c640c9c829ad783e6`
  - `backend/app/db/base.py`：`fe5d958a0879769de57811556a5e355cf31b0ffbf7b11a9aac2c58f7f6c1b009`
- 严格门禁：通过

## 汇总

- 合成用例数：16（处理组与对照使用相同候选/观察输入，输入哈希一致的用例数：16）
- 处理组匹配预定义预期：16/16 = 100.00%；失败用例：无
- 对照（仅移除护栏）匹配其独立预定义对照预期：16/16 = 100.00%；失败用例：无
- 处理组意外异常数：0（步骤异常：0，阶段异常：0）
- 对照意外异常数：0（步骤异常：0，阶段异常：0）；对照设计失败数：0
- 有效差异用例（9 个）：cross_poi_conflict, cross_target_conflict, missing_scope_poi_clarify_sibling, missing_target_clarify_sibling, missing_date_time_sensitive_clarify_sibling, date_conflict_sibling, date_sibling_reuse_same_date, first_observation_missing_date_clarify, poi_conflict_precedes_date_conflict
- 有效一致用例（7 个，仅指所比较签名一致）：single_observation_write, duplicate_delivery_same_payload, duplicate_event_id_different_payload, non_time_sensitive_missing_date_reuse, same_scope_reuse_retains_category, unknown_category_upgraded_on_reuse, purge_expired_then_write
- 不可比较用例（0 个，不计入一致或差异）：无
- 比较分类计数：{"incomparable": 0, "valid_difference": 9, "valid_identical": 7}
- 说明：只有处理组与对照都通过各自预定义预期且无意外步骤/阶段异常、无对照设计失败时才可比较：所比较的 behavior_signature 不同记为有效差异，相同记为有效一致；失败、崩溃、畸形返回或对照设计失败的配对记为不可比较，既不计入有效一致也不计入有效差异，并由严格门禁报告。有效一致只表示所比较签名一致，不代表全部输出字段或未评分字段等价；有效差异仅说明移除护栏后同一输入上的行为变化，不解读为真实语义聚类优劣或游客收益。

## 逐例真实状态与预期

| 用例 | 焦点 | 处理组预期 | 处理组异常/结果 | 对照预定义预期 | 比较分类 | 处理组最终 observations / cases |
|---|---|---|---|---|---|---|
| `single_observation_write` | write | 通过 | ok:dup=False,cluster=syn-cluster-single-17b4,decision=reuse,reason=None | 通过 | 有效一致 | 1 / 1 |
| `duplicate_delivery_same_payload` | duplicate | 通过 | ok:dup=False,cluster=syn-cluster-dup-b0f6,decision=reuse,reason=None; ok:dup=True,cluster=syn-cluster-dup-b0f6,decision=reuse,reason=None | 通过 | 有效一致 | 1 / 1 |
| `duplicate_event_id_different_payload` | duplicate_conflict | 通过 | ok:dup=False,cluster=syn-cluster-dupconf-fd53,decision=reuse,reason=None; error:record:ValueError:event_id was already used for a different observation | 通过 | 有效一致 | 1 / 1 |
| `cross_poi_conflict` | poi_conflict | 通过 | ok:dup=False,cluster=syn-cluster-poi-e3af,decision=reuse,reason=None; error:record:ValueError:observation conflicts with cluster scope: poi_conflict | 通过 | 有效差异 | 1 / 1 |
| `cross_target_conflict` | target_conflict | 通过 | ok:dup=False,cluster=syn-cluster-target-e435,decision=reuse,reason=None; error:record:ValueError:observation conflicts with cluster scope: target_conflict | 通过 | 有效差异 | 1 / 1 |
| `missing_scope_poi_clarify_sibling` | missing_scope | 通过 | ok:dup=False,cluster=syn-cluster-scope-d30d,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-scope-d30d~e72b13d1b65144ba,decision=clarify,reason=unknown_scope | 通过 | 有效差异 | 2 / 2 |
| `missing_target_clarify_sibling` | missing_target | 通过 | ok:dup=False,cluster=syn-cluster-miss-target-156f,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-miss-target-156f~1a834a1e48aaf6e2,decision=clarify,reason=missing_target | 通过 | 有效差异 | 2 / 2 |
| `missing_date_time_sensitive_clarify_sibling` | missing_date | 通过 | ok:dup=False,cluster=syn-cluster-miss-date-0e96,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-miss-date-0e96~42a897d157ba2641,decision=clarify,reason=missing_date | 通过 | 有效差异 | 2 / 2 |
| `date_conflict_sibling` | date_conflict | 通过 | ok:dup=False,cluster=syn-cluster-date-e69d,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-date-e69d~76b6a17fa3faa182,decision=distinct,reason=date_conflict | 通过 | 有效差异 | 2 / 2 |
| `date_sibling_reuse_same_date` | date_conflict_reuse | 通过 | ok:dup=False,cluster=syn-cluster-date-reuse-903f,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-date-reuse-903f~a502fd74643e20ce,decision=distinct,reason=date_conflict; ok:dup=False,cluster=syn-cluster-date-reuse-903f~a502fd74643e20ce,decision=reuse,reason=same_scope_high_similarity | 通过 | 有效差异 | 3 / 2 |
| `non_time_sensitive_missing_date_reuse` | non_time_sensitive_date | 通过 | ok:dup=False,cluster=syn-cluster-nontime-db77,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-nontime-db77,decision=reuse,reason=same_scope_high_similarity | 通过 | 有效一致 | 2 / 1 |
| `same_scope_reuse_retains_category` | reuse | 通过 | ok:dup=False,cluster=syn-cluster-reuse-8188,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-reuse-8188,decision=reuse,reason=same_scope_high_similarity | 通过 | 有效一致 | 2 / 1 |
| `unknown_category_upgraded_on_reuse` | category | 通过 | ok:dup=False,cluster=syn-cluster-category-0837,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-category-0837,decision=reuse,reason=same_scope_high_similarity | 通过 | 有效一致 | 2 / 1 |
| `purge_expired_then_write` | purge | 通过 | ok:dup=False,cluster=syn-cluster-purge-old-8eaa,decision=reuse,reason=None; ok:dup=False,cluster=syn-cluster-purge-new-ef9f,decision=reuse,reason=None | 通过 | 有效一致 | 1 / 1 |
| `first_observation_missing_date_clarify` | missing_date_first | 通过 | ok:dup=False,cluster=syn-cluster-first-date-fe09~43d1dea9ef99c9b2,decision=clarify,reason=missing_date | 通过 | 有效差异 | 1 / 1 |
| `poi_conflict_precedes_date_conflict` | precedence | 通过 | ok:dup=False,cluster=syn-cluster-precedence-9b1f,decision=reuse,reason=None; error:record:ValueError:observation conflicts with cluster scope: poi_conflict | 通过 | 有效差异 | 1 / 1 |

## 失败案例与限制

- 处理组预期失败：无
- 处理组意外异常：无
- 对照预定义预期未通过用例：无
- 对照意外异常：无
- 对照设计失败：无
- 合成测试场景（seed=20260501）：问题文本/景点名仅取自仓库 data/processed 以贴近真实措辞；所有观察事件、会话、聚类编号、日期、冲突与预期均为人工合成。相同脚本、数据与种子下 fixture 内容确定性生成，但整份结果含时间戳、耗时、本机路径与环境版本，不保证跨环境逐字节复现。非独立标注、非保留集，不代表真实语义聚类质量或游客收益。
- 本实验只验证 GuideLoopRepository.record 在隔离内存 SQLite 上的写入、重复投递、冲突回滚、clarify 兄弟 cluster、日期兄弟 cluster、逐步状态与清理分支；不代表真实语义聚类质量或游客收益。
- 对照仅移除了 match_pair 护栏并复用同一真实 repository/SQLite 流程，属于离线护栏移除对照，不是完整产品基线或线上 A/B 对照；对照替换是进程级全局符号修改且要求严格串行执行，不支持并发隔离。
- SQLite 限制：仅使用内存 sqlite+aiosqlite 与 create_all，不验证 PostgreSQL 特性、类型/时间语义差异、并发写入/锁竞争、真实身份鉴权、HTTP API 层、触发器/迁移链；生产代码未修改。
- SQLite 会话兼容性限制：按 API 每请求新 session 路径 record/list_cases 可运行；复用同一 AsyncSession 并在 rollback/重新加载后触发 purge_expired 时会因 naive/aware datetime 比较抛出 TypeError，本基准未采用该复用方式并如实记录。
- 输入与可复现限制：问题文本/景点名取自 data/processed 仅贴近措辞；全部事件、会话、聚类编号、日期与预期均为 seed 固定的合成 fixture，非独立标注非保留集；两组顺序读取同一 fixture，input_sha256 只哈希报告输入而非独立抓取运行时参数；相同脚本/数据/依赖/种子下 fixture 确定性生成，但整次输出含时间戳、单次耗时、本机路径与 git 状态，不保证跨环境逐字节复现。
- 逐例耗时为本机单次调用计时，不用于性能结论或显著性推断。
- 评分范围仅限选定字段：observation 的 replay_id、session_key、text、unit_id、result_code、created_at，以及 list_cases 的 replay_ids、sample_questions、draft、draft_id、verification、active_revision_id 等未评分字段不参与预期匹配或门禁；duplicate 保留原值且严格要求 type(duplicate) is bool，非 bool 视为格式错误并逐例失败、进入严格门禁；本基准不是完整输出 schema/全字段校验。
- 比较分类：只有两组都通过各自预定义预期且无意外异常/阶段错误/对照设计失败的配对才可比较，再分为有效差异或有效一致；失败、崩溃、畸形返回等配对归为不可比较，不计入一致或差异。有效一致仅指所比较 behavior_signature 相同，不代表全部字段或完整返回对象等价（签名范围见 meta.behavior_signature_scope）。
- 当前评测文件为本地未跟踪新增资料，不包含在现有提交 c9af839 中；命令中的 /Users/yumir/... 为本机专用路径。
- 逐例输入、真实状态、异常与计时详见 `record_benchmark.json`、`record_cases.csv`、`record_steps.csv`。
