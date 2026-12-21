# V2 检索演化返修复验

**对象**：`delivery/evolution-gate@5628f8ba54eba8256460002c0604df77b100709e`；对照 `99c7f14`、`bd1f63e` 和原集成基线 `392c853`。下文源码路径、行号均指复验分支。

**结论**：上一轮的演化审批、发布、回滚和伪重建阻断已关闭，普通知识发布与标准索引重建不受影响。**可以作为门禁修复合入，但不能据此签收“无策略写入的研究预览”或“干净竞赛包”**：空策略环境第一次查看会持久化默认策略；有历史策略行的环境仍会自动执行该规则。若 V2 合入即代表完整交付，见下列阻断及验收条件。任何环境均不得把这次观测或旧通过状态当作真实候选效果证据。

## 已证实的问题与阻断

| 严重性 | 位置 | 触发与影响 |
| --- | --- | --- |
| **P1 · 阻断干净包签收；不阻断明确保留兼容的补丁** | `backend/app/services/evolution/policy.py:170–199`；`backend/app/api/chat.py:234–268,315–319,497–504`；`backend/app/services/qa/pipeline.py:392–399,560–568` | 目标库只要有 `rag_evolution_policy.policy_key='default'`，聊天构建 pipeline 就自动加载其规范化规则，不检查 release 状态、历史 evaluator 或 `passed`。合成旧策略 v9 在真正的 `build_pipeline` 中改写“原词”为“甲景点 改写词”，产生主体 scope，使用 `top_k=8`、向量 `candidate_k=33`（配置设置的是 37）。关闭演化写入口并未停用历史策略，也没有随本补丁提供运行期关闭开关。仅有历史 release 而没有策略行则不激活 release rules，这点也已用合成库验证。若包复用旧 DB，不能宣称执行默认策略；若目标库状态未核验，不能推定有或没有该问题。 |
| **P2 · 若验收要求预览不写策略，则阻断该项** | `backend/app/api/evolution.py:136–139,152–158`；`backend/app/services/evolution/service.py:42–64,93–104,205–206` | 空库带有效管理员认证 `GET /overview` 会 `INSERT` 并 `COMMIT` 一条默认策略；无可生成样本时调用 `POST /candidates/generate` 也会落默认策略。均已复现，而聊天在同一空策略环境无需写入即可使用默认配置。首个 GET 不是纯读；默认行持久化了当时的 epoch/index 快照，不能当后续 runtime 的真值。与下文 22 次被拒绝请求确实零写入并不矛盾。 |
| **P2 · 历史报表可被预览的评测接口覆写** | `backend/app/services/evolution/service.py:155–183,213–220`；`frontend/src/views/admin/EvolutionManage.vue:44–46,69–82` | 已发布、已撤回候选的 `POST /evaluate` 均返回 200，将 `status` 改为 `evaluation_failed` 并换掉 `evaluation_id`。合成已发布候选保留 `published_epoch`，历史 release 仍 `active`、策略仍引用该候选，但 overview 的 `published_count` 从该状态推导，重评后变成 0。页面只禁用 `published` 行的按钮，`withdrawn` 行仍可点，后端也未保护 `published`。不绕过门禁，但会破坏历史归属和报表一致性。要承诺历史只读，应禁止终态重评，或把补充观测与历史状态/结果指针分离。 |
| **P2 · 预览元数据不能用作冻结 baseline** | `backend/app/services/evolution/service.py:42–64,103–127,155–167`；`backend/app/api/evolution.py:38–47,136–139`；`backend/app/services/evolution/evaluator.py:52–65,68–114` | 存量策略快照与 `KnowledgeState` 不同（正常知识发布也会推进 epoch）时，overview 的“当前策略”和新候选 `base_*` 照抄策略行快照，既不规范化历史规则，也不是请求读取的 epoch/profile。合成库中 overview/候选使用 epoch/generation `3/4`，规则 profile `current`；实际 runtime 是 `12/18`、`balanced`；同一候选的两条观测还分别来自 epoch 10、11。API 的 `baseline` 只是聚合这些旧记录，不能证明用同一配置执行过对照。冻结流程若把该字段或管理页当真值即阻断研究签收；界面若继续展示这些数字，宜明确标成“策略记录快照”，而不是当前索引。 |

另见测试盲点：`backend/app/tests/test_dynamic_evolution.py:251–291` 的旧 chunking 测试定义了 `scenario` 却未执行，且内部仍假设 approve 成功；`422–426` 只检查标准索引路由存在。两者不能独立证明旧 chunking 路径或标准索引可用。本次补了独立 HTTP/本地索引复验；建议把这些断言固化到项目测试。界面把操作称为“回放评测”（`EvolutionManage.vue:46,154–160`），尽管说明文案承认未执行策略，仍建议改为“汇总已记录样本”。

## 已通过的复验

- **新观测没有候选结果。** 对两条合成样本（10/30 ms）调用真实 `POST /candidates/{id}/evaluate`，得到 HTTP 200、`optimized: null`、`passed: false`、`metrics.validated: false`，`baseline.latency_ms` 是 `count=2, avg=20, p95=30`。观测运行仅写候选和评估表（存在策略行时），没有改知识/index。代码没有执行候选；`recall_quality` 实际按是否存在证据计算，`source_support_rate` 也是记录级代理，不能当作相关性召回或事实支持标签。见 `evaluator.py:52–65,68–114`、`service.py:155–183`、`api/evolution.py:103–114`、`schemas/dynamic_evolution.py:60–67`。
- **发布门禁与旧数据无关。** 在隔离数据库用真实 API 路由和正常管理员认证：七种候选情况（旧版本通过、当前版本伪造通过且声称 validated、指向别的候选的评估、评估缺失、悬空 ID，以及历史已发布/已撤回）各执行 approve、publish；历史 candidate/rollback releases 覆盖 active、rolled_back、superseded；伪 rebuild 分别发送空请求、`current`、`balanced`、残缺 JSON。共 **22 次 HTTP 409**。已有候选 publish 全是 `evaluation_gate_failed`，已有 release rollback 全是 `evolution_rollback_disabled`；终态 approve 为 `candidate_not_reviewable`，其余为 `evaluation_gate_failed`；伪 rebuild 全是 `evolution_index_rebuild_retired`。SQL 监听无 DML（含策略、epoch、缓存及 release），真实本地索引的 active/pending 文件快照、活动 collection 名称和记录数均不变。代码 `service.py:137–146,186–203` 不读取 evaluation 决定写操作；不存在的候选/发布记录仍走 404，不代表可放行。`api/evolution.py:217–225` 不接收 profile、DB session 或 index builder。
- **普通知识发布和索引仍可用。** 同一隔离环境用管理员 `POST /api/knowledge-publications/` 得到 202 `queued`，执行正式 `KnowledgePublicationService.run_publication` 后为 `succeeded`，发布 revision 正确切换，epoch `12→13`，演化 `index_generation=18`、profile `balanced` 未变。再调用标准 `POST /api/admin/build-rag-index` 得到 200，实际本地 Chroma 激活包含一条合成 chunk 的 collection；`GET /api/admin/knowledge-index-status` 返回 `current: true`，受管索引 generation 为 4。embedding 是确定性测试替身，publication job 由测试显式执行，非后台 worker 调度测试。见 `backend/app/api/knowledge_publications.py:18–27`、`backend/app/api/admin.py:218–257`、`backend/app/services/rag/index_publication.py:15–62`。这也印证演化 `KnowledgeState.index_generation/profile` 与受管 `KnowledgeGeneration`/active collection 不是同一事实，标准重建不负责校正历史演化 profile。
- **回归结果。** Darwin arm64、Python 3.13.16、隔离 SQLite/本地临时目录：`pytest -q -p no:cacheprovider app/tests/test_dynamic_evolution.py app/tests/test_knowledge_publication.py app/tests/test_knowledge_index_admin.py app/tests/test_rag_index_builder.py` 为 **44 passed**（1 条依赖弃用警告）；`node --test frontend/tests/admin-evolution-route.test.mjs` 为 **1 passed**（源码路由断言，非浏览器验收）；`git diff --check 392c853..5628f8ba` 通过。独立 API 检查另用预备隔离依赖中的实际本地 Chroma；模型和 provider 均未联网。

## 冻结 baseline 与合入条件

1. **门禁补丁**可以单独合入：对存量部署的准确承诺是“禁止任何新批准、发布、演化回滚及伪重建；现存 `default` 策略继续运行”。不能把“仅预览”理解成不产生候选/观测记录，或把旧策略当成受验证策略。完整交付如要求预览不写运行策略、不改历史，先补掉首次 GET/生成的策略初始化副作用和历史重评问题，再复跑空库/存量矩阵。
2. **干净竞赛包**须在目标包实际使用的新迁移/导入隔离库核验，不带旧 dump 或卷；启动后先确认无遗留 `default` 策略（或确认其为明确批准的默认配置、无 candidate 关联，规则逐项比对），不能只看 release 表为空。运行时直接用 `EvolutionPolicyService.get_runtime_policy('default')`/聊天 pipeline 取规范化实际值：无策略行为 v1、无 candidate、默认 `top_k=5/candidate_k=20`（非仅看环境变量）；有效 `KnowledgeState.index_profile` 仍覆盖规则，包括无策略行时的 profile。本次合成空策略库即便另有 `active` 的 rollback release 也没有采用 release 规则，但 `KnowledgeState.profile=balanced` 仍生效于 runtime 元数据。还须独立验证实际受管索引 `generation == indexed_generation`、active collection 对应且无 pending；按代码版本和实际知识快照封存后再跑合成聊天探针。未验证目标包 DB/卷，不签其干净状态；不要用演化回滚、手改 epoch/generation 或改报表去“冻结”。
3. **E1/P2 研究 baseline**不是候选字段、默认配置模板或旧历史分数。如果要代表现行部署，先取得经授权的隔离快照，再在快照上封存实际生效的规范化 `default` 规则（含 version/candidate）、`KnowledgeState` epoch/profile/演化 generation、独立受管索引代际和 active collection、知识 revision/chunk 快照；另外记录模型与回退、查询改写、scope、实际检索后端、有效 `top_k/candidate_k`，关闭答案缓存，并冻结查询集、标注和输出预算。`append_subject` 同时可能改写 normalized query 和加主体 scope（`policy.py:81–97,117–154`）；后者可切到 repository fallback（`chroma_retriever.py:119–130`），不能把这个开关的总效果归因给单一机制。`reranker_mode` 和 `chunk_profile` 也不能仅凭规则名推断已执行：`chat.py:264–268` 仅在 RAG 对象原本有 `reranker_mode` 属性时设置它，当前向量/仓库实现不由该字段驱动；标准重建链路没有 profile 参数。按 `research-method-and-evidence.md:49–51,104–110` 和 `research-review.md:42`，缺授权标注、同一有效索引或真实组件时只验功能，不报告召回、支持率、收益或真实消融；不要使用 evaluator 代理值计分。

**未验证与剩余风险**：未连接业务、未查看真实数据和配置、未执行真实 embedding/reranker/provider、未跑生产 PostgreSQL 迁移或双进程切换、浏览器权限与显示仅源码断言，未重复整个应用的 SSE/E2E 或重跑全量套件。目标包清洁性、真实模型与数据效果均不在本次通过范围。未改产品代码或发布评论。

## 续修复验：`f50a06c6ebe0fc5fc7e7bb39c00236cdc33a47bf`

**结论：不建议按完整 I2 合入 `f50a06c`，迁移说明续修 `5c73099` 也未解除代码阻断。** 历史终态保护已覆盖本轮要求的状态、时间、epoch 和 release 证据；原门禁与普通知识发布/重建保持。仍需修掉空策略 GET/有效样本生成的策略 DML，以及把存储快照误标为“当前实际生效基线”的界面/API，才可签收。存量策略继续执行属兼容行为，不要求修改迁移或删除正常种子；干净包按本节修正后的条件核验。`5c73099` 相对被测提交仅改 `docs/evolution-preview-freeze.md`，本节分别评价两版文档。

### 阻断与已关闭项

| 优先级 | 源码位置（`f50a06c`） | 实证与合入条件 |
| --- | --- | --- |
| **P2 · 阻断：空策略路径仍写运行策略** | `backend/app/services/evolution/service.py:42–64,101–114,217–218`；`backend/app/api/evolution.py:136–139,152–158` | 三个互不污染的无策略私有库：有效认证 `GET /overview` → 200、**1 条策略 INSERT**；空样本 `POST /candidates/generate` → 201 `[]`、**0 条策略 DML**；有一条 `no_evidence` 样本的生成 → 201、一条候选且 **1 条策略 INSERT**。两条 INSERT 均已提交并从独立连接读到。`f50a06c` 只对无分组早退，没有去掉共有 helper 的 `add/commit/refresh`。必须让缺行时读取无持久化副作用：GET 零写；空生成零写；有样本生成只写候选，不碰策略、epoch 或索引。测试应分别覆盖这些入口，不能只测空生成。 |
| **P2 · 阻断：实际生效与历史元数据没有分开** | `backend/app/api/evolution.py:38–47,136–139`；`backend/app/services/evolution/service.py:42–45,135–137`；`backend/app/services/evolution/policy.py:170–199`；`frontend/src/views/admin/EvolutionManage.vue:22–29,44–47,53–55` | 合成旧策略 v9：overview 展示存储 epoch/generation `3/4`、`current`，连一个 runtime 不支持的原始字段也原样返回；真正 runtime 是 `12/18`、`balanced` 且忽略该字段。候选 `base_*` 仍抄 `3/4`；两条观测实际来自 epoch 10、11。界面本次反而把原快照改名为“当前实际生效基线”，并把下方内容称为实际规则。候选元数据可保留为快照，但不能冒充实际运行；应分栏/分字段展示，或至少标明 overview 是存储快照并提供明确的只读 runtime 核验入口。`KnowledgeState.index_generation` 也不是受管索引代际。样本区“非候选回放”表述已改善，按钮仍叫“回放评测”。 |
| **P2 · 已证实的额外不一致：只被生效策略引用的候选** | `backend/app/services/evolution/service.py:66–72,147–161,165–193`；`backend/app/services/evolution/policy.py:189–198` | 指定的六类历史候选测试通过，见下。另用 `default.candidate_id` 指向一个仍为 `draft`、无时间/epoch、无 release 的合成候选：`evaluate` 和 reject 均 200，覆盖 evaluation 指针和 reviewer，实际策略依然引用该候选。这个组合仅在存量数据不一致时出现，未声称正常发布会产生；不绕过 publish，但与“运行中的历史候选仅留报表”不符。若要对任意存量不一致声明历史只读，应保护此类关联，或通过可执行的预检拒绝该状态。 |
| **P1 · 干净包条件：保留兼容不等于已经冻结** | `backend/app/services/evolution/policy.py:170–199`；`backend/app/api/chat.py:234–268`；`backend/alembic/versions/e7d4a8b1c2f3_add_dynamic_evolution_rag.py:102–115` | 再次实际构建聊天 pipeline：存量 v9 自动改写“原词”为“甲景点 改写词”、生成主体 scope，使用 `top_k=8/candidate_k=33`（配置中的候选数是 37）；关闭演化门禁及普通发布/重建后也不变。正常迁移种子不是这样的存量规则，具体核验见下。没有证据表明目标包带非默认策略；也不凭合成库签目标包的清洁性。 |

### 路由与保全复验

- 未新增、删除或改路由注册；服务改动影响既有 `GET /api/evolution/overview`、`POST /api/evolution/candidates/generate`、`POST /api/evolution/candidates/{id}/review`、`POST /api/evolution/candidates/{id}/evaluate`。另查 `GET /api/evolution/{samples,candidates,releases}` 均 200；正常草稿新观测仍为 `optimized: null`、`passed: false`、`validated: false`，允许 reject，reject 后重评为 409。
- **历史保护：18 次 HTTP 409。** 六种独立标记：`published`、`withdrawn`、只有 `published_at`、只有 `published_epoch`、只有 `withdrawn_at`、`draft` 但关联已回滚 release。每类尝试 `evaluate`、approve 和 reject（带不同 reviewer/note）；分别得到 `candidate_not_evaluable`、`candidate_not_reviewable`、`candidate_not_reviewable`。无 SQL DML；逐行比对候选、旧 evaluation、release、策略、知识状态和缓存，全字段不变，实际本地索引指针也不变。此结论不包含上表额外的“仅策略引用”反例。
- **原矩阵：22 次 HTTP 409，无 DML。** 原七种候选 approve/publish、四条候选/回滚 release、四种伪 rebuild 请求均保持；候选、旧 evaluation、release、策略、知识状态/代际、缓存快照及实际本地 Chroma active/pending、collection 名称和记录数均不变。
- **普通路径：** `POST /api/knowledge-publications/` 202，真实发布服务执行后 `GET /api/knowledge-publications/{job_id}` 为 `succeeded`，revision 切换、epoch `12→13`，演化 generation/profile 不变。标准 `POST /api/admin/build-rag-index` 200，实际本地 Chroma 激活新 collection 并收录一条合成 chunk；`GET /api/admin/knowledge-index-status` 得 `4/4, current=true`。确定性 embedding，测试直接驱动正式发布服务，不是后台 worker 调度验证。
- **定向回归：46 passed**（1 条依赖弃用警告），同上轮四个后端文件；`node --test frontend/tests/admin-evolution-route.test.mjs` **1 passed**，`git diff --check 5628f8b..f50a06c` 通过。`test_dynamic_evolution.py:252–263` 只覆盖空样本生成；无法发现 GET 和有样本生成的策略 INSERT。前端仍是源码断言，未做浏览器交互。

### 冻库判定修正：接受正常迁移种子，不删行

用户补充的集成证据：干净 `git archive 0006b87` 加 PostgreSQL migrate 后，BGE 探针断言不存在 `default` 行而失败。独立核验：`0006b87` 与 `f50a06c` 的该迁移文件无差异；`e7d4a8b1c2f3_add_dynamic_evolution_rag.py:108,115` 创建 nullable `candidate_id` 并插入 `(1,'default',1,'{}',1,1)`，没有给 candidate 赋值。本轮在 **`f50a06c` 全新隔离 SQLite 实际迁移到 head `f8a1b2c3d4e5`** 后只读查询，确得 `id=1/default/v1/'{}'/NULL` 一行，候选、评估、release 均零行。复用实际 `EvolutionPolicyService.get_runtime_policy('default')` 得 v1、无 candidate、无别名/改写、`top_k=5/candidate_k=20`、`scope_mode=preserve_explicit`、`reject_cross_scope=true`、`reranker_mode=resilient`、profile `current`；`KnowledgeState` 为 `1/1/current`，受管代际为 `1/0`（**只迁移尚无当前索引**）。未复跑 PostgreSQL/BGE；共享迁移 SQL 和实际 SQLite 结果已独立证实 PG 现象的代码原因。

可执行的核验顺序（对私有目标 DB 快照只读，下列 SQL 已在迁移测试库运行；替换上文 `5628f8b` 的冻库表述）：

```sql
SELECT version_num FROM alembic_version;
SELECT id, policy_key, version, rules_json, candidate_id
FROM rag_evolution_policy ORDER BY id;
SELECT count(*) FROM rag_evolution_candidates;
SELECT count(*) FROM rag_evolution_evaluations;
SELECT count(*) FROM rag_evolution_releases;
SELECT id, epoch, index_generation, index_profile FROM knowledge_state;
SELECT id, generation, indexed_generation FROM knowledge_generations;
```

1. 用目标代码新迁移/导入、不混入旧 dump 或卷。接受可信 `default/v1/{}/NULL` 种子；**核对无非默认策略行、无历史候选/评估/release、无 candidate 关联**。缺种子不是正常迁移结果；不删除种子、不修迁移来通过断言。记录目标 SHA、迁移版本和实际行值。
2. 读 `EvolutionPolicyService(session).get_runtime_policy('default').to_dict()`，逐项比对规范化规则及独立的 `KnowledgeState`。不要用管理页 overview、候选 `base_*`、旧分数或环境变量替代。正常套件的 `current` profile 与实际索引状态仍须分别核实。
3. 只在准备交付 vector 路径时要求实际索引有效：正常导入/构建后用标准索引状态确认 `current=true`，核对 `generation=indexed_generation`、active collection 和无 pending，固定 revision/chunk 及模型配置，再跑隔离合成聊天探针，记录实际后端、scope、改写、top-k、候选数与回退。不允许本地缺真实证据时跳过检查并宣称效果。

`f50a06c:docs/evolution-preview-freeze.md:7,11` 两处文案有阻断：声称无策略 GET 不写、并把没有 `default` 行当干净库要求。`5c73099:docs/evolution-preview-freeze.md:7,11` **已更正允许正常迁移种子**，但仍错误声称无策略 overview 不写；也应补齐对额外策略行/历史候选的显式检查。其定向 `pytest` 命令主要走测试建表与注入 session，不能作为迁移或实装索引的证明。以上是报告建议，未修改产品文档、迁移、测试文件或提交。

## 最终复验：`75b0f9541e12ce4a5e3722c8c5000f33724b14e9` 私有叠加于 `016fa2b`

**结论：I2 可按以下六笔顺序合入；此前报告的代码阻断均已关闭，未发现新的合入阻断。** 此结论来自本轮独立复验，不沿用上一版其他 reviewer 的判定。保留存量策略兼容不是默认停用演化规则；最终干净包仍需按冻库清单核验目标 DB/卷，不能用本次隔离结果代替。

### 合入顺序（按依赖逐笔，不发布中间结果）

| 顺序 | 完整提交 SHA | 作用 |
| --- | --- | --- |
| 1 | `99c7f14fa6a337fd75221fe137d97b3977bfe8f2` | 观测与未验证候选门禁的初始修复 |
| 2 | `bd1f63e8f037468bb5cd0acb770200977f1083ee` | 独立管理端暴露研究预览 |
| 3 | `5628f8ba54eba8256460002c0604df77b100709e` | 完全关闭发布/回滚，退役演化重建 |
| 4 | `f50a06c6ebe0fc5fc7e7bb39c00236cdc33a47bf` | 保护历史终态；空生成早退 |
| 5 | `5c730992b4c973f218d347c99886d0f9c3a1968c` | 正常迁移种子冻库口径 |
| 6 | `75b0f9541e12ce4a5e3722c8c5000f33724b14e9` | 预览只读、策略引用保护、runtime/快照分离 |

六笔均不在 `016fa2b9fb0a3539f85abad5708a52d3aa4d8cb8` 的祖先中。实际以该 SHA 的 `git archive` 为基底，在私有临时目录逐笔 `git apply`，无冲突；I2 触及的 11 个文件与 `75b0f95` 的同名文件逐一字节比对相同，其余文件保留集成版。若合入时集成头已前进，先确认未重复纳入同系列，按同序在最终头重跑；不把本次叠加称作已经提交或已在更新后的头通过。

### 独立行为证据

| 检查 | 复验结果 |
| --- | --- |
| **策略空表无副作用** | 三个独立 SQLite 合成库均无策略行，保留不等于默认值的 `KnowledgeState=6/9/balanced`。认证 `GET /api/evolution/overview` → 200，零 DML，runtime 正确返回 `6/9/balanced`；空 `POST /candidates/generate` → 201 `[]`，零 DML；有一条可生成样本 → 201，只观察到一次 `INSERT INTO rag_evolution_candidates`，无策略、状态或索引写；重复生成 → 201 `[]`、零 DML。策略表始终 0 行。实现 `backend/app/services/evolution/service.py:66–78,133–166,239–241`。旧会落库的 `get_policy()` 仍定义在 `42–64`，全仓生产调用搜索未找到调用者，本轮无入口可达；建议后续删除死代码防误用。 |
| **存量运行规则与历史快照分离** | 同一认证 overview 的 `policy` 保留旧存储 v9、epoch/generation `3/4`、profile `current` 和未知字段；新增 `runtime_policy` 与直接调用实际 policy service 的结果全相等：`12/18`、`balanced`，未知字段已丢弃。新候选 `base_*` 仍为 `3/4`，文档和 UI 明示仅为快照。实际 `chat.build_pipeline` 仍读取旧规则：正常知识发布/重建后依然按 alias+subject 改写、保留主体范围，使用 `top_k=8/candidate_k=33` 而不是环境里的候选数 37。API 新增字段而保留原 `policy`、计数和路由；没有策略行时旧字段是无副作用的展示占位（`{}`、`1/1`），不是实际规则。仓库内管理页已改读 runtime。见 `backend/app/schemas/dynamic_evolution.py:97–107`、`service.py:239–272`、`backend/app/services/evolution/policy.py:170–199`。 |
| **18+22 门禁及额外策略关联** | 原六种历史标记对 evaluate、approve、reject 的 **18 次**请求全部 409；额外把 `draft` 候选仅挂到在用 `default.candidate_id`（无 release、无时间标记），同样 **3 次**全部 409。原七种候选 approve/publish、四种回滚记录、四种伪 rebuild 共 **22 次**仍均 409。三组均无 DML；候选、旧评估、release、策略、两类知识代际和缓存逐行快照，以及实际本地索引 active/pending 文件、活动 collection 名和记录数不变。见 `service.py:80–94,169–191,220–237`。正常草稿仍能汇总为 `optimized:null/passed:false/validated:false`，正常拒绝仍成功，拒绝后重评 409。 |
| **普通知识与外围接口** | 合成资料走 `POST /api/knowledge-publications/` 202，真实发布服务后作业 `succeeded`、revision 切换、epoch `12→13`，演化 profile/代际不变；标准 `POST /api/admin/build-rag-index` 200，未替换集成重建入口，用集成的确定性测试 embedder + 实际本地 Chroma 切换活动 collection、收录一条 chunk，标准状态 `4/4,current=true`。另跑 `GET /api/evolution/{samples,candidates,releases}` 200。无路由注册变更；主应用路由清单与 gateway surface 一致，演化仍为 admin-only/token 边界。 |
| **真实 Chrome，独立管理端生产构建** | 用已备依赖在私有目录构建 admin `dist`；Chrome headless 加载实际构建文件，浏览器请求由测试拦截供给合成 API（真实后端另外按认证 HTTP 测过），无网络出站。无令牌直开 `/admin/evolution` 跳登录且不调用研究 API；有测试令牌则侧栏和页面可见，发四个带 Bearer 的 GET。页面将历史 `epoch 3/generation 4` 与 runtime 规则 `balanced/candidate_k:33` 分开，runtime 文本不含旧值 `current` 或未知字段。撤回行按钮不可用，正常草稿可汇总，无审核/发布/回滚/重建控件。模拟旧 API 无 `runtime_policy` 时页面不崩溃，显示 `{}`。依据 `frontend/src/views/admin/EvolutionManage.vue:22–30,45–48,119–134`。 |
| **冻库重跑** | 私有 SQLite 使用集成叠加版实际迁移到 `f8a1b2c3d4e5`：仅可信 `default/v1/{}/NULL`，候选/评估/release 皆空；实际 runtime 为 v1、无候选、默认规则和 `current`，受管代际 `1/0`（只迁移未建索引，不能判当前索引有效）。`docs/evolution-preview-freeze.md:7–17` 已对齐现行 API、副作用、种子和预检。仍使用上节 SQL、实际 policy service 及独立受管索引清单；不要求删种子或改迁移。 |

**测试与边界：** Python 3.13.16；已有隔离环境运行 `test_dynamic_evolution.py`、`test_knowledge_publication.py`、`test_knowledge_index_admin.py`、`test_rag_index_builder.py`、`test_gateway_api_surface.py` 共 **53 passed**（1 条依赖弃用警告）；前端 `node --test tests/admin-evolution-route.test.mjs` **1 passed**；admin 构建成功（有既有资源/包体警告）；`git diff --check 392c853..75b0f95` 通过。进程使用拒绝网络的沙箱，未连接业务或外部 provider。浏览器不是实时后端/NGINX 联跑；未重跑 PostgreSQL/BGE、真实模型、独立 worker 生命周期或最终包整体验收。剩余非阻断体验问题：只由 release 或策略关联识别的历史 `draft` 行，UI 没有终态证据可禁按钮，点击仍会由后端 409；新 UI 遇旧 API 时宜显示“运行时信息不可用”，不要把 `{}` 当实际规则。只追加本报告，未修改产品或提交。
