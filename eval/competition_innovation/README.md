# 离线代码级小规模合成对照（competition_innovation）

只用本机代码、现有虚拟环境与合成测试数据，对以下 4 个生产模块做真实调用的**护栏/分支回归对照**：

| 模块 | 被测入口 | 护栏移除/简化对照基线 | 本实验能说明什么 / 不能说明什么 |
|---|---|---|---|
| `guide_loop/matching.py` | `match_pair` | 仅按合成相似度阈值 `score >= threshold` 判定 reuse/distinct | 说明合成分数输入下范围/日期/目标护栏是否生效；**不是语义模型评测，也不是实际对话分簇实验** |
| `guide_context/policy.py` | `make_decision` | 固定常规讲解，不读取剩余时间/播放占用/主动开关/选定天气状态 | 说明选定天气状态下的规则分支与部分 `evidence_status` 字段；样本未覆盖全部天气/证据状态，**不能称为完整证据新鲜度正确率** |
| `qa/vision_evidence.py` | `resolve_vision_evidence` | 盲信图像候选/按景点代码绑定，忽略景区、版本、发布状态与异常 | 仅验证确认/版本约束后的**结构化 `scope`/`active_subject` 解析**；不测视觉识别精度，也不验证对后续检索结果的实际影响 |
| `knowledge/visibility.py` | `VisibilityService` | 不做可见性过滤，直接接受全部静态缓存引用 | 隔离内存库上的**静态发布快照过滤检查**；**不是缓存失效、缓存命中或端到端检索时效实验** |

> **禁止跨模块比较总体正确率**：各模块任务、预定义预期和判定标准不同，只在各自模块内看规则分支是否按预定义预期工作。

## 重要声明

- **所有测试场景均为人工合成**，标记为 `synthetic`；景点名和问题文本仅取自仓库 `data/processed/knowledge_entries.json` 与 `faq_entries.json` 以贴近真实措辞。
- **非独立标注、非保留集**，不能代表真实游客分布，也不得据此宣称真实用户效果。
- 不调用网络模型、付费服务或下载大模型；天气/预警、视觉目录、知识库的旧版/新版/撤回/未发布记录均为人工合成 fixture。
- `knowledge.visibility` 使用独立的内存 SQLite 数据库（`sqlite+aiosqlite:///:memory:`，`Base.metadata.create_all`），不连接线上或持久化数据库，也不测试缓存失效流程。
- 处理组直接导入当前 worktree 的 `backend/app/...` 源码执行；运行前只检查 4 个关键模块已加载 `__file__` 位于指定 `--repo-root/backend` 下，若不在则拒绝运行。脚本记录 runner 与源码文件 SHA-256 供审计，但**不校验已加载代码/字节码与磁盘文件或预期提交哈希一致**，也不覆盖全部依赖文件。对照基线为护栏移除/简化实现；每个用例记录一份 `input` JSON 及 `input_sha256`，处理组与基线按同一用例数据构造调用参数，但基线按设计可能忽略部分输入字段；`input_sha256` 仅对报告内 `input` 记录计算哈希，未独立抓取或比对两组运行时实际参数/对象。
- **分母预先确定**：各模块可评分分母在运行前由用例定义决定（matching 15 个可评分 + 2 个预期异常单列；policy 22；vision 12；visibility 17）。意外异常与评分阶段错误按失败计入原分母，不缩小分母；matching 的预期异常用例单列统计、不计入决策分母；policy 的 `selected_evidence_field_accuracy` 分母由预先定义的 18 个含 `evidence_status` 期望的合成用例固定；无有效样本的比率输出 `null`（Markdown 显示 N/A），不按 0 处理。
- **独立失败 ID**：matching 的主判定（决策/预期异常）失败 ID 为 `failed_case_ids`，原因码失败 ID 单列为 `reason_code_failed_case_ids`；policy 的主判定失败 ID 为 `failed_case_ids`，选定 `evidence_status` 字段失败 ID 单列为 `selected_evidence_field_failed_case_ids`；另有 `scoring_error_count` 与逐例 `scoring_error` 记录评分阶段畸形输出错误。
- **policy 已评分输出类型校验**：评分前显式校验 `decision`、`decision.action`、`decision.reason_codes`、`rule_ids`、`safety_events`、`weather_adaptation`、`evidence_status` 等已评分字段类型；其中 `safety_events` 必须为 `list` 且元素为 `dict`，非 list（例如正常返回但 `safety_events={}`）会记为逐例 `scoring_error` 并计为失败，不会因 `len({}) == 0` 而通过。未对未评分输出字段做完整 schema 校验。
- 结果 JSON/Markdown 记录 `runner_sha256`（运行时的 `run_benchmark.py` 文件哈希）、commit、数据与源码哈希、依赖版本与运行命令。
- **仓库状态**：评测文件目前为本地未跟踪新增文件，**不包含在现有提交 `c9af839` 中**；下文命令里的 `/Users/yumir/...` 路径为本机专用，复现时请替换为自己的仓库路径与 Python 虚拟环境路径。

## 复现步骤

在仓库根目录执行（复用既有可用虚拟环境，不安装依赖）：

```bash
PYTHONPATH=/Users/yumir/RuanJianBei-experiment/backend \
/Users/yumir/RuanJianBei/backend/.venv/bin/python \
eval/competition_innovation/run_benchmark.py \
  --repo-root /Users/yumir/RuanJianBei-experiment \
  --output-dir eval/competition_innovation/results \
  --strict

PYTHONPATH=/Users/yumir/RuanJianBei-experiment/backend:/Users/yumir/RuanJianBei-experiment/eval/competition_innovation \
/Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest \
  eval/competition_innovation/tests -q
```

**严格模式**：`--strict` 会在全部结果文件写完之后检查处理组；若存在以下任一情况，CLI 返回退出码 `2`（结果文件仍保留以便排查）：
- 任一模块主判定失败或出现意外异常；
- matching 的 `reason_code` 独立评分失败（即使决策本身正确）；
- policy 选定 18 例的 `evidence_status` 字段独立失败（即使主判定正确）；
- policy 已评分输出类型校验失败，如 `safety_events` 不是 `list`（即使函数正常返回且原计数碰巧为 0）；
- 评分阶段出现逐例 `scoring_error`。

非严格模式仍会写出结果并在 stderr 打印 `WARNING_GATE_FAILED_NONSTRICT`，退出码为 `0`；脚本自身崩溃/导入失败返回 `1`。

**门禁边界（不等于全字段校验）**：严格门禁只覆盖上述已评分项与异常/评分错误，不覆盖输出全部字段（例如 policy 的 `reasons`、`suggestions`、`data_mode`、`evidence_refs`，matching 的 `score` 回显等）。`vision_evidence` 的 `treatment.logged_exception`（捕获生产 logger ERROR 日志）与 `knowledge_visibility` 的 `summary.read_epoch` 仅作为诊断记录，**不参与匹配判定或严格门禁**；报告与 JSON 元信息中会明确标注。

脚本自动生成：

- `results/benchmark.json`：元信息（commit、runner SHA-256、数据与源码 SHA-256、依赖版本、运行命令、分母规则、严格门禁覆盖范围、不参与门禁的诊断字段、限制）、逐模块汇总（含独立失败 ID）、逐例输入/期望/处理组与基线输出/异常/评分错误/计时、失败案例与意外异常。
- `results/cases.csv`：逐例扁平表，含输入/期望/两组状态、输出、错误、耗时；主判定列明确命名为 `treatment_primary_pass` / `baseline_primary_pass`（不再使用易误解的 `treatment_pass` / `baseline_pass`，仅代表该模块主判定而非全字段通过），并含独立的 `treatment_reason_pass` / `treatment_evidence_pass` / `baseline_reason_pass` / `baseline_evidence_pass` 与 `*_scoring_error` 列（不适用项留空）。JSON 逐例同时提供 `treatment_primary_pass` / `baseline_primary_pass`，并保留语义相同的 `treatment_pass` / `baseline_pass` 历史别名字段用于兼容。
- `results/benchmark.md`：简明中文汇总、独立失败 ID、严格门禁覆盖范围与诊断字段说明、解释边界与限制声明。

## 覆盖场景概览

- **matching（17 例；15 可评分 + 2 预期异常）**：合成相似度分数下的同景点同问、同景点日期一致、跨景点高相似、同景点跨目标、日期冲突、缺失日期、非时间敏感缺日期、低相似度、未知范围、缺目标、阈值边界，以及 NaN/>1 非法分数抛错（预期异常单列，不计入决策准确率分母）。这是 `match_pair` 护栏回归，不是语义模型或实际分簇。
- **policy（22 例；其中 18 例检查选定 `evidence_status` 字段）**：默认常规、剩余 30/31 分钟边界与 15 分钟、剩余未知、播放占用、关闭主动及优先级、缺少 preferences、demo 标记、有效严重预警、预警过期/撤销/状态过期、天气证据过期、非可信来源预警、有效/过期/观测过期降水适配、非 severe 预警、非法时间戳、unavailable 状态。仅覆盖选定合成天气状态。
- **vision（12 例）**：无视觉、未确认候选、有效确认绑定、目录标题覆盖图像候选名、跨景区、旧版本、未知景点、目录中不存在该条目（仅模拟合成目录缺席，未单独构造可区分真实下架状态的记录）、非数字/0 编号、目录查询异常（捕获日志仅作诊断）、空当前景区标识。仅检查结构化 scope/active_subject 与错误分支；`logged_exception` 不作为门禁项。
- **visibility（17 例）**：当前已发布分块/条目对、旧版本引用、无修订分块、已撤回条目、未发布条目、混合引用、不存在分块/条目对、分块与条目编号不匹配、空引用边界；另记录内存库 `read_epoch() == 7`，该 epoch 仅作诊断不参与门禁。静态快照过滤而非缓存失效。

## 故障注入与回归测试覆盖

`tests/test_benchmark.py` 除正常回归外，验证：

- policy / vision / visibility / matching 发生意外异常时，预定分母保持不变、分子不增加、失败用例 ID 记录正确、证据字段分母仍为预定义 18；
- **无异常、仅篡改评分字段**的回归：只改 policy 某例 `evidence_status`（主判定仍正确）或只改 matching 某例 `reason_code`（决策仍正确）时，分别产生独立失败 ID 并触发 `--strict` 退出码 `2`，同时 JSON/CSV/Markdown 结果文件完整保留且准确呈现失败 ID；
- 畸形输出尽量在评分阶段逐例记录 `scoring_error` 并继续完成其余用例（例如 matching 输出缺字段、policy 把 `safety_events=[]` 正常替换为 `{}`、policy `rule_ids` 含不可哈希项），该用例计为失败并触发严格门禁；其中“无异常返回 `safety_events={}`”另有严格 CLI 负例，验证退出码 `2`、结果文件保留、JSON/CSV/Markdown 记录逐例失败与类型错误信息；若畸形输出在调用/归一化或 JSON 序列化阶段抛错，则按逐例执行 `error` 记录，仍不保证覆盖任意 Python 对象；
- 注入故障后结果文件仍完整写出，`meta["gate_failures"]` 记录门禁失败，`--strict` CLI 返回退出码 `2`，干净运行返回 `0`；
- 测试不再断言基线分数高低，只检查处理组与预定义预期、分母结构、输出结构、诊断字段不计入门禁与报告措辞。

## 结果解读限制与已知缺口

- 正确率/匹配率只说明被测代码在**人工合成预期**下是否走到预期分支；基线是护栏移除/简化对照，不代表任何实际产品基线或用户效果。
- 不同模块不可比较；本实验没有真实用户样本、没有独立标注、没有保留集、没有检索/生成端到端评测，也没有视觉模型精度评测。
- policy 只抽查选定天气状态，未覆盖全部天气图标、证据时效边界与外部数据源组合；wrong-source 仅按规则检查安全/适配是否忽略非可信来源，当前实现仍因 `source` 非空且时间新鲜把该快照计入 `evidence_refs` 并标 `data_mode=live`（如实记录，未修改生产代码）。
- vision 不验证确认后的检索召回或最终回答质量；`absent_spot_confirmation_stale` 仅表示合成目录无该条目，不能区分真实“已下架”与从未收录/其他目录差异；`logged_exception` 仅诊断不参与门禁。visibility 不验证真实数据库迁移、缓存失效链路或并发；`read_epoch` 仅诊断不参与门禁。
- **不宣称输出全字段受严格门禁**：严格门禁只覆盖各模块预定义已评分项与异常/评分错误，未检查全部输出字段；CSV 的 `treatment_primary_pass` 也只表示主判定通过；policy 类型校验覆盖已评分字段类型，未对未评分字段做完整 schema 校验；处理组模块来源仅按导入路径检查，源码/runner 哈希仅记录不校验已加载代码一致性；`input_sha256` 仅哈希记录用例输入，未独立验证两组运行时参数一致。
- 耗时是单次本机 CPython 调用耗时，仅用于逐例计时，不做性能结论或显著性推断。
