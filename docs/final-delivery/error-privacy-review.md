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

## 返修 `da708f6`：独立复验

**结论：暂不合入。** 在 `7a05674` 上逐笔叠加 `b3dc57a`、`da708f6`，以仅叠加 `b3dc57a` 为对照。初审的流前 Uvicorn 泄露、旧失败 job 的两个公开响应和发布后台日志路径已有实测改善，但流后日志与内部 item 仍未闭合，且原有业务提示测试失败。

### 三个阻断项

1. **Uvicorn / ASGI 流：流前通过，流后未通过。** 回环实际 `main:app`、默认 Uvicorn 日志配置：全局及 `/api/knowledge/` 的流前未知错误返回一次 500、固定文案和可在应用日志匹配的 `request_id`，Uvicorn 不再记录原始标记。实际 `/api/chat/stream` 以假 pipeline 在 `text` 后抛错：仍是一次 HTTP 200、`status → text → error`，恰好一个 `error`、无 `done`、响应无标记、Uvicorn 无该标记；**应用 logger 仍输出原始异常**（`backend/app/api/chat.py:494–501`）。成功流仍只有一个 `done`。另用普通 `StreamingResponse` 在首块后抛未知异常：两个版本均未二次提交 HTTP 500，但返修仍把原始标记写入 `uvicorn.error`。基线无 ASGI 终止 body，客户端读到不完整响应；返修先发送正常终止 body（客户端读完 200），再有 ASGI 错误日志，因此对没有应用终态的流可能把截断掩成正常结束。客户端主动中止实际聊天流时，两个版本均观察到 producer finally 与 session close，没有新增 500 或带标记错误日志；返修的 ASGI 包装仍尝试发送终止 body，不代表断开的客户端收到它。根因在 `backend/app/core/exceptions.py:40–59` 只围住 `call_next()`，不围住后续 body 迭代。建议用响应开始级别的 ASGI 流处理：流前可返回通用 500；已开始的业务流保持协议规定的终态并记脱敏事件，未处理流错误不要改成成功结束，也不得发送第二次响应头。
2. **旧任务：公开 GET / 幂等 POST 通过，内部 item 未通过。** 旧合成失败 job 的 GET 200 和幂等 POST 202 均只返回 `id/state/error`，错误已降级且状态未改；retry 202 清空错误。`PublicationItem` 未暴露于现有 HTTP 响应，但实际内部查询后对 item 做 JSON 编码仍含旧错误标记。`publication.py:809–840` 继续把 `AppError.message` 写给 job/item；探针用已知业务文案验证 item 保留，而 job 读取会被固定文本白名单降级。`publication.py:110–114,875–883` 在读取时改写 ORM 实例，有脏对象/后续自动 flush 风险；并发幂等回查 `:154–159` 没有同样的内部处理（公开 API 仍有 `_to_read` 兜底；并发回查未动态验证）。建议在稳定原因码上区分可公开文案，统一 job/item 受控写入及序列化，不靠读取时改 ORM 值或靠字符串白名单维护业务语义；旧值未知则降级，不读取真实历史值做验证。
3. **发布后台日志：通过。** 合成补偿双故障、心跳异常、worker 兜底和恢复 intent 故障均执行。返修的这些日志无标记、无 traceback，心跳仍按未知租约状态处理、失败 intent 仍待恢复，心跳/worker 的取消向外传播。补偿、心跳可凭 job ID 和异常类区分，恢复有 intent ID（无异常类型），worker 兜底有异常类（不一定包含 job ID）。未扩大结论到知识导入 worker。

### 中间件行为与测试

- `backend/main.py:196–204` 先注册 CORS 后注册异常 HTTP 中间件；异常中间件在外。允许源访问 `/health`、401 和 OPTIONS 时仍带正确 CORS；外层生成的 500 无 `Access-Control-Allow-Origin`，与 `b3dc57a` 相同，**不是本次新增回归**。跨域前端仍可能读不到 500 JSON 中的 ID；调整时应覆盖实际交付所需的跨域路径。401、404、409、422、显式业务 503 仍保持状态，未被转为通用 500；`rag_pending` 仍排队，并保留原有安全提示。
- 相同的 11 个定向测试文件：`7a05674 + b3dc57a` **112 通过**；加 `da708f6` 后 **112 通过、1 失败**，均一条依赖弃用警告。失败为 `test_only_rag_pending_is_deferred_other_errors_stay_failed`：预期 `rag_generation_conflict` 的业务提示，返修 `get_publication()` 降为内部错误。另用合成 worker 错误重放产品固定文案 `RAG publication superseded.`（`vector_store.py:696–702`），GET 同样丢失该提示；失败状态本身未变。生产安全配置默认值测试使用净环境，不注入覆盖默认值的测试 token。`git diff --check b3dc57a da708f6` 通过。
- 隔离说明：复用初审现有 venv、临时源码和 SQLite，默认 Uvicorn 仅监听回环；实际应用禁用 lifespan，provider 和依赖用 stub/fake，仅合成数据，无真实出站、配置或历史凭据。临时证据在初审所列 `v8-audit.fZJNZH/`：`*-retest-pytest.txt`、`*-retest-stream.txt`、`*-retest-workers.txt` 和 `da708f6-retest-jobs.txt`。合入前须补齐流后脱敏/终态和内部 item 安全输出，并让预期业务提示测试恢复通过。

## 返修 `493aaa0`：独立复验（集成基线 `0006b87`）

**结论：暂不合入。** 流前、实际聊天 SSE、普通流中断和发布后台日志的合成复验通过；**内部旧 item 仍可编码出原文，真实代码中两种已知 RAG 文案仍被降级**。这两项不是 pytest 全绿能覆盖的。

### HTTP、流、日志与取消

- 隔离归档 `0006b87`，按顺序叠加 `b3dc57a`、`da708f6`、`493aaa0`，以只叠加到 `da708f6` 的副本作对照。复用原 venv；实际 `main:app` 禁用 lifespan、清空继承环境，使用 SQLite/stub/fake 和合成错误。Uvicorn 0.35.0 使用默认日志格式和级别，分别强制 `h11`、`httptools`，只监听回环。另跑直接 ASGI 取消探针。未接真实配置、凭据、历史记录或业务服务。
- **流前通过：** 全局和实际知识 API 各只返回一个 500、固定 JSON、可匹配到应用日志的 `request_id`；Uvicorn 不含原异常。实际用户中间件顺序为 `_SafeUnexpectedErrorMiddleware → CORSMiddleware`，异常边界为纯 ASGI。健康、401、预检、显式业务 409 和正常 SSE 的允许源 CORS 保留；外层生成的 500 仍无 CORS 头，与前版一致，跨域 JS 仍可能读不到 ID。404/409/422/显式 503 的状态和所测显式业务响应未被改写。
- **实际聊天流通过：** 成功 `status → text → done`，失败 `status → text → error`，失败恰好一个 `error`、无 `done`、无第二次响应头、按约结束 HTTP 200。失败应用日志有 `stage=event_generation` 和异常类型，不含合成原文或 traceback；Uvicorn 也不含该原文。此结果限于所测路由故障；不是对所有 QA/provider 内部自记录异常的审计。
- **未知流后错误通过：** 两种协议的线缆抓取均只有一个 `HTTP/1.1 200 OK`，保留允许源 CORS、`Transfer-Encoding: chunked`。`da708f6` 响应 body 为 `6\r\nfirst\n\r\n0\r\n\r\n`，误发了零长终止块；`493aaa0` 只发送 `6\r\nfirst\n\r\n` 后断开，客户端读到 incomplete，未补 500 或伪造终态。服务日志仍有**替代** `RuntimeError` 的框架 traceback，但未见原异常标记、原异常链或探针故障源栈帧。`exceptions.py:46–60` 只区分是否开始，替代日志未保留原异常的安全类型、事件关联 ID，也不区分流中断和响应已完成；建议补安全的阶段/类型和关联信息，而非恢复原栈。
- **已完成响应的 background exception：** 两种协议实测各只有一个 200，`Content-Length: 11`，客户端完整收到 `{"ok":true}`。即便请求 `Connection: keep-alive`，服务也在故障后关闭连接：`da708f6` 和 `493aaa0` 一致。差异是返修以通用替代异常记录，未泄露原标记或原栈；记录文案仍叫 stream terminated，有定位歧义，但未吞掉异常或改写已完成响应。实际聊天客户端主动断开后 producer 和 session 回收，无新增 500；直接注入 `CancelledError` 至流前、流中、body 完成后三阶段，均以同一异常传播，未新增 ASGI 消息或应用日志。

### 发布项与剩余阻断

1. **内部旧 item 仍未脱敏。** 旧失败 job 的管理员 GET 200 和幂等 POST 202 均只返回 `id/state/error`，原文不可见；retry 202 清空错误。新任务的未知 `AppError` 已在写入层同时对 job/item 降级。可是用产品内部 `_load_job_items()` 读取同一旧合成行，再 JSON 编码 item，原标记仍在。证据位置：`backend/app/services/knowledge/publication.py:794–840`。这是已验证的内部输出，不等于存在公开 item API。建议对所有输出使用安全投影，不直接序列化旧 ORM 字段，再以合成存量 fixture 验收。
2. **已知 RAG 业务提示有回归。** `rag_pending` 仍排队、保留 `RAG publication incomplete; rebuild required.`，`RAG conflict`（现有用例的文案）也恢复通过。但以产品固定 `RAG publication superseded.`（`vector_store.py:696–702`）作为合成 worker 故障，以及在实际发布记录 intent 的 `publication_identity()` 路径复现 `RAG generation changed during write.`（`vector_store.py:471–478`），两者均从 `rag_generation_conflict` 变成 job/item 和 GET 的通用内部失败文案，状态仍是 `failed`。`publication.py:963–980` 继续以文案做白名单，而且 `:810` 已在写入时丢弃这些提示。建议按受控原因码映射安全、可操作的 RAG 提示，测试产品实际文案或稳定原因码，而不是只枚举 fixture 字面值。
3. **发布后台日志维持通过。** 补偿双故障、心跳、发布 worker、intent 恢复的合成日志无标记、无原 traceback；心跳仍按未知租约状态处理，intent 保持待恢复，心跳及 worker 取消均传播。结论不扩展到真实日志采集或其他子系统。

**pytest：** 相同 11 个定向测试文件，`0006b87 + … + da708f6` 为 **111 通过、2 失败**（RAG 提示断言，以及心跳续租时序用例；后者单独重跑通过）；叠加 `493aaa0` 为 **115 通过**（3 条依赖弃用警告）。`git diff --check da708f6 493aaa0` 通过。上述两个阻断均已独立动态确认。证据在初审同一 `v8-audit.fZJNZH/`：`0006b87-plus-*-pytest.txt`、两协议 `*-http.txt`/`*-keepalive.txt`、`493aaa0-retest493-jobs.txt`、`493aaa0-retest-workers.txt`、`493aaa0-retest493-cancel.txt`。
