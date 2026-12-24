# 主体范围检索：隔离复验记录

## 原因与边界

基线 `0ad5f67a51426f30a73e8060e757990f10929401` 的 27 题合成集：20 篇发布资料，21 道可回答、6 道无答案。历史私有 `retrieval.json` 的 `production_append_subject` 在 12 道传入主体的题上均无证据（48/48 次），实际后端为 `fallback:subject_scope`。已只读核查历史包；本次未复制或提交私有原始证据。原 `retrieval.py` 只测检索，不测生成、引用核验或 HTTP。

根因是生产 `VectorBackedRAGService` 对主体关系使用仓库回退，而 `RepositoryBackedRAGService._fresh_search_entries` 在关系约束后仍要求**整句**规范化查询出现在标题、正文或别名中。口语问句与资料正文不完全相同，因此即使相关资料已发布、已关联，仍得到空结果。此次仅在主体关系范围上去掉整句包含条件，保留已发布版本/撤回/关系过滤；在限定候选中按项目已有中文单字/双字分词的重合度排序，避免按入库顺序截断。其他范围与无范围路径不变。

## 实际执行

从本 worktree 根运行原样 `eval/competition_rc/retrieval.py` 两次，**仅**中间修改 `backend/app/services/rag/retriever.py`，无付费调用或网络出站；本地 CPU BGE 模型权重 SHA-256 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`，依赖解释器 Python 3.13.16、SQLite 3.53.4、Chroma 1.5.9、SQLAlchemy 2.0.43、rank-bm25 0.2.2。本地出版使用临时 SQLite + Chroma；每题/臂预热 1 次、计时 4 次，27×4×4=432 个计时样本。复跑命令（`PY`、`MODEL` 必须指向**已安装的离线本地**解释器和权重，`OUT` 是私有目录；切换代码版本前后各跑一次；脚本不会验证给定数据的授权）：

```sh
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env -i HOME="$PRIVATE_HOME" TMPDIR="$PRIVATE_TMP" LC_ALL=C PATH=/usr/bin:/bin \
  PYTHONPATH="$PWD/backend" OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  TOKENIZERS_PARALLELISM=false "$PY" -B eval/competition_rc/retrieval.py \
  --model-dir "$MODEL" > "$OUT/retrieval.json" 2> "$OUT/retrieval.stderr.txt"
```

原始复跑 JSON 保存在本机权限受限临时目录 `rag-evidence-before.json` / `rag-evidence-after.json`，未纳入 Git；二者 `fixture_sha256=31c89c9ab7dc5e2db428588d2e1176f46c3cdc14f658c0c5ec05716f137ec9cd`，20 篇发布成功，两个进程均退出 0。`source_sha` 字段都为运行时 HEAD（基线），**不**代表第二次运行的文件未经修改；请用提交 diff 识别修改后的代码。数据及度量不作为游客效果或性能主张。

| 条件 | 修改前 R@5 / MRR@5 | 修改后 R@5 / MRR@5 | 修改后无答案题有证据 |
| --- | --- | --- | --- |
| 生产默认 | 1.000 / .913 | 1.000 / .913 | 6/6 |
| 仅调候选窗 5 | 1.000 / .921 | 1.000 / .921 | 6/6 |
| 全语料 BM25 | 1.000 / .913 | 1.000 / .913 | 6/6 |
| `append_subject`（改写 + 主体范围的组合） | .524 / .524 | .857 / .833 | 6/6（原为 4/6） |

限定的 12 道带主体题，原每题 0 条，修改后每题返回 5 条；7 道主体正确的可答题均命中；3 道故意提供错误主体的可答题 `c02/c03/c06` 仍全部漏检（不会突破边界检索另一主体）。两道带主体的无答案题 `n01/n05` 也返回各 5 条无关证据。因此修复的是**范围内的候选召回断路**，不是事实支持判断、自动拒答或安全无误的引用。其余 15 道未传主体的题、另三个检索臂的相关度与历史基线一致；每次真实测得的耗时可能波动，不作速度改善结论。

## 检索到生成与引用的单独验证

`test_subject_scoped_evidence.py` 用隔离 SQLite 实际走 `RepositoryBackedRAGService → retrieve_evidence → QAPipeline.stream_chat`，用产品自带 `llm_provider=stub`（无外部模型）生成引用标记 `[证据1]`，核对 `sources` 里的 `entry_id/revision_id` 和最终 `text/done`。测试包含错景区、旧版关系和撤回资料，证明未越过主体/发布状态过滤；它**不是** 27 题真实生成测试。真实 provider 的生成结果与关键句支持率未测。当前 `pipeline._ensure_inline_citations` 明确不自动补 citation；`prompt_builder.py` 只提示模型标注，无逐句支持性审查。LLM 若无依据地引用、或者 6 道无答案题在噪声资料上编造结论，此修复不会阻止；不能把 `sources` 非空当作答案正确。

定向验证：`pytest` 共 **89 passed**（上述新用例、已有知识关联、仓库检索、向量范围及 pipeline 测试），在拒绝网络出站的沙箱中执行。未测实地问法、真实供应商、浏览器或在线运行。涉及文档只在本分支的 `backend/app/tests/`，未修改公共评测或交付文档。
