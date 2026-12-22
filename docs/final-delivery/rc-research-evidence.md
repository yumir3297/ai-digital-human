# 参赛创新证据：可追溯知识与审慎导览

实验与系统验收使用生产源码 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`。**参赛主张优先采用“发布版本、游客引用和撤回可追溯”；检索采纳范围可见性的实证，不申报整体准确率增长。** 本轮没有授权真实游客样本、核验过的 GuideMatch 模型权重或真实供应商测量。

## 知识检索：强基线与策略消融

独立编制并先冻结 **20 篇虚构资料、27 个问题**（21 题可回答、6 题无答案）。可回答题含改述、条件、近名和上下文冲突，3 题需要两份证据、3 题故意提供错误主体。通过生产发布服务和索引重建写入私有 SQLite、真实 Chroma 与本地 CPU BGE。主对照是同一批发布 chunk 上、使用项目中文分词的**全语料 BM25**；向量组使用生产 `build_pipeline` 和实际 `bm25_fallback` 重排。每题每臂一次预热、四次轮换顺序测量，共 **432** 个时延观察、**27** 个独立问题；指标先按题平均四次，时延为预热后的串行服务层耗时。

| 检索服务层条件 | P@5 | R@5 | MRR@5 | 无答案题返回证据 | 中位 / P95，毫秒 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 生产默认，候选窗 20 | .229 | 1.000 | .913 | 6/6 | 8.62 / 40.05 |
| 全语料 BM25 | .229 | 1.000 | .913 | 6/6 | 0.23 / 0.40 |
| 仅将 `candidate_k` 改为 5 | .229 | 1.000 | .921 | 6/6 | 7.45 / 29.53 |
| `append_subject` 组合策略 | .133 | .524 | .524 | 4/6 | 7.64 / 26.67 |

![四组检索在可回答题上的 R@5 与 MRR@5](rc-retrieval-chart.svg)

- **默认组没有超过 BM25。** 默认候选窗覆盖 20 篇语料，且两臂的分词排序有共同机制；纯 BM25 预建索引，无在线向量、数据库查询或证据门禁成本。只缩候选窗的微小升幅没有独立测试集复验，不构成上线依据。
- **范围扩大使用须谨慎。** `append_subject` 同时改变改写和范围，48/108 次进入主体范围的仓库回退，另 60 次走向量；三道错误主体题全部漏召。该臂不能将结果归因于单一过滤器。测试输入没有经过产品意图识别或主体解析。
- **无答案题暴露证据噪声。** 前三臂每道均返回 5 条不相关证据；该结果不能推断生成端是否能拒答。按题/分层计数、检索后端、证据顺序、revision/chunk、模型文件 SHA 和各次计时见 `retrieval.json`；[样本](../../eval/competition_rc/retrieval-fixture.json)与[脚本](../../eval/competition_rc/retrieval.py)固定。数据为单人标注的原创合成集，不代表真实流量。

## 主张、代码、数据的映射

`results/` 路径相对于私有证据包；[`eval/competition_rc/README.md`](../../eval/competition_rc/README.md) 给出从锁定生产源码复跑的方法。

| 对应创新 | 可写入材料的主张 | 实现与原始证据 | 不能由本次结果推出 |
| --- | --- | --- | --- |
| 知识版本 | 管理发布后的当前版本可被游客引用；改草稿保持旧版，发布后替换，撤回后隐藏。向量物理保留不会被当作可见版本。 | [`publication.py`](../../backend/app/services/knowledge/publication.py)、[`visibility.py`](../../backend/app/services/knowledge/visibility.py)、[`chroma_retriever.py`](../../backend/app/services/rag/chroma_retriever.py)；`results/workflow.json` 所录的草稿 → v1 → v2 草稿 → v2 → 撤回；`acceptance/managed-bge.log` 和独立浏览器 `acceptance/browser/rc-tourist-reference.json`。 | 所有并发窗口、旧实体清理即时完成、浏览器问答实际使用 BGE。 |
| 多模态证据 | 图片候选本身不建立主体；对当前发布版确认后，主体和引用范围一致；旧确认被拒，显式文字景点优先。 | [`vision_evidence.py`](../../backend/app/services/qa/vision_evidence.py)、[`test_vision_evidence_atomic.py`](../../backend/app/tests/test_vision_evidence_atomic.py)；`results/workflow.json` 的固定图片、原提示、未确认／当前确认／旧确认三臂。 | 实景识别、ASR 音频转写和模型生成质量。视觉服务返回固定合成提示，检索用数据库回退。 |
| DynEvo | 三条合成信号生成两类提案。预览只报告观测，两个提案均无候选测量值，审批/发布四次拒绝 `409/evaluation_gate_failed`；有效策略不变，未生成发布记录。 | [`recorder.py`](../../backend/app/services/evolution/recorder.py)、[`evaluator.py`](../../backend/app/services/evolution/evaluator.py)、[`service.py`](../../backend/app/services/evolution/service.py)；`results/evolution.json`；上表是真实检索服务的隔离策略对照。 | 自动学习、线上策略晋级，或召回、延迟、成本提升；`reranker_mode` 可出现在策略表，不代表生产执行据此切换。 |
| GuideMatch | FAQ 精确快路不受不可用门禁影响；测试中的非精确命中停止走 FAQ 快路；带图片或已指定景点的请求继续走证据路径。五例行为符合预期。 | [`faq_path_resolver.py`](../../backend/app/services/qa/faq_path_resolver.py)、[`guidematch_gate.py`](../../backend/app/services/qa/guidematch_gate.py)；`results/guidematch_route.json`。对照是同一生产 matcher 的门禁空缺与 `UnavailableGate`；两臂均无向量 FAQ 索引。 | 模型辨别能力、端到端澄清率。退出快路不等于浏览器已经提示澄清。 |
| GuideLoop | 16 个记录场景，两组各自预期均符合；移除范围/日期保护后 9 例行为改变。试点审批路径须经复核和操作员确认，撤回后游客停止复用旧答案。 | [`repositories/guide_loop.py`](../../backend/app/repositories/guide_loop.py)、[`guide_loop/publication.py`](../../backend/app/services/guide_loop/publication.py)；`results/historical/guide-loop/` 和 `results/workflow.json`。 | 自动语义聚类质量、运营复核代替事实核查、普通生产包已开启复用试点。 |
| CASS | 13 个固定条件均符预期：30/31 分钟、忙碌、主动开关，来源与观测/抓取时效；预警可独立抢占且不会冒充天气观测，撤销/过期不抢占。 | [`guide_context.py`](../../backend/app/api/guide_context.py)、[`policy.py`](../../backend/app/services/guide_context/policy.py)；`results/context.json`，固定归一化输入和时钟、实际请求校验与路由决策。 | 真实上游天气、实际预警覆盖、游客到场或前端真实预警后的恢复。 |

同源工作流独立检查 **137/137**、**51** 次 ASGI 请求、**14** 条 SSE 流和 **94/94** 项附带回归。13 条流各有唯一一个 `done(complete)`；过期视觉确认的那一条只有预期的 `vision_confirmation_stale` 终态错误。发布使用真实 Chroma 与测试嵌入器，问答使用数据库回退；真实 BGE 的生命周期由另一组单独验收。

证据包的 `innovation-packs/` 按 DynEvo、GuideMatch、GuideLoop、CASS、知识版本与检索、多模态拆包。共享工作流和旧版机制回归的原始文件在对应小包内原样保留，便于交叉核查；可从 `SHA256SUMS` 核对同一文件。

## 负结果与历史规程

`8cb9944` 的两个历史 runner 原样从 Git 取出，在本轮生产源码上执行。原 `run_benchmark.py --strict` 保留返回 **2**：归簇选定断言 **15/15**（另有 2 个预期异常），情境选定输出 **22/22**，静态可见性 **17/17**，旧视觉断言 **1/12**。旧视觉输入把 `resolution_source` 固定为显式文字主体 `query`，原预期仍要求图片覆盖、清除或强制报错；当前产品保留显式文字主体。旧断言失败逐例留存，本轮以当前候选的原生视觉单测和作用于当前目录的隔离工作流补证，不改写旧口径。第二个 `record_benchmark.py --strict` 返回 **0**，两臂各 **16/16**，签名变化 **9**、未变 **7**；比较是消融诊断，两个臂按各自预设断言评分。

供应商、权属、目标部署、现场设备和真实游客招募均有独立的[放行前置条件](rc-freeze-gates.md)。
