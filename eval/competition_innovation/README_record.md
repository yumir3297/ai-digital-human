# GuideLoopRepository.record 隔离 SQLite 合成基准（独立于已有 runner）

本阶段新增独立脚本 `record_benchmark.py` 与测试 `tests/test_record_benchmark.py`，输出到独立目录 `results_record/`，**不覆盖**已有 `results/` 中的阶段一结果。未修改任何生产代码。

## 做什么

- 使用**每个用例、每个分支各自全新**的 `sqlite+aiosqlite:///:memory:` 内存数据库（`Base.metadata.create_all`），真实调用工作区 `backend/app/repositories/guide_loop.py::GuideLoopRepository.record`。不落盘、不连接生产库、不执行迁移链，也不验证 PostgreSQL 方言。
- 按 API 每请求新 `AsyncSession` 的边界（参照 `backend/app/core/deps.py::get_db_session`）执行每一步：成功 `commit`，预期业务异常按 API 逻辑 `rollback`。
- 固定随机种子 `seed=20260501`，全部观察/预期标记 `synthetic`；问题文本与景点名仅取自仓库 `data/processed` 以贴近真实措辞，全部事件、会话、聚类编号、日期与预期均为人工合成。非独立标注、非保留集。
- 覆盖 16 个场景：单条写入、重复投递（同载荷与同 event_id 不同载荷）、跨景点冲突、跨目标冲突、缺失 `poi_id` 范围、缺失 `target_id`、缺失日期（时间敏感）、日期冲突兄弟 cluster 及其复用、非时间敏感缺日期合并、同范围复用与 category 保留/升级、超过 14 天保留期清理、首条观察缺日期、跨景点优先于日期冲突。
- **逐步骤状态评分**：每个预期步骤都预定义了 `state_after`（observation/case 数量、cluster/决策/原因码、case category/status），实际逐步状态来自真实内存 SQLite 查询；另外分别在 `list_cases` **之前**记录并评分 `state_before_list_cases`、在之后评分 `final_state`，保证 `record()` 自己的过期清理必须已发生，不能被随后 `list_cases()` 内的 `purge_expired()` 掩盖。
- **`list_cases` 返回严格校验**：必须返回 `list`；逐元素校验必须是 `dict` 且 `cluster_id` 为非空字符串、不得重复；返回元素个数必须等于预期个数；非 dict 元素、重复 `cluster_id`、数量不符都会记为预期失败并进入严格门禁，不再被过滤或字典覆盖静默丢弃。
- **分阶段记录异常**：按 `setup`、`baseline_patch_enter`、每步 `record_input`/`record`/`commit`/`rollback`/`step_session`、`query_step_state`、`query_state_before_list_cases`、`list_cases`、`query_final_state`、`baseline_patch_exit`、`engine_dispose` 记录异常阶段与详情，而不是丢成单一笼统错误或中断整次运行。
- 逐例还记录每步真实输出、异常、`state_after`、最终 SQLite 表状态、`list_cases()` 结果、计时。

## 离线对照（仅移除护栏）与独立预期

- 对照组使用**同一** `GuideLoopRepository.record` 与相同 SQLite 表/事务流程、**相同逐例观察输入**；仅在对照执行期间于进程内临时将 `app.repositories.guide_loop.match_pair` 替换为“保留分数阈值校验、移除 poi/target/日期/缺失范围/缺失目标护栏”的版本，并在 `finally` 恢复原函数。未改动生产文件。
- **串行全局替换限制**：这是进程级全局符号替换（monkeypatch），两分支必须在同一进程/事件循环中严格串行执行；不得与其它请求、线程或并发基准同时运行。每个对照分支结束后运行器校验原符号已恢复，恢复失败会进入对照设计失败严格门禁。
- **对照有独立预定义预期**：每个用例在 fixture 中同时给出 `expected`（处理组）和 `baseline_expected`（对照，9 个护栏相关用例预定义为合并进原 cluster，7 个用例与处理组相同）。两组分别按各自预期评分；对照异常/意外错误、预定义对照行为不匹配或恢复失败均记为对照设计失败，**不会被当成“预期差异”**，而是进入严格门禁。
- **比较分类明确区分三类**：只有两组都通过各自预定义预期、无意外步骤/阶段异常且无对照设计/恢复失败时才是可比较配对，再按原始签名分为**有效差异**（`valid_difference`）或**有效一致**（`valid_identical`）；任一失败、崩溃、畸形返回或设计失败的配对记为**不可比较**（`incomparable`），单列 `behavior_incomparable_case_ids` 与原因，**绝不计入有效一致或有效差异**。
- **“有效一致”仅指所比较签名一致**：比较对象是 `behavior_signature`（步骤状态/选定输出/错误与阶段、`list_cases` 状态与错误、最终 observation 选定基础字段与 case `cluster_id`/`category`/`status`），不是完整输出对象或全部字段等价；未评分字段不在签名范围内，具体范围见 `meta.behavior_signature_scope`。
- 正常结果：处理组 16/16 符合预定义预期；对照 16/16 符合其独立预定义对照预期；9 个护栏用例为有效差异，7 个用例为有效一致，0 个不可比较。该差异仅用于验证护栏效果，**不代表真实语义聚类质量、线上产品优劣或游客收益**。

## 评分范围（仅选定字段）与未评分字段

本基准的严格门禁**只称“选定字段符合预期”**，不是完整输出 schema 或全字段校验，具体范围记录在 `meta.scoring_scope`（Markdown 也会列出）：

- 已评分：步骤状态/选定输出字段（`duplicate`、`cluster_id`、`match_decision`、`reason_code`）、预期错误类型与预定义错误消息子串、每步 `state_after` 及 `state_before_list_cases`/`final_state` 的选定字段（event/cluster/决策/原因码/`queried_date`/`poi_id`/`target_id`/`category`/`origin`/`evidence_ids` 与 case `cluster_id`/`category`/`status`）、以及 `list_cases` 的结构和选定字段（`cluster_id` 唯一性、`category`、`observation_count`、`distinct_session_count`、`clarification_required`、`clarification_reasons`）。其中 `duplicate` **原值记录**且严格要求 `type(duplicate) is bool`：非 bool（如非空字符串、空列表）不再被 `bool()` 强转，逐例记为格式失败并触发严格门禁。
- **未评分、不参与预期匹配或门禁**：observation 的 `replay_id`、`session_key`、`text`、`unit_id`、`result_code`、`created_at`；`list_cases` 的 `replay_ids`、`sample_questions`、`draft_id`、`draft`、`verification`、`active_revision_id`（仅要求 `status == "ok"`）；observation 返回顺序与 `elapsed_ms` 诊断计时；步骤输出中的 `event_id` 仅在 observation 状态中评分。未评分字段即使被生产实现改变，本基准也不会据此判失败。

## 严格门禁

`--strict` 在全部结果文件写出后，若存在以下任一情况返回退出码 `2`（结果文件保留供排查）：

- 处理组预定义预期失败，或出现未预定义的步骤异常/任何阶段异常；
- 对照未匹配其独立预定义预期（对照设计失败）、出现未预定义步骤异常/阶段异常，或对照全局替换未恢复；
- 阶段错误（包括 `list_cases` 崩溃、状态查询失败、写入/回滚/提交阶段异常等）。

非严格模式仍写出结果并在 stderr 打印 `WARNING_GATE_FAILED_NONSTRICT`，退出码 `0`；脚本自身预检/导入失败返回 `1`。

## SQLite 兼容性说明（如实记录）

按 API 每请求新 session 的真实路径，`record`、`commit/rollback`、`list_cases` 在内存 SQLite 上可运行。实测发现一个会话复用边界问题：若复用同一个 `AsyncSession` 并在 `rollback`/重新加载后调用 `list_cases()` → `purge_expired()`，SQLite 返回的 naive datetime 与 timezone-aware cutoff 会在 SQLAlchemy ORM 同步评估中抛出 `TypeError: can't compare offset-naive and offset-aware datetimes`。因此本脚本按 API 的每请求新 session 方式隔离执行，并在结果中记录该已知限制；这不代表已验证 PostgreSQL、连接池或并发行为。

## 输入与可复现限制

- 处理组与对照顺序读取同一用例的同一 `steps` fixture 字典构造请求；`input_sha256` 仅对报告内用例输入计算哈希，未独立抓取或比对两组运行时实际参数对象，也未覆盖真实语义输入、HTTP/鉴权层或并发请求。
- 相同脚本、源码、`data/processed` 数据、依赖版本与种子下，fixture 与预期内容确定性生成；但整份结果包含 `generated_at_utc`、单次调用耗时、git dirty 状态与本机绝对路径（如 `/Users/yumir/...`），跨机器、依赖升级或数据/源码变更时不保证逐字节复现，也未提供容器锁或独立复跑校验。
- fixture 为合成数据、固定日期基准（`BASE_TIME`）与固定种子；不是独立标注、保留集或真实游客分布。逐例耗时为单次本机计时，不用于性能结论或显著性推断。

## 故障注入回归测试

`tests/test_record_benchmark.py` 除正常回归外，包含真实注入测试（均在真实 SQLite/仓库执行路径中注入，而非只篡改结果字典）：

- **对照崩溃**：在对照补丁生效时让 `GuideLoopRepository.record` 抛 `RuntimeError`，验证处理组仍通过、对照崩溃记为 `baseline_unexpected_errors` 与对照设计失败、不计入行为差异，`--strict` 返回 `2` 且恢复原符号；
- **`list_cases` 崩溃**：让 `list_cases` 抛异常，验证两组均记录 `stage=list_cases` 阶段错误并触发严格门禁，同时已有步骤与 `state_before_list_cases` 仍保留；
- **写入不清理**：仅让 `record()` 内的 `purge_expired()` 失效、但仍让随后 `list_cases()` 正常清理，验证 `step 2.state_after` 与 `state_before_list_cases` 捕获未清理，而 `final_state` 已被后续 `list_cases` 掩盖的旧盲点不再漏检，严格门禁失败，且该配对记为不可比较而非一致；
- **对照设计失败无异常**：让对照补丁实际不生效，验证对照行为不符合预定义对照预期时即使无异常也记为设计失败并触发严格门禁，该配对记为不可比较而非一致；
- **畸形 `list_cases` 返回**：真实让 `list_cases()` 返回“合法元素 + 非 dict 元素”或“重复同一 `cluster_id` 元素”，验证严格列表校验、数量/唯一性检查触发 `--strict` 退出码 `2`，并确认失败配对记为不可比较、`behavior_identical_case_ids` 为空。
- **`duplicate` 非 bool 格式错误（不抛异常）**：真实包装 `GuideLoopRepository.record` 使其正常返回 observation、不抛异常，但把 `True` 换成非空字符串、把 `False` 换成空列表；验证结果 JSON/CSV 保留原始 `duplicate` 值，逐例预期评分因 `type(duplicate) is not bool` 失败，`--strict` 返回 `2` 且全部输出文件仍写出，失败配对记为不可比较而非一致。

## 复现

在仓库根目录执行（不安装依赖；`/Users/yumir/...` 为本机专用路径，复现时请替换）：

```bash
PYTHONPATH=/Users/yumir/RuanJianBei-experiment/backend \
/Users/yumir/RuanJianBei/backend/.venv/bin/python \
eval/competition_innovation/record_benchmark.py \
  --repo-root /Users/yumir/RuanJianBei-experiment \
  --output-dir eval/competition_innovation/results_record \
  --seed 20260501 --strict

PYTHONPATH=/Users/yumir/RuanJianBei-experiment/backend:/Users/yumir/RuanJianBei-experiment/eval/competition_innovation \
/Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest \
  eval/competition_innovation/tests/test_record_benchmark.py -q
```

## 输出与校验

独立目录 `results_record/` 自动生成：

- `record_benchmark.json`：meta（commit、`script_sha256`、`fixture_sha256`、seed、依赖与 SQLite 版本、源码/数据哈希、SQLite 预检、会话边界、串行全局替换方式、输入/可复现边界、`scoring_scope` 选定/未评分字段、`behavior_signature_scope` 签名比较范围、严格门禁失败列表与限制）、汇总（处理组与对照各自预期通过率、两组意外步骤/阶段异常数、对照设计失败数、有效差异/有效一致/不可比较三类、不可比较原因）、16 个用例的输入/预期/独立对照预期/两分支逐步骤真实输出与异常/阶段错误/逐步与 `list_cases` 前后真实状态/比较分类/计时。
- `record_benchmark.md`：简明中文结果、对照预期、评分范围（含未评分字段）与限制。
- `record_cases.csv`：逐用例汇总表（含处理组/对照预期、失败详情、阶段错误、比较分类与不可比较原因、行为差异路径）。
- `record_steps.csv`：逐步骤（两分支）真实输出/异常/异常阶段/计时/`state_after`。

若 SQLite 预检失败或导入模块不来自当前 worktree，脚本会以 `RECORD_BENCHMARK_BLOCKED_OR_FAILED` 退出非零并报告具体阻碍，不伪造结果。

## 已知缺口与声明

- 本实验不是语义模型评测，也不是真实对话分簇或游客收益实验；所有场景均为合成。
- 未验证 PostgreSQL、并发写入、鉴权、HTTP 层、迁移链或缓存/发布流程；对照依赖串行进程内全局替换，不具备并发隔离。
- 当前评测文件为本地未跟踪新增资料，不包含在现有提交 `c9af839` 中；本机绝对路径与具体依赖版本会影响复现环境。
