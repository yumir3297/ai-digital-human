# 科研实验计划与现有证据

基线 `392c853da84e58e65a85782588ab7c9a88c6e116`，记录日期 2026-12-21。本轮只运行本地确定性组件，不连接 provider、线上库或游客流量，不采集凭据。目标是判断导览主体约束、证据检索与知识变更是否可被公平验证，而不是先假设方法有效。

## 当前观察与限制

* `qa/guidematch_gate.py:13–27,68–84`：生产规则先检查 POI、目标、日期的冲突或单侧缺失；文本日期不一致时返回 clarify，随后才调用本地模型。`guide_loop/publication.py:56–93` 要求证据引用、有效时间并检查基线版本；不能由此推断来源内容真实或发布后用户收益。
* `qa/guided_selector.py` 和 `rag/retriever.py:52–109` 分别处理主体及检索范围、按当前已发布版本和撤回状态验证检索片段。`qa/evidence_retrieval.py:22–40` 将片段、来源和 entry/revision/chunk ID 向上游传递。索引新鲜性和引用支持不是同一个指标。
* `knowledge/parsers.py:18–77,80–147` 对不可提取 PDF 页、DOCX 正文图片/嵌入对象及复杂表格显式拒绝或要求人工处理；成功解析不等于语义忠实。需按文件类型、页/块及结构分别评估。
* `evolution/evaluator.py:40–46,94–145` 明确是 recorded-signal-replay；代码把非空证据当 recall 代理，并按候选类型写死 0.10–0.35 的变化和固定时延增量。它不是实际重跑候选、不是真正相关性召回或事实支持；不得把其指标、通过状态或收益用于效果声明。

## 本轮实测：固定回归样本

在 Darwin arm64、Python 3.12.9、无外部依赖环境中运行 `eval/scripts/guidematch_regression.py` 与 `evidence/research-guidematch-cases.py`。七个仓库内构造样本、固定标签；两臂输入相同。可复现：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 eval/scripts/guidematch_regression.py
PYTHONDONTWRITEBYTECODE=1 python3 docs/final-delivery/evidence/research-guidematch-cases.py | cmp - docs/final-delivery/evidence/research-guidematch-cases.json
```

逐例结果见 `evidence/research-guidematch-cases.json`。源数据 SHA-256 `9e39cc8b7eb03b058a41f0f123c453a85aaa10cef89c37ef2ad6dec7e5bee99a`；回归脚本 `c108990fefb4ff781c17ce223f3243a7522c2ac275be9e5d468b49a67cb92005`；生产规则 `f3940a6b18adef476acbea1377f6d637d2a0e01e6d5d51d3c3abd88ee116e361`。无需随机种子；未使用模型或网络。

回归脚本的简单相似度基线 4/7 正确、误复用 1；规则启发式 7/7、误复用 0。但基线仅是相似度阈值、不含结构信息；优化臂直接加入适配这组样本的复合问题规则，样本极小且非独立，**不能称为公平完整的生产基线、真实提升或模型表现**。gm-004 值得特别注意：回归启发式输出 distinct，生产 `GuideMatchGate.decide` 的同一文本日期冲突输出 clarify；所以回归 7/7 不能作为生产 gate 7/7 的证据。此处实际运行的是生产的结构规则和日期识别函数，不是模型推理或整条链路。

实际尝试 `python3 -m pytest --version` 返回 `No module named pytest`，`import sqlalchemy` 返回 `ModuleNotFoundError`。因此现有 selector、索引构建/检索及知识解析测试未执行，也未确认本机模型或真实数据可用；不能用测试代码中的 fake store/embedder 充当真实索引效果。无自动安装依赖或下载模型。

补充核查：`guide_loop/matching.py:18–45` 的生产匹配器在 POI、target 和日期守卫后，再看相似度阈值、主体缺失；现有测试样例不是游客数据。仓库文件名范围内未发现 `model.pt`、`*.sqlite` 或 `*.sqlite3`；不排除其他位置或格式，不能断言模型/记录不存在。

### R2：实际 GuideLoop 生产匹配函数的成对守卫消融

使用用户提供的只读环境 `/Users/yumir/RuanJianBei/backend/.venv/bin/python`，Python 3.13.16、SQLAlchemy 2.0.43、pytest 8.4.1、Pydantic 2.11.7、NumPy 2.5.4、rank_bm25 可导入。另一所给环境缺 NumPy（组合导入测试失败），未进一步判定其他模块。R1 中依赖缺失仅指系统 Python，不再适用于该环境。

实际调用 `guide_loop.matching.match_pair`；12 对人为构造上下文、分数及期望策略均写死在 [脚本](evidence/research-guideloop-ablation.py) 中，先于运行指定。阈值 0.82；对照臂只依据完全相同输入分数作阈值判定，相当于去掉作用域/日期守卫的单因素机制消融，不是完整历史系统或更强业务基线。生产臂和对照都不调用 embedding、真实模型或 provider。逐例双向输入、完整上下文、标签、两个决策及原因见 [JSON](evidence/research-guideloop-ablation.json)。

* `cross_poi`、`cross_target`、`cross_date`：分数分别 0.99，阈值对照均 reuse；生产臂分别 distinct，原因 `poi_conflict`、`target_conflict`、`date_conflict`。
* `missing_target`、`missing_poi`、`missing_date`：高分对照均 reuse，生产臂分别 clarify；反映保守代价，不能直接判定为用户体验更好。
* `same`、`same_date`、`threshold` 在双方条件满足时两臂均 reuse；`low_score` 均 distinct。边界 `low_missing_target` 显示低分先于缺目标检查，生产臂 distinct；`low_missing_date` 显示日期缺失先于低分检查，生产臂 clarify。12 对正反次序实际输出一致；这是本组的观察，不是全输入对称性证明。
* 这组预设标签与实现政策相同，属于机制和回归验证而非独立质量评估，不能报告泛化准确率；分数不是计算所得，不说明语义模型能力。两个臂对照天然让无守卫臂无法澄清；因此只说明该守卫改变哪些决策，不据此声称实用净收益。

在此环境进一步运行现有匹配测试中的五个纯匹配用例：5 passed、10 deselected，1 个 Starlette 弃用警告。没有运行数据库/API 测试，也未执行 BM25 或索引消融。复现：

```sh
PYTHONDONTWRITEBYTECODE=1 /Users/yumir/RuanJianBei/backend/.venv/bin/python docs/final-delivery/evidence/research-guideloop-ablation.py | cmp - docs/final-delivery/evidence/research-guideloop-ablation.json
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend /Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest -p no:cacheprovider backend/app/tests/test_guide_loop_matching.py -q -k 'semantic_paraphrase or cross_poi_hard or time_sensitive_questions or missing_referent or unknown_scope'
```

`matching.py` SHA-256 `a96534b65f57fa45282e8bf5ef0ae059fa3abd59e71277f7409afc33bdccb07a`；实验脚本 `0fbb71da9a1ef4f64aadf2a0bd0ae31418f00563f7a1914d74838290150fa7d1`。不使用随机种子、不创建数据库或访问网络。

**真实演化消融数据盘点**：仓库 `data/processed/knowledge_entries.json` 38 条、`faq_entries.json` 88 条，分别是知识内容和预制 FAQ，不是带独立相关性标签的游客检索查询；其来源许可和当前有效性本轮未核验。`visitor_behavior_summary.json` 自述 140447 行、日期 2025 年、`contains_lingshan_records=false`，用途是后台游客行为分析示例，不作为灵山问答事实源；本轮没有核验原始工作簿是否与摘要一致。`eval/testset/guide_match_test.json` 仅 7 个构造匹配样例。所查范围内没有足够的、经授权且独立标注的真实查询—证据关联样本，不能对演化的 scope、rewrite 或 reranker 给出真实效果消融。记录器 `evolution/recorder.py:77–123` 可记录查询、证据、范围及版本等信号，但这些字段不是相关性标注，且有截断/脱敏，不能假定足以完整重放。正式 gate 切断由 I2 处理，本研究不使用 evaluator 分数。

**独立工程工单 E1（不由本轮修改业务代码）**：实现仅离线、只读授权脱敏导出的成对回放工具，输入经审批的测试集和冻结知识/索引快照；分别以现行生产配置与仅改变一个已审核 runtime 参数（优先 `scope_mode`）实际调用同一检索链路，显式关闭缓存并固定模型、索引、top-k；保存逐例输出、错误、版本、时间和相关性标注引用，绝不调用 `EvolutionOfflineEvaluator` 或依其代理值计分。缺字段、模型缺失、索引不一致或权限不明时失败退出而不是补造数据。独立验收需用真实组件和隔离存储完成同输入重跑、人工复核新旧证据 ID 及版本，并验证异常/无证据/跨 POI 边界；样本授权和标注尚未满足时只验功能，不宣称效果。

### R3：生产 SQLite 知识检索与发布可见性

实际运行 `RepositoryBackedRAGService`（仓库类的真实名称）、`KnowledgeRepository`、SQLAlchemy/aiosqlite 内存 SQLite；使用生产 `QueryRewriter` 和明确为稳定顺序占位实现的 `Reranker`，没有模型、向量索引、cache 或 provider。独立内存库由测试辅助函数建表，仅存三条**人为构造的虚构知识**，两条手动设置已发布 revision，第三条未发布；不是调用导入、发布或撤回服务，因此仅验证检索对数据库状态的响应，不证明发布工作流正确性。先固定查询、范围、相关/无关 ID，再检索，逐例完整文本、ID、revision、单次耗时见 [JSON](evidence/research-repository-visibility.json) 和 [脚本](evidence/research-repository-visibility.py)。人为将查询意图设为甲景区，故乙景区同名条目标为无关；错误选择乙景区时意图与选择冲突是刻意构造的边界。

| 固定案例 | 实际结果 | 观察 |
|---|---|---|
| 莲花池，无 scope | 甲 1、乙 2 | 1 相关、2 无关 |
| 同查询，source_entry_id=1 | 甲 1 | 1 相关；限定是调用方提供，不证明实体识别正确 |
| 同查询，错误选择 source_entry_id=2 | 乙 2 | 返回无关项，同时漏掉甲；展示错误选择代价 |
| “莲花池在哪里”，无 scope | 空 | 漏掉甲；本路径对完整规范化字符串做 SQL 子串搜索，非语义检索 |
| “钟楼”，source_entry_id=1 | 甲莲花池 | 无关：该分支按 ID 获取，不检查查询字符串是否匹配；不是已验证的最终回答错误 |
| “钟楼”，无 scope | 空 | 对应条目未发布，符合本实验预设可见性 |
| 将甲设为撤回后，同“莲花池”无 scope | 乙 2 | 甲不再返回，但乙仍返回且对甲景区意图无关 |
| 撤回后同查询、source_entry_id=1 | 空 | 撤回条目未返回；不是验证完整撤回事务 |

单次耗时分别为 1.155、0.470、0.264、0.279、0.234、0.259、0.317、0.259 ms，仅该本地进程和数据下的观察，含顺序/预热效应，不作性能推断；脚本每次重新测量，耗时不会逐字复现。单次运行、无随机性；环境 Darwin arm64、Python 3.13.16、SQLAlchemy 2.0.43、aiosqlite 0.22.1，baseline commit 见上。`retriever.py` SHA-256 `ca6d85b20bec23a26173e17a0c15abfd290725c369d6c16094a983c311ff4596`；脚本 SHA-256 `c97db32644634862cfd6e591c7199e9e4ca6242e97b872096da7fd0fb41a104b`。复跑命令（耗时会不同）：

```sh
PYTHONDONTWRITEBYTECODE=1 /Users/yumir/RuanJianBei/backend/.venv/bin/python docs/final-delivery/evidence/research-repository-visibility.py
```

Q3 提供的隔离 overlay 已成功只读导入 Chroma 1.5.9；本实验**没有调用 Chroma**，也未使用替身假装真实向量结果。由于未固定真实嵌入模型和向量索引，不能推断向量检索行为。仍需 E1 正式工具、授权独立标注数据和端到端发布状态变更测试；以上结果是合成输入的机制验收，不是实地检索质量或用户效果。

### R4：真实 BGE + Chroma 的固定候选重排消融（2026-12-22）

运行前先落盘 [固定样例及标注](evidence/research-vector-fixture.json)：六条虚构景区资料、七个人造问题，每题 0 或 1 个预定相关条目；第七题无答案。标签只用于此小型机制实验，不是独立用户标注，也不证明事实真伪。SQLite 内存库直接写入条目、revision 和 chunk，调用生产 `KnowledgeChunkRepository`、`RAGIndexBuilder`、`SentenceTransformerEmbedder`、`ChromaVectorStore` 构建及查询真实临时 Chroma 索引；每题固定返回全部六个向量候选，然后以**相同候选和文本**分别调用生产 `Reranker` 稳定顺序和 `BM25Reranker`，最终 top-k=3。仅替换重排组件；无 scope、生成器、缓存、provider 或 evaluator。为避免混杂，此实验直接组合生产组件，**没有执行完整 VectorBackedRAGService 的 gate、可见性验证、fallback 或生产策略选择**；BM25 强制调用并非声称线上一定触发。基线 `Reranker` 是按候选原序截断的占位实现，不是强基线或 BM25 的反事实线上表现。

执行 [脚本](evidence/research-vector-ablation.py)，逐案候选顺序、向量分数、两臂输出/得分、相关和无关 ID、漏检及单次耗时见 [结果](evidence/research-vector-ablation.json)。固定测试集和输出：

| 问题 | 标注相关 | 稳定顺序 top 3 | BM25 top 3 | 观察 |
|---|---|---|---|---|
| q1 云湖几点开门 | a | a,e,b | a,c,d | 相关均第 1；BM25 将月山开放信息 c 排到第 2 |
| q2 云湖怎么坐公交 | b | b,e,d | b,d,a | 相关均第 1；其余均不相关 |
| q3 月山几点停止入园 | c | c,a,f | c,a,f | 两臂相同，a 为另一景区 |
| q4 云湖儿童票多少钱 | d | d,a,b | d,a,b | 两臂相同 |
| q5 从东门走到观景台要多久 | e | e,b,a | e,b,f | BM25 换入月山交通 f |
| q6 月山怎么上山 | f | f,c,a | f,c,a | 人工标注 f 仅是可相关的缆车信息，不代表完整路线答案 |
| q7 云湖今天下雨吗 | 无 | a,b,e | a,c,d | 两臂仍各返回三条不相关资料；本试验没有拒答门槛，不构成最终回答错误证据 |

本组均未漏掉标注的唯一相关条目，但**不得以此宣称总体召回或提升**：候选取完全部六条、问题和标签人为设计且规模极小，每题每臂按固定 top 3 必然返回额外条目；BM25 未改善本组相关条目排名，且若干顺序变化引入其他景区内容。没有进行统计推断；JSON 中向量查询/嵌入合计和重排是各一次测量，含冷启动、进程顺序与共享候选差异，不能作为稳健延迟比较。

运行环境：Darwin arm64、Python 3.13.16、PyTorch 2.12.0、Chroma 1.5.9、sentence-transformers 5.5.1、SQLAlchemy 2.0.43。离线加载用户指定 `BAAI/bge-small-zh-v1.5` 本地目录；revision `7999e1d3359715c523056ef9478215996d62a620` 由总控提供，**本实验未独立验证目录对应 revision**，实际 `model.safetensors` SHA-256 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`。fixture SHA-256 `1032d8fd71ef66bec2900384b1411f9574e48dafff2b940c4d82571a9034e1bf`；脚本 `40e86b383d037bdfc3350f79e47c55a6f20a2217c06978bfaf850e9c9f3ee8e5`。运行时 HEAD `0998a4421b924f06687a99b4ba97cf14b3f30200`，非 R1 的 392c853；`index_builder.py`、`vector_store.py`、`embedder.py`、`bm25_reranker.py`、`reranker.py` SHA-256 分别为 `f77d9daf241feb084e011d050daa549746ec1d188ab21bcfaad4150b1663977f`、`4483c0a77e5ffdee158d611c1a6310363123696a52368584a64d0d43b72ffc91`、`7d8f946632891307e291a9f9336079a4d546e64e8633309023607ec4a2d9762b`、`379e5856b9ea7aab87cf34736a14bf818346df0ba90ee51ef6a129ba9e751820`、`c75555f8d002205e05a35ca8aa69f9fffd95c8d81916718133e3c74c85bb0874`。

```sh
PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 /private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/deploy-uv.3L107z/venv/bin/python docs/final-delivery/evidence/research-vector-ablation.py
```

临时 Chroma 目录在预授权目录创建并清理，SQLite 只在内存中；使用 `local_files_only` 和离线环境变量，未下载模型。耗时和浮点分数可能随硬件、依赖及执行顺序波动；该记录是一次实测而非逐字节确定性承诺。

## 优先实验及下级工作单

所有实验先冻结代码、配置、数据快照及标签版本；同一输入、相同数据权限/证据快照及输出预算下比较；保留逐例数据和所有失败，禁止用测试集调规则。没有授权标注数据或 provider 就停止对应效果评价。

1. **P0 导览空间/证据**：从授权真实交互匿名化抽取独立测试集，双人盲标主体、可接受澄清、相关证据及版本，分层含跨 POI、同名、多实体、上下文指代、缺省、过期/撤回和无证据，分歧仲裁并记录一致率。对照为当前实际生产链路；候选仅变更主体约束，保持其余条件相同。逐例保存选定主体、scope、证据 ID、预测与标签，报告跨 POI 错误率、相关证据 recall@k/precision@k、拒答/澄清率及分母，成对差异与置信区间；人工校验引用是否支持具体回答。验收：全输入可重放、失败/边界完整，无法标注的不计作负例。
2. **P0 真实索引可复现性**：隔离临时数据库及实际向量存储，固定嵌入模型文件和版本、索引配置、发布快照，重建后用同一已标注查询比较当前生产检索与单因素候选（如仅开关 scope），记录检索 ID、分数、版本、空结果及过滤原因；测试发布、撤回、重建失败/切换前后可见性。独立验收：逐条可重跑、隔离无外部写入，发布版本与向量结果可核对；无真实模型则只报告功能边界，不报语义检索收益。
3. **P1 GuideMatch 与 GuideLoop**：固定规则和模型版本，对照现行生产 gate 与候选配置，使用独立人工标注的复用/不同/澄清案例；报告混淆矩阵、误复用率及其分母、澄清率、POI/日期冲突各分层和成本。再检查草稿、审核、有效期、版本冲突、发布与回滚端到端；逐例保留审批与证据引用。验收：不得沿用样本适配启发式替代生产模型；质量指标与工作流正确性分开。
4. **P1 知识解析**：使用经授权且独立标注的文本 PDF、扫描/混合 PDF、DOCX 表格和受限结构等文档，逐页/块比较可提取内容、标题、顺序及定位，记录拒绝和人工处理负担；同时测试恶劣结构和空页。验收：原文到结构化结果可追溯，拒绝不默认算错，也不把抽取成功当事实正确。
5. **P2 动态演化**：候选必须在冻结回放集上实际执行、真实读取相同索引，保留前后输出、失败与时间成本；训练/规则设计集与最终测试集隔离。先用 P0 标注指标而非 evaluator 内预设增益，通过审核再考虑独立前瞻性验证。验收：禁把 recorded-signal-replay 假设增益当实测；无 provider 不报告生成质量或线上收益。

## 可声明边界与参考

可描述为：系统设计上组合了主体范围、证据版本溯源、受控知识修订和回放门禁；本轮在七个构造案例上验证了实际规则函数的若干分支。不能据此声明算法新颖性、生产模型准确率、真实检索召回提升或用户收益；新颖性还需系统文献查新。

* Petroni 等，**KILT**, NAACL 2021，摘要明确统一知识快照并同时评价下游表现和 provenance：https://aclanthology.org/2021.naacl-main.200/ ，2026-12-21 核查。仅借鉴评估思路，不视作本项目效果证据。
* NIST TREC，**Retrieval Evaluation 101**，说明 precision 为检出结果中相关比例，recall 为相关文档中检出比例：https://trec.nist.gov/presentations/TREC7/tsld042.htm ，2026-12-21 核查。与当前 evaluator 将非空证据称作 recall 的代理不同；真实 recall 须有相关性标注及明确可评估集合。
