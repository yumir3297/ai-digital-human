# V8｜异常响应与日志独立复验

**`b3dc57a` 未通过，暂不合入。** 客户端全局 500 响应和新发布任务的常规失败已使用通用信息；独立复验用合成标记确认三处 P1 原文输出，均需返修后复验。

| 路径 | 实测与影响 |
| --- | --- |
| `backend/app/core/exceptions.py`、`backend/main.py`、默认 Uvicorn stderr | 请求抛出未预期异常，客户端收到通用 500 和 `request_id`，应用日志只写 ID、异常类型；异常仍传到 Uvicorn。以进程内传输测试 `auto`、`h11` 和 `httptools`，三者的服务器日志都出现合成异常原文。 |
| `backend/app/api/knowledge_publications.py`、`backend/app/services/knowledge/publication.py` | 内存库写入模拟升级前的失败任务。未登录 GET 为 401；合成管理员 GET 为 200、同幂等键 POST 为 202，两者均包含存量 `error` 原文。重试会清空字段，但不能保护此前的读取。 |
| `backend/app/services/knowledge/publication.py` 的补偿路径 | 假向量存储写入后失败，随后补偿删除也失败，任务保存通用错误，应用日志却用 `%r` 输出补偿异常原文。心跳和 worker 的相邻 traceback 路径仅做了静态检查。 |

新任务的普通 `RuntimeError` 没有经 job、item、API 或常规失败日志带出标记；草稿未发布。受控 `AppError` 保留业务提示，`rag_pending` 仍进入 `queued`。前端离线工作流测试确认保留幂等键、恢复查询及成功后清理状态。进一步验收应保留可关联的 job/request ID 和受控阶段、错误码；不依赖记录原异常。

**发布范围之外仍有已复现缺口。** 知识导入的创建、详情和最近批次在 job 和 batch 层都可能返回错误原文；已用假存储的合成 `OSError` 复现。理解任务、供应商、流式错误及部署日志链没有通过这次验收。

`git diff --check 44bf26e b3dc57a` 通过，候选新增隐私测试 1 项通过。独立测试使用进程内传输、内存 SQLite、合成数据和替身；未运行正式生命周期、全量测试、真实 PostgreSQL 升级或容器日志采集。上述记录不涉及真实数据或真实凭据。

第二位复验者在 `7a05674` 上叠加候选做对照：定向用例基线 58 项通过、候选 59 项通过；实际回环 `main:app` 与合成数据同样确认上述三处原文输出。所测鉴权、预期业务状态、RAG 挂起、重试、租约和取消未观察到回归。返修 `da708f6` 已转独立复验；实施方仅运行静态检查，无 pytest 结果。
