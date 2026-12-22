# Q2 自动化质量基线（392c853）

独立 detached worktree，macOS arm64；Python 3.13、pytest 8.4.1（首个 venv）、Node 24.11.0。清空环境、私有 HOME/TMPDIR、临时 SQLite、禁外网（重跑允许 localhost）；无真实凭据、已有数据库或索引，无依赖安装。没有进行浏览器、部署或真实 provider 验收。复用的两个 Python venv 和前端 node_modules 依赖不同于全新安装，结果不能证明完整依赖部署。

## 结果

- 前端 `npm test`：310 collected，310 passed，0 failed，0 skipped，exit 0。首次全禁网络 309 passed / 1 failed：`offline-build.test.mjs:45` 连接 localhost 被 sandbox 拒绝 EPERM；仅允许 localhost 重跑通过。日志 `evidence/quality-frontend{,-localhost}.log`。
- 后端首次全量：1364 个测试结果（1359 passed / 5 failed），另 64 个 skip 报告项，exit 1。4 个失败是复用 venv 缺 `docx`/`openpyxl`；`test_itinerary_worker_flow.py` 的独立 worker 调用本机合成服务被全禁网络影响，状态 `waiting_user` 而非 `ready`。日志 `evidence/quality-backend.log`。
- 后端第二次全量：1367 个测试结果（1364 passed / 3 failed），另 61 个 skip 报告项，47 warnings，exit 1。换用包含 DOCX/XLSX 的另一个 venv、放行 localhost 和 Node 后，上述五项均通过；新的三个失败为此 venv 缺 numpy（SenseVoice 测试错误信息）和 rank_bm25（两项 BM25 测试）。日志 `evidence/quality-backend-localhost.log`。
- 使用第一个包含 numpy/rank_bm25 的 venv 对上述三个失败及独立 worker 流程切片复验：11 passed、1 skipped（本地 SenseVoice 模型缺失），exit 0；日志 `evidence/quality-backend-targeted.log`。因此没有一次单一环境下的后端全量通过记录，不可把两次通过数相加或声称全量通过。

pytest 的 skip 摘要包含模块级跳过，不等同全部为收集到的测试用例；完整明细见日志。未提供一次性 PostgreSQL，相关并发、迁移和 W02 专项跳过；真实 Chroma 依赖及本地 SenseVoice 模型缺失，FFmpeg 因 PATH 未包含系统可选路径而跳过。SQLite 迁移、GuideLoop/GuideMatch/RAG、知识导入及权限拒绝等现有测试包含在全量中，但不代表真实服务、真实模型、PostgreSQL 并发或所有安全边界已验证。无新增测试；未观察到需要新增测试的已确认产品回归。

## 命令与环境

所有命令在隔离 worktree 对应 `backend/` 或 `frontend/` 下执行，日志由 `2>&1 | tee` 保存并使用 `set -o pipefail`。基本环境：`env -i PATH=/Users/yumir/dev/node/bin:/usr/bin:/bin:/usr/sbin:/sbin HOME=$PRIVATE/q2-home TMPDIR=$PRIVATE/q2-home PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DATABASE_URL=sqlite+aiosqlite:///$PRIVATE/q2-home/test-default.db`，其中 `$PRIVATE=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode`。后端首轮 PATH 未含 Node，首轮两套测试使用 `(version 1)(allow default)(deny network-outbound)`；重跑使用 `(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))`。

- 首轮后端：`sandbox-exec -p "$PROFILE" /Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest app/tests -q -rs -p no:cacheprovider`
- 第二轮后端：`sandbox-exec -p "$PROFILE" /Users/yumir/.codex/worktrees/competition-final-integration/RuanJianBei/backend/.venv/bin/python -m pytest app/tests -q -rs -p no:cacheprovider`
- 定向：同首轮 Python 和重跑配置，`-m pytest app/tests/test_asr_local_sensevoice.py app/tests/test_bm25_reranker.py app/tests/test_itinerary_worker_flow.py -q -rs -p no:cacheprovider`。
- 前端：`sandbox-exec -p "$PROFILE" npm test`。

后端与前端首次全量并行运行，第二轮后端与前端重跑亦有时间重叠。没有修改产品代码、推送或安装依赖。

## 集成快照 `e713283` 的全量回归

在同一提交的两个干净归档上单独执行。未复用任何运行库、索引、`dist` 或 `node_modules`；HOME 及数据目录均为私有临时目录，沙箱仅允许本机回环网络。

- 后端：已验证的 `q2-overlay-v2` 与只读解释器，私有 SQLite 和本地真实 Chroma。`python -m pytest app/tests -q -rs -p no:cacheprovider` 退出 0，**1383 passed，71 skipped，47 warnings**。跳过项包括 PostgreSQL 专项、W02 专项和缺失本地 SenseVoice。此前两次失败的全量结果已单独保留。[日志](evidence/quality-integration-e713283.log)
- 前端：同提交在独立目录使用 V5 缓存副本执行 `npm ci --offline --no-audit --no-fund --strict-peer-deps`、`npm test`、`npm run build`，均退出 0，**310 passed，0 failed，0 skipped**，游客和管理端双站构建成功，均有大 chunk 提示。此提交未合入展示素材限制，产物用于本机验证。[日志](evidence/quality-frontend-integration-e713283.log)

上述是同一集成快照的测试结果。合入后续功能时应在最终冻结 SHA 上再跑上述命令和真实双站流程。

## 供应商变更合入后：全量才触发的测试隔离问题

`0a6a6a3` 第一次全量后端 **9 failed、1440 passed、71 skipped、47 warnings**；相同供应商定向测试此前 129 项通过。单跑就绪用例成功，按 `test_faq_runtime_epoch.py`、`test_faq_runtime_health.py`、`test_startup_degraded.py`、`test_readiness_configuration.py` 的顺序执行时稳定复现同 9 项失败：测试进程遗留的 FAQ 失败标记使断言看到 `faq_reload_failed`。`0006b87` 仅让供应商就绪用例使用健康的、无关的 FAQ 依赖；生产就绪路由及真实 FAQ 降级测试不变。相同复现顺序改后 **57 passed**。[首次集成失败记录](evidence/quality-backend-0a6a6a3-failure.txt)

### `0006b87` 干净归档回归

[运行摘要](evidence/quality-0006b87.txt)：后端 **1449 通过、71 跳过、47 warnings**；前端 **310 通过**，双站构建、DOCX/OCR 流式断言和网关清单通过。两个分别迁移的 PostgreSQL 测试库执行 **53 项 PostgreSQL、34 项 Chroma** 专项，全部通过，集群已停止。另见同 SHA 的[实际 BGE 生命周期](knowledge-index-review.md#集成快照-0006b87-复跑)。这次仍是冻结前快照。前几次运行被外层超时终止，没有计为通过；系统休眠日志至少与其中两次中断重合，用 `caffeinate -di` 的完整运行退出 0。

在仓库根目录用现成 Python 测试环境、离线 npm 缓存和 PostgreSQL 17 执行：

```sh
/usr/bin/caffeinate -di sh docs/final-delivery/evidence/run-integration-regression.sh \
  0006b87 "$TEST_PYTHON" "$TEST_PYTHON_DEPS" "$OFFLINE_NPM_CACHE" \
  "$POSTGRES_BIN_DIR" "$PRIVATE_TEMP_ROOT"
```

路径变量均应指向本机的绝对路径；脚本创建新归档、缓存副本和数据库。最终复验把 `0006b87` 换为待验源码 SHA，并记录全部退出码和跳过原因。

### 后续同源快照

| 快照 | 后端全量 | 前端 | 专项 |
| --- | --- | --- | --- |
| [`b5451ad`](evidence/quality-b5451ad.txt)，合入导入隐私 | 1458 通过、71 跳过、47 warnings | 310 通过 | 双站构建、DOCX/OCR 流式断言及网关清单通过；PostgreSQL 53、Chroma 34 通过。 |
| [`6f62409`](evidence/quality-6f62409.txt)，再合入展示和演化预览 | 1466 通过、71 跳过、47 warnings | 312 通过 | 同项通过；另有同 SHA 的[网关浏览器](product-gateway-worker-acceptance.md#6f62409-同-sha-回归)、[静态切换](showcase-review.md#6f62409-集成复跑)和[实际索引](knowledge-index-review.md#6f62409-迁移与索引同-sha-复跑)。 |
| [`f30bb66`](evidence/quality-f30bb66.txt)，再合入发布和流式错误修复 | 1472 通过、71 跳过、49 warnings | 312 通过 | 双站构建、DOCX/OCR 流式断言和网关清单通过；PostgreSQL 53、Chroma 34 通过；[实际 BGE 同 SHA 复跑](knowledge-index-review.md#f30bb66-迁移与索引同-sha-复跑)。 |
| [`4a12b83`](evidence/quality-4a12b83.txt)，再合入百炼日志和展示界面修复 | 1499 通过、71 跳过、49 warnings | 315 通过 | 双站构建、DOCX/OCR 流式断言和网关清单通过；PostgreSQL 53、Chroma 34 通过。 |
| [`b6f6f87`](evidence/quality-b6f6f87.txt)，合入双站私有制品通知 | 1499 通过、71 跳过、49 warnings | 318 通过 | 双站构建、DOCX/OCR 流式断言和网关清单通过；PostgreSQL 53、Chroma 34 通过。同 SHA 另跑[实际发布](showcase-review.md#b6f6f87-集成复跑)、[已发布双站浏览器](product-gateway-worker-acceptance.md#b6f6f87-同-sha-已发布制品回归)和[真实 BGE](knowledge-index-review.md#b6f6f87-迁移与索引同-sha-复跑)。 |

使用同一复跑入口，分别替换 SHA。各轮均退出 0，临时数据库均已停止。全量的跳过项不以通过计；不同快照的计数不相加。
