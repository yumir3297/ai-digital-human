# 实验复跑和本地原始证据索引

本目录 `results/` 仅放脱敏聚合数据。以下本机路径为**私有原始证据**，不能把文件或逐例原题、生成文本提交到 Git。不要把本说明中的绝对路径误当其他机器通用安装路径。

## 固定输入、身份与路径

| 项目 | 本机位置或身份 |
| --- | --- |
| 实验独立分支 | `experiment/competition-minimal-acceptance`，由 `release/competition-rc` `0ad5f67a51426f30a73e8060e757990f10929401` 分出 |
| 历史生产源码 | `db06e2b8978c73d990ed2dc1057e1b043cd4051e`，RC 后端／前端 Git 树相同；每次新修复以本分支单独提交记录 |
| 原始历史包 | `/Users/yumir/RuanJianBei-competition-rc/eval/results/competition-rc-db06e2b-handoff/private-evidence/`；`results/{retrieval,workflow}.json` |
| RAG 修改前、修改后检索 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/rag-evidence-{before,after}.json` |
| 36 题四阶段未通过的逐例 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/rag-qa-acceptance-final.json`；冻结新题 `backend/app/tests/subject_scope_holdout.json` |
| 追加独立探针后的 50 题复核 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/rag-qa-50-{before,after,final}.json`；`backend/app/tests/subject_scope_probes.json`；未通过统计与原始哈希见 `backend/app/tests/evidence_gate_followup.md` |
| 当前分支澄清修复后的 50 题逐例 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-ambiguous-20261224/qa-50-e5c00f6.json`（SHA-256 `8b3a3b74d663623c74aceb343c662b5c4bc505f363d4eed4eb72a61e5e4f76de`，运行源码提交 `e5c00f6ce13a7addf1121cc0a93e0b126752fea1`），同目录 stderr；目录 `0700`，文件 `0600`；初次调试的 `qa-50-final.json` 运行时仍有未提交改动，**以 e5c00f6 版本为正式复核** |
| 生成前词项门禁可行性诊断（负结果，非生产修复） | 上述私有 50 题逐例为输入；`backend/app/tests/evidence_overlap_diagnostic.py` 仅离线分析；同目录 `overlap-diagnostic.json` SHA-256 `1f5c06c6943d924337885ff87067c3361aea86e39ea86b305e169c5ec107be60`；数值及边界见 `backend/app/tests/evidence_gate_followup.md` |
| 静态知识实时余量护栏的 50 题复跑（局部正结果） | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-ambiguous-20261224/qa-50-53ea362.json`（SHA-256 `9e0e6afc075c4bff667b8ee6f76bf39d3608c649d426a2217b984dd87a5e70fd`，源码提交 `53ea362dcd3b1cab8fab9dce999d18f80fe598e2`），同目录 stderr；目录 `0700`、逐例文件 `0600`；局部改善与剩余失败见 `backend/app/tests/evidence_gate_followup.md` |
| 实时余量 FAQ/复用快路径绕过修复后复跑 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-ambiguous-20261224/qa-50-3e1e542.json`（SHA-256 `0805204dc5e30f166cbc819a4529f19a5a28780eb2317f7118de6520012d9fdc`，生产源码提交 `3e1e542e0928aa5f9482e5d42644b5773bc3a214`）；单独的合成 FAQ 快路径回归见 `test_live_inventory_evidence.py`，该 50 题原件没有 FAQ 注入，不能充当 FAQ 真实端到端证据 |
| GuideLoop 换版回退修复后冻结 50 题复跑 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-7fae495-0yGUojDD/qa-50-7fae495.json`（SHA-256 `bd50090bea73c3bdb61ec74d380b73bdf03010e495439294e359320142a36d53`，运行源码 `7fae495ac010311a08b55e5e828f0d5f09d0fd52`）；stderr 同目录；目录 `0700`、文件 `0600`；与 `3e1e542` 对比 50 个逐例金标/检索/来源/引用/澄清评分行均未变化；冻结题未注入 GuideLoop/FAQ 候选，因此单独合成复用回归才是换版行为证据 |
| 审查收紧旧别名审核守卫后的最终冻结 50 题复跑 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-16961e1-gWRNf1O9/qa-50-16961e1.json`（SHA-256 `8c79302ec34bf9ef6c06a2233a70c071c00360f1e0e489517489775e0a1c6cde`，运行源码 `16961e11946f42069f41777c2850cd4ff121fe51`）；stderr 同目录、`0700/0600`；相同输入/权重/协议，50 行 17 项计分均与 `7fae495` 相同；公开脱敏聚合 `results/qa-50-16961e1.json`。冻结数据没有旧别名，不能代替单独的旧版/撤回/审核状态回归 |
| GuideMatch 私有双标、原预测 | `/Users/yumir/.local/share/ruanjianbei-evidence/guidematch/pilot-v2.iKfaTgWv/` |
| 本次隔离复跑和 21 例两版打分、复用守卫重放 | `/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/competition-evidence.JTTA4h/`，含 `context-baseline.json`、`guidematch-baseline.json`、`evolution-baseline.json`、`scenarios-v1.json`、`scenarios-v2.json`、`guide-replay.json` |
| 旧失败与环境限定 | `docs/acceptance-audit/independent-evidence-index.md`、`backend/app/tests/subject_scope_experiment.md`；本地隐私目录内保留原始旧日志 |

`results/summary.json` 记录各原件 SHA-256；若更换本机输出，请重算并与哈希比对。旧检索为 Python 3.13.16、SQLite 3.53.4、Chroma 1.5.9，BGE-small-zh-v1.5 权重 SHA-256 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`，CPU。v1 计分使用 Python 3.12.9；v2 使用项目私有 venv Python 版本在逐例 JSON 的 metadata 中；均为 macOS arm64。原工作流的生成和视觉为替身，CASS 时钟与天气为合成；本轮**未新增付费服务调用**。

`results/qa-50-7fae495.json` 和 `results/qa-50-16961e1.json` 分别是换版回退首次修复与审查收紧后的**历史脱敏计数**及本地原件哈希；最新复跑见下方「跨属性证据试点」。`summary.json` 保留历史输入和早期复跑哈希。生成器为离线 stub；日志记录 CrossEncoder 无法本地加载，实际使用回退排序器。

## 复核指令（从本分支根目录执行）

前提：`backend/.venv` 可用且与项目依赖一致；先复制或指向**已有获授权、只读**本地模型和证据。切勿把绝对路径输出复制到公开结果目录。以下变量只指本地位置，不包含凭据：

```sh
ROOT_PRIVATE=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode
EVIDENCE="$ROOT_PRIVATE/competition-evidence.JTTA4h"
RC=/Users/yumir/RuanJianBei-competition-rc/eval/results/competition-rc-db06e2b-handoff/private-evidence/results
PILOT=/Users/yumir/.local/share/ruanjianbei-evidence/guidematch/pilot-v2.iKfaTgWv
PY=/Users/yumir/RuanJianBei/backend/.venv/bin/python
```

只读校验 v1 冻结规则与本地计分器单测：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 eval/scenario_rubric/verify_frozen.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s eval/scenario_rubric -p 'test_*.py' -v
```

用本机已执行 runner 的原始输出重算 v1/v2（v1 是七机制组，v2 是七任务组，不可相加成准确率）：

```sh
PYTHONDONTWRITEBYTECODE=1 "$PY" -B eval/scenario_rubric/score_existing.py \
  --retrieval "$RC/retrieval.json" --workflow "$RC/workflow.json" \
  --context "$EVIDENCE/context-baseline.json" --guidematch "$EVIDENCE/guidematch-baseline.json" \
  --evolution "$EVIDENCE/evolution-baseline.json" --output "$EVIDENCE/scenarios-v1.json"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -B eval/scenario_rubric/score_v2.py \
  --retrieval "$RC/retrieval.json" --workflow "$RC/workflow.json" \
  --context "$EVIDENCE/context-baseline.json" --guidematch "$EVIDENCE/guidematch-baseline.json" \
  --evolution "$EVIDENCE/evolution-baseline.json" --output "$EVIDENCE/scenarios-v2.json"
```

**注意：**这两个 scorer 只接受实测旧代码身份（`db06e2b` 的应用树必须与 `0ad5f67` 一致）和冻结 runner hash；不能把随后当前集成分支新跑的输出硬标作 RC。若要测修复后的**整体**生产应用，必须在新代码上重新执行各 runner、冻结新的版本化对比并另行报告。`score_v2.py` 中新输入执行当前分支函数、历史 RC 输出仍用旧源码；metadata 将两个身份分别记录。

GuideMatch 历史预测经现行守卫离线重放：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -B eval/scenario_rubric/guide_replay.py --archive "$PILOT" --output "$EVIDENCE/guide-replay.json"
```

在**当前集成源码**验证 FAQ/GuideLoop 拦截后是否调用检索，以及正常近义问法是否仍可复用（合成两组、替身 RAG，不能计作 23 对先导的真实检索成功）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_guidematch_actual_fallback.py -q
```

补充 **GuideLoop 日期冲突与 FAQ 询问目标冲突**的当前发布版本检索→SSE→内建 stub 兜底片段展示、各自近义问法复用，且对两组冲突问句各运行无 FAQ/GuideLoop 快路径的**合理普通 RAG 配对**（相同内存 SQLite、生产 GuidedSelectionResolver/RepositoryBackedRAGService/QAPipeline、同请求与同 stub；FAQ 候选选择器在完整系统测试里固定，GuideMatch 判定为预置过度复用的测试替身；无付费调用，非历史 23 对）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_guidematch_published_fallback.py -q
```

合成文章与逐个断言在测试源码；输出断言 `current-71`/`current-81`、来源顺序、兜底文本、命中路径及检索调用次数，并验证普通 RAG 与完整系统**两组均持平**。新增同文件第三组：旧 GuideLoop 引用 `old-91` 时已有 `current-91`，两臂检索及展示新版相同；重开案例、未复核或过期旧别名仍不得回退，新版发布不能绕过人工复核；条目撤回时没有来源、旧回答或新版回答，并独立断言直接 GuideLoop 守卫仍不可用。若同一别名有多个当前指针仍保守返回不可用。该组在窄范围修复前测试失败（完整系统未检索新版本）；修复只处理审核有效、未撤回且存在新版的旧复用引用。stub 只是陈列片段，不能按“正确的模型生成回答”打分；FAQ 候选检索能力未由本测试验证。冻结 50 题**另行复跑**，但无旧 GuideLoop 候选，不可据此验证换版回退；运行源码身份见上表。

知识缺失的新合成离线配对：同一内存 SQLite 两条已发布资料，同一生产主体解析、仓库检索、QAPipeline、离线 stub；普通 RAG 不启用 GuideLoop，完整管道启用 GuideLoop（无已审核匹配），不人为注入空检索。先核对可答对照，再核对两道无答案条件／比较属性缺失的来源和引用负结果；**不是冻结 v2 N01–N03，也没有执行真实第三方生成**：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_missing_knowledge_paired_offline.py -q
```

逐例合成输入、预期与两臂断言写在测试源码；聚合结果和负面含义见 `final-experiment-report.md`。此配对的旧/新 fixture 与 27+9+14 冻结题没有样本交叉计数；不能以测试通过宣称问答安全通过。

非冻结事实支持结构诊断（合成题、替身检索／生成，不修改上述 50 题输入或判据）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_evidence_support_contract_diagnostic.py -q
```

这组诊断**测试通过即证明当前缺口可重现，不是证据安全验收通过**；诊断内容及结构边界见 `backend/app/tests/evidence_gate_followup.md`。

离线结构化支持关系探针（2026-12-25；非冻结合成资料、手写需求和声明槽位；**不接入生产**）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_structured_support_probe.py -q
```

第五例刻意展示：只有逐字引句及版本绑定、没有独立事实审核时，虚构属性仍被接纳。通过该探针**不能**外推为问答安全改善；冻结 50 题不因这段离线代码改变。

非冻结人工声明审核记录及迁移验证（仅内部原语，**没有实际审核事实与生产问答门禁**）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_claim_review_contract.py -q
# 从 backend/ 目录，DATABASE_URL 须指向新建的本地临时 SQLite 文件；不可对正式库执行。
DATABASE_URL=sqlite:////path/to/private/new-review-check.sqlite \
  "$PY" -m alembic upgrade head
```

本地全新离线 SQLite 迁移已通过；审核结论本身仍由获授权审核员负责，接口与生产前门禁尚未接入。详细边界及下一条件见 `claim-review-contract.md`。

内部审核写入的**非冻结合成并发用例**（独立的一次性本地 PostgreSQL 数据库；切勿指向正式库。须先在 `backend/` 中以 `DATABASE_URL=postgresql+psycopg://.../guide_test_...` 执行 `alembic upgrade head`，再回到仓库根目录运行）：

```sh
GUIDE_TEST_POSTGRES_URL='postgresql+asyncpg://<local-user>@/guide_test_<disposable>?host=/tmp/' \
 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend \
 "$PY" -m pytest -p no:cacheprovider backend/app/tests/test_claim_review_writer_postgres.py -q
```

本次独立本地库 `guide_test_claim_24a1fa08cf` 经全量迁移至 `b4e6c819d250`，执行上述三项场景 **3 passed**。资料、审核人 ID 和密钥均为合成；该结果不是实际人工事实审核，也不改变冻结题统计。

前端来源展示的合成 SSE 回归：在 `frontend/` 安装已有项目依赖后，运行 `node --test tests/chat-stream.test.mjs`（定向）或 `npm test`（前端全部单测）。测试涵盖来源先于成功、错误、未完成或游客停止到达的行为；不是浏览器页面截图或真实生成的事实支持审核。

完整 27+9 题真实 BGE/Chroma + 内建 stub 问答复跑需要本地 CPU BGE 已安装、网络禁用；先阅读 `backend/app/tests/subject_scope_experiment.md` 的**实际**沙箱命令和旧失败声明；该脚本输出原题／文本，只能重定向到受限目录。历史原始与新补跑不能凭上面两个 scorer 的退出码推断安全验收，必须分别读四阶段结果。

当前分支额外使用**已安装 Chroma 的 RC 私有 venv**和已授权本地 BGE 权重，按照上文 `subject_scope_experiment.md` 的 `sandbox-exec '(deny network*)'` 模式执行 50 题 `subject_scope_acceptance.py`；第一次改用开发 venv 因缺少 `chromadb` 在出版前退出，随后用私有 venv 运行成功。输入三份冻结 fixture SHA-256 分别为 `31c89c9ab7dc5e2db428588d2e1176f46c3cdc14f658c0c5ec05716f137ec9cd`、`d44f95e91223ebffba9eacd28aa69bffd7fbaa509bb6c24e32fde6a3a92c1389`、`b48c5077ea64b82924570fb13f79f96ff51dd46786d38bebed97dc9211f51a4f`，权重 SHA-256 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`。`7fae495` 成功复跑使用 `env -i`、用户独占 `HOME/TMPDIR`、`OMP_NUM_THREADS=1`、`VECLIB_MAXIMUM_THREADS=1`、`TOKENIZERS_PARALLELISM=false`，私有解释器与已有模型位置见下；执行命令为：

```sh
PRIVATE=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-7fae495-0yGUojDD
PY=/Users/yumir/RuanJianBei-competition-rc/eval/results/competition-rc-rerun.muxmSfAd/deps/venv/bin/python
MODEL=/Users/yumir/RuanJianBei-competition-rc/eval/results/competition-rc-rerun.muxmSfAd/deps/bge-small-zh-v1.5
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env -i HOME="$PRIVATE/home" TMPDIR="$PRIVATE/tmp" LC_ALL=C PATH=/usr/bin:/bin \
  PYTHONPATH="$PWD:$PWD/backend" OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  TOKENIZERS_PARALLELISM=false "$PY" -B backend/app/tests/subject_scope_acceptance.py \
  --model-dir "$MODEL" > "$PRIVATE/qa-50-7fae495.json" \
  2> "$PRIVATE/qa-50-7fae495.stderr.txt"
```

`PRIVATE/home`、`PRIVATE/tmp` 需先按 `0700` 建立，不要覆盖已有原件；复跑时选新私有目录并重新计算哈希。该 JSON 是**当前源码的增量证据**，不替换 `results/summary.json` 里来源于旧源码的原始哈希或历史基线。

生成脱敏聚合（输出前请人工复核路径及哈希；输出只含分组计数）：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 eval/scenario_rubric/export_summary.py \
  --before "$ROOT_PRIVATE/rag-evidence-before.json" --after "$ROOT_PRIVATE/rag-evidence-after.json" \
  --qa "$ROOT_PRIVATE/rag-qa-acceptance-final.json" \
  --qa50 "$ROOT_PRIVATE/rag-qa-50-final.json" \
  --guide "$EVIDENCE/guide-replay.json" --v1 "$EVIDENCE/scenarios-v1.json" \
  --v2 "$EVIDENCE/scenarios-v2.json" --out docs/acceptance-audit/results
```

成功标准是**输出身份、分母及哈希匹配且负结果没有被隐藏**；不是全部断言通过即宣布真实生成或浏览器通过。数据本机目录已设置为用户独占；复跑后若输出权限宽松，请将**原件**限制为用户可读。公开仓库绝不包含模型权重、真实凭据、私有截图或逐题回答。

## 合成答辩演示与浏览器回放

运行源码、后端和浏览器脚本均为 `9e7c5baedba8f357e55bec4fadcd0b13b8db334a`。环境：macOS arm64、Python 3.13.16、Node 24.11.0、Vite 7.3.8、Playwright Core 1.65.1、Chrome 159.0.8154.113；使用内存 SQLite、生产仓库检索与内建 stub。真实执行 Chrome 游客端构建；聊天请求被截获并返回对应后端运行的 SSE 事件，不访问实际后端或模型供应商。

从仓库根目录执行（`$PY` 指向已安装项目依赖的 Python；前端须先安装锁文件中的项目依赖；已有 Chrome 时可用 `PLAYWRIGHT_EXECUTABLE_PATH` 指定其可执行文件）：

```sh
umask 077
OUT=$(mktemp -d "${TMPDIR:-/tmp}/claim-review-display.XXXXXXXX")
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m eval.competition_rc.claim_review_demo > "$OUT/claim-review-demo.json"
npm --prefix frontend run build:tourist
node frontend/tests/e2e/claim-review-demo.e2e.mjs "$OUT/claim-review-demo.json" "$OUT"
```

本次 Python 运行另用 `sandbox-exec -p '(version 1)(allow default)(deny network*)'` 禁网。预期 CLI 验证均通过，浏览器输出 8 行 `PASS`，普通 RAG 可见引用 `1/1/1/1`，展示臂 `1/0/0/1`（按演示顺序）。[公开 JSON](results/claim-review-demo.json) 只含计数、环境和原件哈希。

本地受限原件目录：`/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/claim-review-display.rQwAm6la/`。`claim-review-demo.json` 包含逐例阶段和捕获的 SSE，SHA-256 `9a091b6bdb43ca4e887c88086a67e7c1294275876d6375ede5c403b9e6a78fb2`。`*-review_demo.png` 是四个展示臂的文字记录截图，`*-source.png` 是点击引用后的资料面板，`claim-review-demo-aggregate.json` 是同次浏览器计数。原件和截图未随分支发布。

## 自然语言寄存点试点与冻结集复跑

运行源码为 `231a1c51fc05b915c88ff3b6d50f3db5d172562f`。试点是独立于冻结题的 15 组单因素配对；两臂使用生产构建入口、同一合成 SQLite 发布快照、仓库回退检索和内建 stub，仅试点臂配置指定景点的逐日寄存位置审核。FAQ、缓存、GuideLoop 另有实际命中的基线对照。阶段记录是门禁前实际检索、SSE 来源、生成入口、最终文本引用；该批没有页面测量。

从仓库根运行（`$PY` 为已安装项目依赖的 Python；本次使用 macOS arm64、Python 3.13.16）：

```sh
umask 077
OUT=$(mktemp -d "${TMPDIR:-/tmp}/locker-acceptance.XXXXXXXX")
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m eval.competition_rc.reviewed_locker_acceptance > "$OUT/paired.json" 2> "$OUT/paired.stderr.txt"
```

预期 15 组断言通过：已审核保留 3 组、未纳管对照 2 组相同、缺证拦截 5 组、澄清 5 组。预置向量索引落后，日志中的向量初始化信息是进入仓库回退的预期路径。公开 [JSON](results/reviewed-locker-acceptance.json)／[CSV](results/reviewed-locker-acceptance.csv) 为脱敏计数。受限原件：`/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/locker-231a1c5.OkEUQFtH/paired.json`，SHA-256 `bff3718410eb52260fc418d062b84f04561d58ba1dc149546a347578a9d5b8e9`。

冻结集按前文同一禁网 BGE/Chroma 命令在新目录复跑，沿用原权重、原 runner 和评分，保持默认 `REVIEWED_LOCKER_LOCATION_ENTRY_IDS=[]`，无合成审核数据注入。受限原件：`/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode/acceptance-231a1c5.vjkgNmy8/qa-50-231a1c5.json`，SHA-256 `553748373d7293ccc7c012b0a2521712419ea2f9af5542f5142e5694b4353e0d`。分组与 `16961e1` 完全相同，逐例仅 `done.total_ms` 波动；**12/14** 道无答案题错误引用，未通过验收。见 [公开聚合](results/qa-50-231a1c5.json)。初版 `1727d4d` 的 [14 组及冻结复跑聚合](https://github.com/yumir3297/ai-digital-human/tree/5259f6ce2361e61f02a6843384df209635e08697/docs/acceptance-audit/results) 保存在历史提交，两批样本不累加。

## 跨属性证据试点

实跑源码 `39a2284636a677dd9b5b753ba5efd0f4be0d732b`。沿用上一节的隔离环境、`$OUT`、`$PY` 并分别运行：

```sh
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m eval.competition_rc.reviewed_fact_acceptance > "$OUT/paired.json" 2> "$OUT/paired.stderr.txt"
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -m eval.competition_rc.reviewed_locker_acceptance > "$OUT/locker-regression.json" 2> "$OUT/locker-regression.stderr.txt"
```

预期跨属性 17 组：保留 5、非纳管持平 2、检索后拦截 3、澄清 7。寄存点另 15 组与前次结果字节相同。`$ROOT_PRIVATE/reviewed-facts-39a2284.xa8WKAIg/` 中 `paired.json` 的 SHA-256 是 `34e5a12b9a91842565a876adfdaa290acc2fb1129a86ad77126690012d29138e`，`locker-regression.json` 是 `bff3718410eb52260fc418d062b84f04561d58ba1dc149546a347578a9d5b8e9`。初版 14 组和开发期失败日志保留在本机 `reviewed-facts-06f1171.JsGhpxYC/`、`reviewed-facts-dev.*`，不计入正式分母。

继续沿用默认配置（两个审核名单均空）及前文冻结 50 题命令，`$ROOT_PRIVATE/acceptance-39a2284.tcVnByf2/qa-50-39a2284.json` 的 SHA-256 是 `6e02e065d270349a7f7d3331f2571835159eac1f543b5a396d5199e27799f8d2`。当前三个公开聚合：[跨属性 JSON](results/reviewed-fact-acceptance.json)／[CSV](results/reviewed-fact-acceptance.csv)、[冻结 50 题 JSON](results/qa-50-39a2284.json)。

## 七类场景补充对照

下列是原来缺失的适用对照或独立生产工作流；不改 v2 样本和判据。[脱敏聚合](results/scenario-follow-up.json) 记录运行源码、脚本指纹、环境与结果。除标注的历史原件外，均使用合成输入，无第三方生成调用。

**知识动态更新。** 从仓库根执行，`$PY` 使用已安装项目依赖的 RC 本地解释器；需要本地 PostgreSQL 17 和较短的路径（否则 Unix socket 路径超限）。本次用一次性 PostgreSQL（仅 Unix socket）、真实管理 API 和发布任务、受管 Chroma、测试嵌入器与内建生成替身：

```sh
umask 077
OUT=$(mktemp -d "$ROOT_PRIVATE/ku.XXXXXXXX")
sandbox-exec -p '(version 1)(allow default)(deny network-inbound (local ip "*:*"))(deny network-outbound (remote ip "*:*"))(deny network-bind (local ip "*:*"))' \
  env -i HOME="$OUT" PATH=/opt/homebrew/bin:/usr/bin:/bin LC_ALL=C \
  "$PY" -B -m eval.competition_rc.update_scenario_acceptance \
  --pg-bin /opt/homebrew/opt/postgresql@17/bin --output "$OUT/run.json" \
  > "$OUT/stdout.txt" 2> "$OUT/stderr.txt"
```

受限目录 `$ROOT_PRIVATE/ku.YS6dRclt/`：事前预期 `expected.txt`、正式实跑 `run-3.json`（SHA-256 `0beaa043ce232c4fa989162323b9d6aed8d788f21d80557ddce587fa0b3205b1`）、stdout/stderr 和两次未通过的运行。第一次因 socket 路径过长阻塞；第二次观察器拿仓库摘要比对向量摘要，随后按向量路径独有的标题和类别前缀修正观察器；未更改冻结输入或计分。正式运行 K01–K03 **3/3**，保留原始向量仍命中旧版本的观察。

**情境安全、个性化、多模态主体冲突。** 新运行器的生产函数来自 `06f1171`，V01/V02 读 `db06e2b` 的 RC ASGI、隔离 PostgreSQL SSE 原件；V03 使用固定目录和已知上游主体来源单测明确文字优先。用已有本机原档复跑（`$RC` 与 `$ROOT_PRIVATE` 见前文，原运行用 RC 重跑目录的依赖环境）：

```sh
umask 077
OUT=$(mktemp -d "$ROOT_PRIVATE/interaction-rerun.XXXXXXXX")
BASE="$ROOT_PRIVATE/interaction-scenarios.gTqZg3cp"
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -B -m eval.competition_rc.interaction_scenario_acceptance \
  --workflow "$RC/workflow.json" --protocol "$BASE/preregister.txt" --output "$OUT/replay.json"
```

受限原件：`$BASE/observations-final.json`；缺原档时保留三道视觉例并退出 `2`，证据 `missing-archive-check.json`（SHA-256 `aeeb7d445501018ffb246169ef7e59d4495c7164fb4377172cb343dc04476f1c`）。事前协议为 `preregister.txt`，指纹见聚合。检查的是生产动作、画像和检索范围，不测真实识别或生成效果。

**反馈演化。** 原 v2 F01–F03 的候选与发布门禁仍单独保留。新例使用真实问答入口和内存 SQLite，空目录触发无证据；检查问答日志、盲点归集、草案、审批和发布限制：

```sh
umask 077
OUT=$(mktemp -d "$ROOT_PRIVATE/feedback-rerun.XXXXXXXX")
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env PYTHONPATH=.:backend DATABASE_URL=sqlite+aiosqlite:///:memory: \
  "$PY" -B -m eval.competition_rc.feedback_scenario_acceptance --private-root "$OUT"
```

受限原件：`$ROOT_PRIVATE/feedback-acceptance.IYHpHolI/feedback-scenario-7itl0ehk/repeated-unknown.json`。预期 15 项断言通过、运行策略不变、发布数为 0。

## 通用语义筛选可行性试验

[事前协议](../../eval/competition_rc/semantic_support_protocol.md)和独立合成 16 题随分支公开。正式运行源码 `3e79c01`；事后编号诊断 `356adbf`。本机权重是 [Qwen 原发布方 GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) 的 Q4_0，运行时是 [llama.cpp b13708](https://github.com/ggml-org/llama.cpp/releases/tag/b13708) 的 macOS arm64 发布包。权重和二进制 SHA-256 见[聚合](results/semantic-support-feasibility.json)。实跑只允许 `localhost:19257`，没有第三方生成请求。终端从仓库根执行，`$PY` 为项目虚拟环境，`$BASE` 为已有运行时和权重的本机目录，`$OUT` 是新建 `0700` 私档：

```sh
umask 077
BASE="$ROOT_PRIVATE/support-local.6eA1LwmJ"
OUT=$(mktemp -d "$ROOT_PRIVATE/support-rerun.XXXXXXXX")
PROFILE='(version 1)(allow default)(deny network*)(allow network-bind (local ip "localhost:19257"))(allow network-inbound (local ip "localhost:19257"))(allow network-outbound (remote ip "localhost:19257"))'
sandbox-exec -p "$PROFILE" "$BASE/runtime/llama-b13708/llama-server" \
  --host 127.0.0.1 --port 19257 --model "$BASE/qwen2.5-0.5b-instruct-q4_0.gguf" \
  -c 2048 -np 1 -ngl 0 --threads 4 --no-webui > "$OUT/server.log" 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null' EXIT
# 运行器需在本地服务的 /health 返回 ok 后启动。
sandbox-exec -p "$PROFILE" env PYTHONPATH=.:backend "$PY" -B \
  -m eval.competition_rc.semantic_support_acceptance --port 19257 --output "$OUT/receipt.json"
```

首次运行预期退出 `2`，摘要为 `advance_to_frozen=false`；当前脚本默认的模型请求与首次相同。复核编号诊断时加 `--bound-indexes`，改用新输出文件；它不计作正式确认。`$BASE/receipt.json` 的 SHA-256 是 `f30aeaefe8ee1f0deab1f8108faf043ce554b3ecad2705a9f0664c10502c8aff`，`$BASE/bounded-diagnostic.json` 是 `d840d8c8c0e946d438b70281461e8a3b5753ddf065f345ccbe963ec963463a1a`。初次环境启动错误、进程日志和逐例结果保留在 `$BASE`。不更改原冻结 50 题，不用失败方案复跑；`qa-50-39a2284.json` 仍是生产问答路径的冻结集记录。

## 逐项原文支持可行性试验

正式运行源码 `8804ae920e7c1e772deb6671235d243d3750f1c7`。[协议](../../eval/competition_rc/quoted_support_protocol.md)、[独立合成 12 题](../../eval/competition_rc/quoted_support_fixture.json)及[脱敏汇总](results/quoted-support-feasibility.json)随分支公开。沿用上一节同一权重、运行时及沙箱准备命令；本轮换用逐项引句运行器，最大输出 256 tokens。服务 `/health` 成功后，在仓库根运行：

```sh
sandbox-exec -p "$PROFILE" env PYTHONPATH=.:backend "$PY" -B \
  -m eval.competition_rc.quoted_support_acceptance --port 19257 --output "$OUT/receipt.json"
```

预期退出 `2`，`eligible_for_manual_review=false`。本地受限原件 `$ROOT_PRIVATE/quoted-support.LACKPBge/receipt.json`，SHA-256 `f6b3f73fbecd4678efb0533bc9a22c75bcc6f0e1606b0292086d1a7b56dfb56a`；同目录有退出状态、模型服务及运行日志。自动指标中的 `unsupported_with_parseable_missing_item=2` 指结构合法、至少一项空引句。人工确认其中仅 1 例识别了正确的缺证项。未接入问答、未用此方案复跑冻结 50 题。

## 双关卡证据筛选可行性试验

正式运行源码 `283868cc3e3633aa7447420a0fcf864a75c2860a`。[协议](../../eval/competition_rc/two_gate_support_protocol.md)、[独立合成 12 题](../../eval/competition_rc/two_gate_support_fixture.json)及[脱敏汇总](results/two-gate-support-feasibility.json)见分支。沿用本地模型、权重和回环沙箱；模型服务 `/health` 成功后，从仓库根运行（`OUT` 为新建受限目录）：

```sh
sandbox-exec -p "$PROFILE" env PYTHONPATH=.:backend "$PY" -B \
  -m eval.competition_rc.two_gate_support_acceptance --port 19257 \
  --fixture-sha256 2c8711175ab9f774e282b54534866bf19736ecaafc8d7bcef3460a1fb640bb57 \
  --output "$OUT/receipt.json"
```

预期退出 `2`，`eligible_for_manual_review=false`。本地受限原件 `$ROOT_PRIVATE/two-gate-support.AWvPNl6D/receipt.json`，SHA-256 `f134455289fe9006beb6f628d01834a9e5e0af82a44798683c19a07234e4f458`；同目录保留标准输出、退出码、服务器日志。`gold_split_diagnostic` 用同批题的人工子问观察证据关，不计作完整双关通过。两个筛选臂各有四题判定出错；错误后的无来源不等于正确缺证。未改生产问答或原冻结题与评分。

## 本地逐组证据判定可行性试验

正式运行源码 `abf9a66902822766b442f192c48834c8fa3ea0b2`。[协议](../../eval/competition_rc/local_support_judge_protocol.md)、[独立夹具](../../eval/competition_rc/local_support_judge_fixture.json)与[脱敏汇总](results/local-support-judge-feasibility.json)见分支。沿用上文的运行时、回环沙箱与命令参数，把服务器 `--model` 指向 [Qwen2.5-1.5B-Instruct 原发布方 GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) 的 `qwen2.5-1.5b-instruct-q4_0.gguf`。权重和摘要均固定；下载是获取公开权重，判定只在本机完成。服务 `/health` 成功后，从仓库根运行：

```sh
sandbox-exec -p "$PROFILE" env PYTHONPATH=.:backend "$PY" -B \
  -m eval.competition_rc.local_support_judge_acceptance --port 19257 \
  --fixture-sha256 1e8c8f22328514fdbfd743aca60a3df7fd30d66f3bd8d0dac44302065716bfbd \
  --output "$OUT/receipt.json"
```

预期退出 `2`，`eligible_for_manual_review=false`。权重、私有逐例原件和日志同存 `$ROOT_PRIVATE/local-support-judge.q6lXKEqs/`；`receipt.json` SHA-256 `f2f5100de094483b33adcad024cc0da0af9ea5b9109c2a94e4fa4242477366e5`。自动门禁使用人工完整子问，未验证自动拆问，不改原评分或重跑冻结 50 题。

## 显式对象对齐与双句连证

正式运行源码 `56b366beaf410deb6becb88bb424530c0745b414`。[协议](../../eval/competition_rc/object_chain_protocol.md)、[独立夹具](../../eval/competition_rc/object_chain_fixture.json)与[脱敏汇总](results/object-chain-feasibility.json)同分支保存。无需模型或外部网络。用已安装项目依赖的 `$PY`，在仓库根运行：

```sh
umask 077
OUT=$(mktemp -d "$ROOT_PRIVATE/object-chain.XXXXXXXX")
sandbox-exec -p '(version 1)(allow default)(deny network*)' env PYTHONPATH=.:backend "$PY" -B \
  -m eval.competition_rc.object_chain_acceptance \
  --fixture-sha256 221fca136dc1eab61ba0def3b6c2ce1749b0edd78f0e131e9b966f915ed9f319 \
  --output "$OUT/receipt.json"
```

预期退出 `0`，`mechanism_passed=true`。本机原件 `$ROOT_PRIVATE/object-chain.51eyGbVZ/receipt.json`，SHA-256 `a6891271e9d957e29e76de7fa8bb629c339ffda0e136597edb5b87ff107b9251`。这个通过只用于已标注输入的匹配机制；`advance_to_frozen=false`，生产没有提供本探针所需的同类结构化输入，不拿冻结题金标补这些输入。

独立复核补测（源码 `fdcc0082b837390a85cd8a73f3a01e76a15db790`）：沿用上面命令和同一夹具，检查 SSE 实发 `evidence_id` 与替身引用的映射。新增 `PYTHONPATH=.:backend "$PY" -B -m unittest eval.competition_rc.test_object_chain_observation -v` 验证错键及两种歧义拒绝。原 12 题不含这两类冲突，新增的冲突检查在匹配器级别，不计入独立题分母。补测原件 `$ROOT_PRIVATE/object-chain-keys.stVwHoSJ/receipt.json`，SHA-256 `ab0766461923d29948758a8eb896c9e5c8ed5cf777f8b5769033d339a8410122`。未做浏览器交互。

## 已发布资料的原问入口

正式运行源码 `7e71e86a4292b352591d3bd09a93be3ee41404cb`。[协议](../../eval/competition_rc/published_support_protocol.md)、[独立 8 题夹具](../../eval/competition_rc/published_support_fixture.json)与[脱敏汇总](results/published-support-entry.json)同分支保存。在 macOS 的仓库根用已安装项目依赖的 `$PY` 运行；只连接进程内的真实 HTTP 路由，数据库、模型缓存目录和日志均在新建受限目录内：

```sh
umask 077
OUT=$(mktemp -d "$ROOT_PRIVATE/published-support.XXXXXXXX")
mkdir "$OUT/home" "$OUT/tmp"
env -i HOME="$OUT/home" TMPDIR="$OUT/tmp" PATH=/usr/bin:/bin \
  PYTHONPATH="$PWD:$PWD/backend" sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  "$PY" -B -m eval.competition_rc.published_support_acceptance \
  --fixture-sha256 2b90a561b77646bb3f12198472e31c8398fc9137763cd51b8bb89d401dd40d86 \
  --output "$OUT/receipt.json"
```

预期退出 `2`，`production_sample_passed=false`。本机原件 `$ROOT_PRIVATE/published-support.VGOBJGqw/receipt.json`，SHA-256 `7aef2fc9347cfdb7bf42235ddca6df542bbecb187eb8c28512388b7dd802af53`；同目录保留 SQLite、日志和退出码。发布服务使用确定性测试嵌入和内存向量写入替身；问答使用生产 SQL 仓库检索和内建生成替身。新关联审核在存储层有效，但未进入问答候选。未改动原冻结集或进入 50 题复跑。


## 关联公示修复复验

沿用[原问入口的隔离命令](#已发布资料的原问入口)和原协议。原 8 题（回归，运行源码 `557d08ec9c5cdd8cb63b89d548b5523cb6b1f021`）不额外传参数，预期退出 `0`。新建另一个 `$OUT`，使用源码 `aa8bc57c0395a1f11341ee1b310e21f967972338`，并将该命令的夹具参数替换为：

```sh
--fixture eval/competition_rc/published_support_confirmation.json \
--fixture-sha256 e81d55823c5370837fb21fb79bcad4c105eb389fca88227f13bc70a3570e71c3
```

独立确认预期退出 `2`：关联公示换版断言通过，但可答题只精确给引 2/4。第一次装载确认夹具时修订键和预置资料不符合星期审核契约，未执行任何问句；首次正式运行使用上述冻结的夹具哈希。适用范围与原探针相同：离线真实 HTTP 和 SQL 路径、生成替身、无实地部署或页面实测。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `published-support-fix.m0fbhBzh/regression/receipt.json` | `a8cbd430f6d988198c9abdd9c7b437cbc0614090c58e4a4c9d5b416b4d914550` |
| `published-support-confirmation.LT0hVvxO/receipt.json` | `1b39fa1ec3a3c30568315a70b56d69114b5fcad554739bd6ea492d550e5c9d62` |

[公开聚合](results/published-support-followup.json)核对了两臂实际发出的 SSE 引用键、来源条目与版本、替身输入以及引用。换版检查严格要求旧公示仍在检索候选，才把换版后的无引用计为已验证的审核失效；随后必须由重审后的新公示恢复引用。独立夹具未通过，冻结 50 题沿用原判分和原负结果。

## 受管问答边界复验

沿用[原问入口隔离命令](#已发布资料的原问入口)，每次新建 `$OUT`。前两批是已见问题的回归，使用 `f45803747de918cc9e0a2359137695894782f7d6` 及上一节的两份夹具和哈希，均预期退出 `0`。新寄存盲测使用 `b40dec94016a11e301ee13488297d53aa12f905f`，将夹具参数替换为：

```sh
--fixture eval/competition_rc/published_locker_blind.json \
--fixture-sha256 0c64055927a39f91ec13f6e5cb6c617db4ffa45fd7c89e00bc9f05fd99006f12
```

新盲测预期退出 `2`：审核臂 0/4 精确给引、缺证 0/4 错引用。三批寄存问句共 54 次 HTTP/SSE 观测，两批回归验证了初版给引、旧审核失效与重审恢复；新盲测未进入完整审核核验。另有 18 次电话诊断观测（`0bb29b243c916e90e8dcdbd5bdb95dbf91082536`，夹具 `published_support_blind.json`，哈希 `8f385ccf9d4cf3caa00cbca81e46fea36fa836892295b5702074611341e72626`，预期退出 `2`）；首次加载因字符串 ID 失败，修正为整数后执行。电话不属于寄存，夹具的寄存审核标记语义无效，该轮只作范围外观察。所有运行使用隔离 SQLite、生产发布服务与 SQL 问答回退、向量写入替身和内建生成替身。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `published-support-blind.c1lF5nEJ/1/receipt.json` | `31e5bfed9f7e5cba80f5902e6882044d09dd509886735cb9528231043b3dbf1e` |
| `published-support-blind.c1lF5nEJ/2/receipt.json` | `3e2ba5617dfb743044cea455b86296730e89b716ae552363296275d354167593` |
| `published-locker-blind.O1MrYfsR/receipt.json` | `34c9c289a0c0e89fcbfde216ce18707fe89369b48f9a5915f6937da3993ed0a8` |
| `published-support-blind-int.gCjHewjl/receipt.json` | `cd04f6c00f06a9a07ed9503bcd4e08f225b8aaf730536d79c1ec3ccbe55e531b` |

[脱敏聚合](results/published-support-boundary.json)按夹具分别给出计数。原 50 题的发布器只发布正文与景点范围关联，未配置审核事实；题、评分器和已有冻结集结果均未更改。

代码复核补丁 `24d778b47db272431ff965c3ee6b2b4e9b6683c2` 增加同名历史和非寄存地点问句的回归断言。用上面的三份寄存夹具、相同哈希和隔离命令复跑，退出码依次 `0 / 0 / 2`；摘要和换版判定不变。本地受限原件（相对 `$ROOT_PRIVATE`）：

| 私有原件 | SHA-256 |
| --- | --- |
| `reviewed-history-check.5KyQt071/1/receipt.json` | `fde1af0a9c6e0c563398f68de3571b550feac4ceca43e450d5227a1ee7d53b66` |
| `reviewed-history-check.5KyQt071/2/receipt.json` | `5f2e70b5872aef3b6d236c67f7435614863cb104845e290b4d7a7a2925894ab3` |
| `reviewed-history-check.5KyQt071/3/receipt.json` | `9daa0d630609411f09a5eb1664e42baf2b269e4ea0567f96892a50c1a487d89c` |

## 寄存原问分句验证

沿用[已发布资料的原问入口](#已发布资料的原问入口)命令，每次新建 `$OUT`，加 `--fixture eval/competition_rc/<夹具文件>` 并使用下表哈希。所有运行使用 SQLite、生产 HTTP 路由与发布服务、生产仓库回退、确定性嵌入、向量写入替身和内建生成替身。

| 夹具文件 | SHA-256 | 正式结果 |
| --- | --- | --- |
| `published_locker_blind_canonical.json` | `14b1a91a2f5afbb075e2cba9ac9c617ce7b8c4afa0b7568dced81cde558efa09` | `570da4b` 退出 `0`（修复旧编码的回归） |
| `published_locker_compositional_holdout.json` | `8a5af1e8112d6b95c4e2ed1d3a9e20a0f4220377235c3be9efffeb2c7ddbb55d` | `59f2b1e`、`570da4b` 均退出 `2`（首次确认、诊断后回归） |
| `published_locker_clause_holdout.json` | `6caa0654d8b8e6acb8787dae39bd66cf67ff22a291c6b9501928b224841d37df` | `da45fc5` 退出 `2`（最终独立确认） |

旧 `published_locker_blind.json` 不改。`59f2b1e` 版运行确认它的四个可答请求均能完成问句解析，但库中星期都是不匹配的中文键；该诊断不得按模型或取证准确率解读。新运行器会拒绝旧格式；需复现历史失败时使用当时的源码。逐例回执、出版 SQLite 和运行日志仅保存在 `$ROOT_PRIVATE`：

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-context-check.4ooanSHw/3/receipt.json` | `7a2fef31b2f7427f194a02a01bc927bb75b6e1bbf3a5e7a242fe844134056261` |
| `locker-context-check.4ooanSHw/4/receipt.json` | `178196c817f89a30f3b49d7c32462a939c7c158424939e32cea977ad83830855` |
| `locker-compose-final.ZIrdEXon/1/receipt.json` | `4a20b094ba511130845d04bb600708aade39968965d949fad18ab4c52ad3f069` |
| `locker-compose-final.ZIrdEXon/2/receipt.json` | `1ac8cc9b4e8231c2f957196b20d3a642d7b6286f0c9376d7afb1668aa11feb61` |
| `locker-clause-holdout.mpUsAsCt/receipt.json` | `9ce5dda8031d03fd38ead2ecef9d349049d2bd79c6449879f4cb303817823e64` |

[脱敏聚合](results/published-locker-clause-acceptance.json)保留源码、运行器及协议哈希。原 27+9+14 题、评分与已有结果无变更；最终独立确认未满足复跑门槛。

## 寄存主体与语境复核

在 `27353dec35f42f53233e9ae5c51e40782d89c44a` 用同一[隔离命令](#已发布资料的原问入口)，为每次运行新建 `$OUT`。新增夹具 `eval/competition_rc/published_locker_subject_holdout.json`，SHA-256 为 `2ab7678f4e70722e678482b48c2ad4e19ff3aee531499d53b74410ca9095a2eb`，预期退出 `2`。历史分句、组合、星期编码修正版及最初两批发布夹具沿用各自哈希，均预期退出 `0`，只计回归。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-subject-check.l3L9kGuJ/1/receipt.json` | `e5f58a8f7bec7d8377f8aae21484a2a5d5c8ed9f0adea53d484d7459a9cb0616` |
| `locker-subject-check.l3L9kGuJ/2/receipt.json` | `5d24c8c7d5e521b59f2e357d48a1205675f1fc4ed571ed33e1f55cddb8024aaa` |
| `locker-subject-check.l3L9kGuJ/3/receipt.json` | `d3655e9055ddb7128886d764975c976635b333b01f5d863311853cc3b5d95de7` |
| `locker-subject-check.l3L9kGuJ/4/receipt.json` | `a5dc13e2e5da6672820e52d630ab216e602ad661274e9a8fc8f719443b8f62f7` |
| `locker-subject-legacy.A1Bv0MOY/1/receipt.json` | `09f5a551b627ac34cf57f64ad86f991dd6e2cd9c3e61265ffa6e60fe223169e5` |
| `locker-subject-legacy.A1Bv0MOY/2/receipt.json` | `4112759b79d8de6595e77b1a8eb154c2d7247186fafd48098abf7ff33f6511bf` |

[脱敏聚合](results/published-locker-subject-acceptance.json)区分缺证澄清和来源／替身引用抑制。另对冻结夹具的 `documents` 与发布器做了只读检查：`z-locker` 和 `c-locker` 均没有按星期限定的寄物事实；未改动资料、题目、评分器或最新 50 题回执。

## 寄存意图与后置访问声明

沿用[已发布资料的原问入口](#已发布资料的原问入口)的隔离命令，每次使用新的 `$OUT`。在 `77190e7` 用上一节主体夹具和哈希复跑，预期退出 `0`。独立确认在 `2b673186159974653191a3132729908a147f1d82`，夹具参数为 `--fixture eval/competition_rc/published_locker_dialogue_holdout.json --fixture-sha256 a9a81da4c4acd6e2281b6df0dbb498e6ff431581ad2a6b6dfbe3999f7b93b0a7`，预期退出 `2`。两次合计 36 次 HTTP/SSE 观测；用实际发布库只读核对了关联公示的当前版本关系和两道完整解析缺证题的审核条件。运行使用 SQLite、生产 SQL 检索及发布服务、合成审核和生成替身；未验证真实生成或页面渲染。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-dialogue-regression.S96U3yFy/receipt.json` | `2473fa0e664188d87039a6d4cb0672799d8c4742e55a5514956724cee3fd9e3f` |
| `locker-dialogue-holdout.wG9LGH5X/receipt.json` | `4ef1427c82005f0bd3586cd46c97df88bbfb71d8ff80753d875fae63cb09bc63` |

[脱敏聚合](results/published-locker-dialogue-acceptance.json)区分候选存在、完整解析后的无证、澄清、生成输入及最终引用。原27+9+14题、评分器和既有结果均未更改。

独立复核发现后置访问声明可能把个人行程用于同行小组，或反过来。`f187eb149f5c3bc24f363dd08743f14530187739` 已处理两句明确用“我／我们”且不一致的情况；主体和审核契约等相关测试共 189 项通过。用上一节的主体夹具复跑，退出 `0`，审核臂仍为 4/4 精确给引、0/4 缺证错引，换版检查通过。私有原件为 `locker-dialogue-party.HyKfmRW1/receipt.json`，相对 `$ROOT_PRIVATE`，SHA-256 `c5cdf0299d8b9184dbad0eab34b7897b71025a32c8cd1211c42ab85c7fdfb2da`。这是复核修正和回归；独立确认的负结果及冻结验收结论不变。

## 寄存意图与星期补充复验

在 `09fa3414f92b66ca5c226276d758cba5e1616e05` 沿用[发布入口隔离命令](#已发布资料的原问入口)。新独立夹具参数为 `--fixture eval/competition_rc/published_locker_visit_holdout.json --fixture-sha256 6a5ae5512a8df0874bdcb846c91642942bc601e3ba02ea477fb4667a4fb6d5a2`，退出 `2`。前两批对话和主体夹具沿用各自哈希，分别退出 `0`，只计回归。三批均使用 SQLite、生产发布服务、HTTP 和仓库检索、合成审核及生成替身。新盲测两道漏例已从留存发布库副本直接核验当前审核原句；这一步的主体和星期用于事后诊断，没有传给原问入口。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-visit-check.VnhMeubN/1/receipt.json` | `63f0f0116ce0e2d1a5984482bd805d53911de773700799bdfa9b347b3e1b5b84` |
| `locker-visit-check.VnhMeubN/2/receipt.json` | `9c35bff15163fc69ebcb727bc42381368e877c18f3642d27036e9334e1c5fc7e` |
| `locker-visit-check.VnhMeubN/3/receipt.json` | `b8bf03d57e8a9991d7158cb83e06d8a8f3c95b7dfc6cb08e609397d6bdfcd58c` |

[脱敏聚合](results/published-locker-visit-acceptance.json)分别保留候选、SSE 来源、生成替身输入、最终引用和换版判定。冻结输入、评分器和最新回执无变更。

## 单景点寄存问句复验

沿用[发布入口隔离命令](#已发布资料的原问入口)。在 `04c10cc578b158b6c2623ca4a9e953042f402334` 用上一节的访问夹具和相同哈希复跑，退出 `0`。新独立夹具运行于 `0eedb6d5dbe6b7049e90bc708e51169301912277`，参数 `--fixture eval/competition_rc/published_locker_scope_holdout.json --fixture-sha256 b28f0ef81085d0c7936da8f3fc59591adcd559415427dff5904028af33ab7e3d`，退出 `2`。使用真实发布服务、HTTP/SSE 与 SQL 检索，隔离 SQLite、合成审核、向量及生成替身。发布库只读核对显示，两道明确缺证的请求已完成解析且取回候选，但当前审核表中没有相应星期的获审位置。剩余一道可答漏例已有当版审核原句，仍被问句解析拦下。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-scope-regression.je98B55q/receipt.json` | `7e23f4cea8cd9f282b270428f4985479bc1a60ba7b954d250ff0fb92b6219b37` |
| `locker-scope-holdout.SdFXFkV6/receipt.json` | `1cec76ec6842902b6f36f6738afd55b391c03457b62d08025aa957e5be0650b9` |

[脱敏聚合](results/published-locker-scope-acceptance.json)按候选、SSE 来源、生成输入和最终引用分开计数。冻结输入、评分器和既有回执无变更。

独立复核后，`d29c524fe0630c0c671c3b99de6ae5a4ece90175` 修复了两个条件边界：不把“请问下周六”的“下”删作客套语；访问条件和地点提问若明确使用不同的“我／我们”，先澄清。相关测试 189 项通过。用上面两份夹具及原哈希复跑，依次退出 `0 / 2`，指标及换版判定不变；均计回归。私有原件相对 `$ROOT_PRIVATE`：

| 私有原件 | SHA-256 |
| --- | --- |
| `locker-scope-review.wVHctsZo/1/receipt.json` | `29ae60c6d25f7cd4a49adcdcb495a6124d1f5b155a5a68dd6a1849df8001e8c5` |
| `locker-scope-review.wVHctsZo/2/receipt.json` | `c4a370e0a8cbf1d0be1250573e3c5aaccea3cb154c93d62e468e7cc1be5a7d8a` |

## 后置星期说明复验

沿用[发布入口隔离命令](#已发布资料的原问入口)。在 `638a08cad4739f99409bd0241ec7db742a3b7645` 用上一节单景点夹具及原哈希回归，退出 `0`。新独立夹具运行于 `2120d4bb899150d766b5a088f5452e1bfa898cf9`，参数 `--fixture eval/competition_rc/published_locker_weekday_holdout.json --fixture-sha256 a54916f1fd6af192cea91e32d4e886de1337a621435cf3708df40a7ea2bf00b0`，退出 `2`。两臂共用生产发布服务、HTTP/SSE 和 SQL 仓库检索；SQLite、知识与审核为隔离合成数据，向量写入和生成使用替身。对留存发布库副本调用生产取证函数，核实两道可答漏题都有当版获审原句（关联公示使用重审版）；这一步仅作诊断，使用的结构化条件没有传入原问，结果不计入入口成绩。

| 私有原件（相对 `$ROOT_PRIVATE`） | SHA-256 |
| --- | --- |
| `locker-weekday-regression.g8zr7aQ2/receipt.json` | `2959a075676273a5094f31fb194fe686089367b3386ddcb358d641a51c4a755d` |
| `locker-weekday-holdout.dmEdgjhX/receipt.json` | `f0365b933cbbb6eb0d323fb39b539fed1ec051c3e9370c6df8fd17b69a3aef84` |

[脱敏聚合](results/published-locker-weekday-acceptance.json)分别记录取回候选、澄清、SSE 来源、替身输入、引用与换版。冻结输入、评分器及既有回执保持不变。

## 行李寄存地点问法复验

沿用[发布入口隔离命令](#已发布资料的原问入口)。在 `c04908d40eef38c23c5fe1feea95cf999b1a6c07` 复跑上一节的星期夹具及原哈希，退出 `0`。私有原件（相对 `$ROOT_PRIVATE`）为 `locker-delivery-regression.oPOb5yq2/receipt.json`，SHA-256 `f50d7b13b80f373a31c49b38e2d4c873f48aa7d8dd69580767de83ec236c1810`。八个普通臂请求的解析、候选、来源、替身输入及输出、引用与首次盲测一致。

新独立夹具首次运行于 `8870a8f4ee841abeeba2a4d98fa1592fe57e2e99`，参数为 `--fixture eval/competition_rc/published_locker_delivery_holdout.json --fixture-sha256 6455fe12587dae1865eca30ea7d508b65e244834f77295099f5905bc3c62a7be`，退出 `0`。私有原件为 `locker-delivery-holdout.4g1uhlPe/receipt.json`，SHA-256 `ab5e14f887d7ee419cd17d1210f571f5e4fc3d1774ef6fc4a65ccbe3f7fe711a`。两批均使用生产发布服务、HTTP/SSE 和 SQL 仓库检索，以及隔离 SQLite、合成审核、向量写入和生成替身。独立批次有 2 道缺证原问取回候选后被审核拦截，另 2 道澄清；[脱敏聚合](results/published-locker-delivery-acceptance.json)保留分阶段计数和换版断言。

冻结资料供证复核仅使用 `eval/competition_rc/retrieval-fixture.json` 的 `documents`（20 篇，文件 SHA-256 `31c89c9ab7dc5e2db428588d2e1176f46c3cdc14f658c0c5ec05716f137ec9cd`）与 `retrieval.py` 的 `publish_corpus`。两篇寄物正文 `z-locker`、`c-locker` 均有寄物位置和尺寸限制，无星期事实；“请当天取走”是领取要求。原发布器只建立景区范围关联，未写审核事实。没有读取原问题或金标进行标注，无可独立审核的星期事实，冻结 50 题不复跑。

独立复核后在 `3ad84f5c9aa8aed245e3de7f293a029a92526266` 补齐“存放”的多景点历史澄清与普通访问前句的行动者一致性。两个反例在修复前的主体和事实解析测试中复现，修复后 189 项相关测试通过。沿用上面两份夹具和原哈希复跑，均退出 `0`；两臂逐例解析、候选、SSE 来源、替身输入和输出、引用均一致，换版检查全部通过。这两次只计回归。私有原件相对 `$ROOT_PRIVATE`：

| 私有原件 | SHA-256 |
| --- | --- |
| `locker-delivery-review.HcI3gc1a/1/receipt.json` | `7f7da9df433649bb345cb52745ac05e86e968c6e84067491651dec58fa1c65e7` |
| `locker-delivery-review.HcI3gc1a/2/receipt.json` | `2397ecd930fec04e3b13681b164ef7aef4326d65bb89a2404184ea904e75663b` |
