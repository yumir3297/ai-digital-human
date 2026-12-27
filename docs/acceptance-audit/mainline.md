# 主线后端与实验结果对照

实测提交为 `6348d76f81e3240ca515bd1ceb7066dc31e6cb97`，基于 `d5a6cbf` 的管理端和运营服务，整合 `4fff119` 的问答实现与评测脚本。技术文档基线 `07bd8cd` 与实测提交的 `backend/` Git 树均为 `376f25a0e941164df99e7aea1d6c67ac93da362c`。后续文档整理移除了测试说明中的本机路径，因此目录哈希会变化。可在完整克隆中运行 `git diff 07bd8cd HEAD -- backend` 查看差异，或用 `git rev-parse 07bd8cd:backend` 核对原始基线。

## 代码入口和启用条件

| 实验名称 | 主线入口 | 运行条件 |
| --- | --- | --- |
| RAG、主体消歧与证据审核 | [检索](../../backend/app/services/rag/retriever.py)、[问答管道](../../backend/app/services/qa/pipeline.py)、[审核事实](../../backend/app/services/qa/reviewed_fact_evidence.py) | `REVIEWED_LOCKER_LOCATION_ENTRY_IDS` 和 `REVIEWED_ACTIVITY_FACT_ENTRY_IDS` 默认空。寄存和活动试点使用指定条目与当版审核记录。 |
| CASS 情境感知、视觉主体确认 | [情境策略](../../backend/app/services/guide_context/policy.py)、[视觉证据](../../backend/app/services/qa/vision_evidence.py) | 测试使用合成情境和已知主体输入，部分视觉用例读取历史工作流。 |
| GuideMatch 复用判定 | [复用判定](../../backend/app/services/qa/guidematch_gate.py) | 聊天入口仅在开发或测试环境启用 `GUIDEMATCH_ENABLED` 时加载指定模型。 |
| GuideLoop 审核与复用 | [匹配和发布](../../backend/app/services/guide_loop/) | 试点与游客入口分别受 `GUIDE_LOOP_PILOT_ENABLED`、`GUIDE_LOOP_VISITOR_ENABLED` 控制，聊天接入限开发或测试环境。 |
| DynEvo 检索研究预览 | [演化服务](../../backend/app/services/evolution/)、[问答接入](../../backend/app/api/chat.py) | 管理演示模式不记录演化样本。生成候选与发布策略是两个步骤。 |

数据库迁移 `82fd17bc9ae3` 汇合运营验证 `3ae56d2b790c` 与审核记录 `b4e6c819d250`。已在 SQLite 验证两条升级路径；部署步骤见[运行指南](../deployment/RUNTIME.md)。

## 本次复跑

- **冻结问答 50 题**：本地 BGE、Chroma、BM25 回退重排和替身生成。与 [39a2284 的记录](results/qa-50-39a2284.json)相比，输入、模型指纹、协议和汇总一致，去除 `total_ms` 后 50 行一致。14 道无答案题中仍有 12 道错引，未通过通用拒答验收。
- **已审核事实**：寄存 `weekday`、`delivery` 两份夹具各有 4/4 道可答题精确引用、0/4 道缺证题错引，换版检查各 5/5。活动属性 17 组中保留 5 组、拦截 3 组、澄清 7 组、未纳管对照 2 组。均为受控样本，不能外推至通用问答。
- **GuideMatch**：24 对中双标一致 23 对；重放历史预测，错误复用从 4 降至 0，保留 6 对正确复用，另有 5 对可复用但未复用。未重新运行模型推理。
- **交互与反馈**：情境安全、个性化、主体冲突各 3/3；其中两道视觉例使用 `db06e2b` 的工作流原件。反馈场景 15 项检查通过，未自动发布策略。

历史 432 次检索计时和 137 项 PostgreSQL 工作流检查属于 `db06e2b`。查阅[历史报告](final-experiment-report.md)和[复跑索引](rerun.md)时按各自运行提交引用。逐题原件保留在本机，以下为本次文件的 SHA-256：

| 原件 | SHA-256 |
| --- | --- |
| 冻结问答 50 题 | `92a2c4d591f82713ac3425f5e27fc6bed115d72897674b8aaae2da172157a98e` |
| 寄存 weekday | `bc4e642a0829b924861836a243c54ea31d4cbc56f64630df76f92385ad0b36b9` |
| 寄存 delivery | `1d518012af0e33debca1be6e1502940a9a692db95b816158c921ebdfd643a19a` |
