# 独立只读证据索引与主张边界（2026-12-24）

**结论：可以引用固定合成样本上的检索、版本可见性及局部模型先导观察；不得宣称检索优于强基线、GuideMatch 23/23 正确、真实用户收益或组合净收益。** 本审查没有复跑模型、工作流、浏览器或供应商；“独立核对”指直接从原始逐例文件重算计数、哈希和指定指标，不等于独立重复执行实验。

## 来源与代码身份

| 来源 | 固定提交／证据 | 此次核查 |
| --- | --- | --- |
| `origin/release/competition-rc` | `0ad5f67a51426f30a73e8060e757990f10929401`；`docs/final-delivery/rc-research-evidence.md`；`eval/competition_rc/{retrieval.py,retrieval-fixture.json}` | 这是交付与工具提交；文档指明**实测生产源码**为 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`。分别核对两提交的 `backend/` 树 `2c113face3814f0509db53b1f38bd04f7f1a3c3a`、`frontend/` 树 `1b05bc8b9ce8d1728b4d65a9263b96118afa8b79`，两对相同。不把交付 HEAD 或当前其他工作树 HEAD 写作实验运行代码。 |
| `origin/experiment/core-innovation-evaluation` | `8cb9944e76a4145926e639a8beeb1c38c708640a`；`eval/competition_innovation/README.md`、`README_record.md`、`results*/` | 历史合成规则／仓库机制 runner，不是真实语义模型准确率；后续 RC 在锁定生产源码上执行历史 runner 的失败也必须保留。 |
| `origin/experiment/evidence-results` | `15d853a798d46886a1c8444367a8b2f77b988fef`，**树中仅 `README.md`** | 可公开的聚合摘要，不含逐例原件、模型、runner 或原始实验分支。公开摘要及 Git 可达性不构成其他私有材料外发许可。 |
| RC 本机受限原包 | `RuanJianBei-competition-rc/eval/results/competition-rc-db06e2b-handoff/private-evidence/`，特别是 `results/retrieval.json`、`results/historical/`、`results/workflow.json`、`results/guidematch_route.json` | 逐文件复算 `SHA256SUMS` **331/331**，`SOURCE_SHA=db06e2b…`；私有原件留在原处，未复制入本分支。清单一致只证明当前字节与清单一致，不是第三方签名。 |
| 独立存放的同源复跑 | 私有 `rc-offline-20261223/{retrieval.json,workflow.final.json,SHA256.json,*.exit}` | 清单 **15/15**、检索与最终工作流退出码均 0；两次前置工作流退出 1（沙箱拒绝 Git `/dev/null`；失败报告缺 `head` 触发 runner 错误）不能删改为成功。 |

## 27 题检索：直接重算

原包 `results/retrieval.json` 有 **20 篇合成资料、27 题（21 可答、6 无答案）**，4 臂 × 每题 4 个计时 trial = **432**。fixture SHA-256 `31c89c9ab7dc5e2db428588d2e1176f46c3cdc14f658c0c5ec05716f137ec9cd`；runner SHA-256 `931ecf88d66ae2663b78feef15c32a10a1c79f9085791953d8d0bf1b41f46bc3`，均与 RC Git 对象字节相符；原包及复跑所记 BGE 权重 SHA-256 均为 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`（本次没有重新读取模型权重）。按逐 trial 的相关 ID、排名和无答案计数重算，P@5／R@5／MRR@5 与原包摘要一致；逐题逐臂逐 repeat 比较两批有序证据 ID，**432/432 相同**。这是固定小样本、固定脚本和模型文件指纹下的重现，不是 432 道独立题。

| 臂 | P@5 / R@5 / MRR@5（21 道可答题） | 无答案题返回非空证据 | 观察到的检索后端 |
| --- | --- | --- | --- |
| 默认 | .229 / 1.000 / .913 | 6/6（每题 5 条无关证据） | vector 108/108 trial |
| 预建全库 BM25 | .229 / 1.000 / .913 | 6/6（每题 5 条） | full_corpus_bm25 108/108 |
| 候选窗 5 | .229 / 1.000 / .921 | 6/6（每题 5 条） | vector 108/108 |
| `append_subject` 组合臂 | .133 / .524 / .524 | 4/6 | subject-scope 仓库回退 48/108、vector 60/108 |

默认**没有优于 BM25**；候选窗 5 的 MRR 差异未经独立留出检验；`append_subject` 同时改变多个条件与实际后端，不能归因单一 scope 开关。预建 BM25 不承担同样的在线向量／数据库工作，毫秒数不能写成同口径生产加速或费用节省。无答案检索到无关证据不自动等于最终答错，但也不能声称可靠拒答。

`results/workflow.json`：`status=passed`、检查 **137/137**，失败数组空；原报告记录 51 次 ASGI、14 条 SSE 与 94 项附带回归；本次没有重放 API 或重新验计数器。发布使用真实 Chroma 但测试嵌入器，问答采用数据库回退、生成与视觉为替身；不能把它和另一批 BGE 或 Flash 结果拼作同一条真实端到端路径。历史 `results/historical/exit-status.txt` 为 `run_benchmark 2`、`record_benchmark 0`：旧视觉断言 **1/12** 与现行显式文字主体优先的规则冲突（11 例失败）；GuideLoop 记录臂各 **16/16** 仅是各自合成预期，9 例比较签名变化，并非聚类准确率。`results/guidematch_route.json` 五个 FAQ 路由例符合预设，使用 absent／unavailable gate，**没有真实 GuideMatch 前向**。

## “23 matching” 消歧：真实 GuideMatch 的另一批私有先导

本地私档 `~/.local/share/ruanjianbei-evidence/guidematch/pilot-v2.iKfaTgWv/` 保存 `result.json`、`questions_v2.json`、两份代理双标和清单；输入／输出清单分别核对 **6/6、4/4**。直接联结原题、两份标注及预测：**24 对合成问句；23 对双标一致，其中 14/23 预测等于一致标签；金标非 reuse 的 12 对中 4/12 被预测为 reuse**（`q03`、`q72`、`q53`、`q98`）。`q06` 标签有分歧，未强行纳入 23 对；按两种标签计分别是 **14/24 或 15/24**。单独从逐条 `completed_model_forwards` 求和得到 **23 次真实本地前向**，余下 `q64` 是日期硬规则短路。**23 既不是 23/23 全部正确，也不是 23 个真实用户样本**；14/23 的分母是标签一致对，不是仅模型前向的子集。两份标签是代理盲标而非经授权人工独立金标；本次核算没有再执行前向或检验对游客答复的影响。

本机两处忽略目录 `.cache/guidematch/seed13/model.pt` 只读重算 SHA-256 均为 `c999999e8f78149bdfdbb9830a4590b43046c0e47e79c05a363cf2c0a0d0842e`；权重存在不等于衍生许可或公开再分发授权。内部 `docs/evidence-closure/guidematch-asset-audit.md` 记载负责人同意**本轮隔离评测**，LCQMC 具体许可和候选权重再分发范围尚未完全核清；这份内部文件不在上述公开分支。

## 负结果及禁止主张

- 内部 `docs/evidence-closure/joint-boundaries-result.md` 记载 J02 四个浏览器／真实 BGE 边界例：**3/4 满足预设业务判据**；非空索引的无支持题仍把一条无关的有效来源送入生成，页面可见无关资料。一次生成在途换版虽中止后续文本／落库，**提交前已经送达浏览器的旧来源仍可点开**。此处是只读核对既有报告，未重新复核 J02 私有逐例清单；生成是替身，不能声称真实模型在该条件下必拒答或必误答。
- 内部 `docs/evidence-closure/owner-decisions.md` 和 `paired-target-proxy-pilot.md` 指明正式确认主层 **0/32**；本机代理路径预检有严格页面检查未过、资源硬限及独立人员／预标未完成。先导和机制对照不能当组合交互显著性或“值得上线”的确认实验。
- `origin/experiment/evidence-results:README.md` 记载真实 Flash 两条合成直连请求 2/2 完成、190 tokens；按公开费率的 ¥0.000352 仅估算，**没有实际扣费凭证**。不推导真实费用节约、总体生成准确率、拒答率或上线收益；J01 单条真实 BGE→Flash→浏览器正常路径属于另一批，不能外推未测的边界或并发。
- 禁用“BGE 检索显著提升／碾压 BM25”、“GuideMatch 23/23 正确”、“规则臂 100% 即真实模型准确率”、“视觉识别或 CASS 实时天气已验收”、“动态演化自动学习且提升召回／成本”、“发布撤回可清除所有已发送来源”、“完整真实用户端到端或四臂净收益已证实”。允许明确注明批次、合成来源、固定代码、分母及失败记录的机制描述。

## 2026-12-25 增量复核

单独只读核对了 `39a2284` 的跨属性生产试点、默认关闭的冻结 50 题及综合交互和反馈原件。17 组对照、寄存点 15 组逐字节回归及冻结逐例（除耗时）均与公开数据相符；确认 12/14 无答案题同时发出来源和最终引用。综合交互和反馈的运行身份分别保留，不作为同一当前系统的完整答案试验。补充原件、版本、哈希与运行边界见 [复跑索引](rerun.md#跨属性证据试点)。

## 当前可用性及授权边界（未发生付费调用）

本次只测试**当前进程环境变量是否非空**：`DEEPSEEK_API_KEY=true`，`LLM_API_KEY=false`、`GUIDEMATCH_MODEL_DIR=false`、`BGE_MODEL_DIRECTORY=false`；未读取或保存密钥值，未发网络请求，未查询供应商余额、账户状态或账单。两处本地 seed13 权重文件存在。内部审批记录仅准既有 Flash 受控批及 seed13 隔离评测，并不自动批准本代理新付费批次、任意其他模型、公开分发或正式用户数据。当前凭据非空**不证明**仍可用、余额足够、可出站或本次另有具体调用授权；因此没有做“免费探活”或任何付费模型调用。要新增真实调用须先取得新的批次、预算／止损、可发送载荷和账号确认；不能从上述检测推断已获放行。
