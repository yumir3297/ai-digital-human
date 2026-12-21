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

## 返修 `3219bab`：独立复验（集成基线 `ca5211a`）

**结论：暂不合入。** 内部旧 item 的安全投影已生效，且读操作未改历史行；但三条发布 API 无必要地扩大了响应，两个 RAG 提示在 HTTP 输出层仍被丢弃，非失败态任务的历史 `error` 仍可能原样返回。

### 发布接口与最小披露

- `knowledge_publications.py:14–56`、`schemas/knowledge_workspace.py:112–124`：原 GET、创建/幂等 POST、retry 成功响应只有 `id/state/error`。候选保留这三个字段及原状态码，新增 `items[]`，逐条返回 item ID、知识条目 ID、修订 ID、状态和脱敏错误。实际 HTTP 检查三条入口仍要求管理员；未返回合成内容/标题、知识 metadata、幂等键、期望版本、租约或时间戳。它确实新增了整个历史批次的选稿 ID 关联（特别是 GET 返回调用方未提交过的选稿），不是内容泄露，也不是未授权访问；但对当前交付并无必要。前端 `PublicationStatus.vue:2–13,23` 只使用 job 状态和错误；`_load_job_items()` 的内部安全投影不依赖公开 `items`。建议恢复三条入口的原响应形状，把内部投影留在服务层；如需逐项管理能力，应另立接口需求和最小字段约定。
- `publication.py:856–875`：真实三条入口的对照 SQL 实测，候选均新增一次按 job ID 查询全部 items。无逐条 N+1；但 GET/幂等 POST 的查询从 1 次变成 2 次，单条合成 item 的 JSON 从 **117 → 292 B**，新建和 retry 从 **75 → 208 B**。retry 本次总语句数因少一次 ORM UPDATE 抵消额外 SELECT，不能据此认为读取是免费的。新增负担随批次大小线性增长（正常创建最多 100 项、未压测生产）；查询还在创建/重试提交之后执行，把额外的失败点放在已发生状态变化的响应路径上。job 与 item 是分开读取的，worker 并发时是否出现跨时点快照未动态验证。

### 历史数据、输出安全与业务文案

- **失败态历史记录通过。** 在隔离 SQLite 预置不同的 job/item 原文标记，用回环 `main:app` 调真实 GET 200、幂等 POST 202（故意提交不同选择，仍返回原 job 和原选稿）。两层输出均为固定通用文案。直接 SQL 再查，两条原始错误完全不变，无读时改写；同一旧 item 走内部 `_load_job_items()` 安全投影也无原文。真实 retry 202 保留原 ID/选稿，把目标 job/item 回到 `queued` 并按既有语义清空目标错误，其他旧行不变；再次 retry 为 409。新建仍 202，缺失为 404。这里未把 retry 的业务性清空误判为脱敏副作用。
- **非失败态残留（既有，阻断脱敏验收）。** 合成旧 `queued` job 顶层 `error` 含任意旧值时，真实 GET 和幂等 POST 仍逐字返回；该 job 的 item 错误本身已被投影脱敏，DB 原值也未改。`knowledge_publications.py:14–19` 只处理 `failed`，而 `queued` 本来就可带 RAG defer 的诊断字段。未假定真实数据库存在这类异常记录；建议对所有状态的输出同样执行安全投影，留住已知 queued 提示，不按状态信任旧字段。
- **RAG 映射只写对了一半。** `publication.py:84–106,877–878`：分别注入产品固定 `RAG publication superseded.`，以及从实际 worker 的 `publication_identity()` 路径抛 `RAG generation changed during write.`，两者均在 DB 的 job/item 中规范成 `RAG publication superseded.`。合并可表达索引代际冲突，但失去“写期间发生”的诊断信息；两条原文均无独立操作说明，管理页通用“重试发布”仍在。关键是随后 GET 的 job、items 及内部 item 投影都**再次降级成通用内部失败**：读路径没传 `error_code`，而无 code 的安全文案集合漏掉了规范文案。操作时无法由响应区分 RAG 冲突和未知失败。未知同码、不同文案的合成异常在 DB、内部投影和 HTTP 都安全降级；`rag_pending` 仍排队并保留明确 `rebuild required` 提示。建议确保规范化的已知提示能读写往返，在不放行未知同码原文的前提下保留操作建议，并用真实 GET 断言，而不是只测映射函数。

### 流、取消、日志与证据

- 在 `ca5211a` 上按序叠加 `b3dc57a → da708f6 → 493aaa0 → 3219bab`（`ca5211a` 相比 `0006b87` 无产品代码变化），独立执行相同 11 个定向测试文件：**117 通过**、3 条依赖弃用警告。`git diff --check 493aaa0 3219bab` 通过。
- 回环真实应用用 `h11`、`httptools` 重跑：流前 500 可用 `request_id` 关联安全日志，已知 HTTP 状态/CORS 表现与上一版一致（异常 500 无 CORS 头仍未变）；正常 SSE 单 `done`，流内业务失败单 `error`，普通流故障只收到已发 chunk 后断开，无二次 500 或假终止块。已完成后台异常仍保留完整响应，两个协议关闭连接并只记录替代异常；无原文/原栈。断连清理保持，直接 ASGI 三阶段取消原样传播。补偿、心跳、发布 worker、intent 恢复的独立合成日志无原文或原 traceback；未发现这些路径回归。
- 仅使用初审隔离 venv、临时 SQLite/归档、合成凭据、回环及 stub/fake，无真实出站或业务数据。临时证据同目录 `v8-audit.fZJNZH/`：`*-publication3219-wire.txt`（HTTP、SQL、行状态与三个映射对照）、`*-publication3219-wire-logs.txt`、`3219bab-*-stream.txt`、`3219bab-retest*.txt`、`3219bab-pytest.txt`。合入门槛：收回非必要的公开 items、覆盖非失败态旧错误、修复两条 RAG 提示端到端读写，并保留已有通过项。

## 返修 `c155425`：独立复验（集成基线 `016fa2b`）

**决定：V8 功能与脱敏验收通过；暂不原样合入。** 剩余阻断不是产品回归，而是实际集成基线有一条测试仍要求 500 返回原始异常。须在同一合入批次补上测试契约修正，再复跑，不应为通过旧断言恢复原文。核准的 V8 产品提交序列（完整叠加顺序）为 `b3dc57a → da708f6 → 493aaa0 → 3219bab → c155425`，不包含共同祖先 `44bf26e`，也不依赖其他候选。测试修正尚无提交，不能把这五笔本身记为已通过合入门槛。

### 发布接口与数据库

- 在 `016fa2b`（运行代码同 `0006b87`）归档上逐笔叠加，两套回环 `main:app` 对照；SQLite 合成旧 `queued/running/preparing/succeeded/failed`，job/item 各存不同任意标记。真实 GET 200、幂等 POST 202 保留原状态/ID、均只返回 `id/state/error`，原标记不直出；幂等重放换成另一输入也没有替换原选择。SQL 核对这两类读取没有改写旧 job/item。真实 retry 对失败项 202、回 `queued`、按原有语义清空目标错误、不改其他历史行，再次 retry 409；正常新建 202、缺失 404，三入口匿名仍 401。
- **没有 `items` 或附加读取。** 对照 SQL 序列完全相同：GET=1 条 SELECT、幂等 POST=1 条 SELECT、新建=7 条总语句、retry=4 条总语句；未增加 item SELECT，响应不含内部选稿 ID、版本、metadata 或输入。逐项脱敏只在内部投影。证据 `016fa2b{,-plus-c155425}` 对照文件名见下。
- 两条真实固定 RAG 文案通过写入、内部 item 投影、GET 读回分别保留：`RAG publication superseded.` 和 `RAG generation changed during write.`（后者在实际 worker 定案 intent 时由合成 `publication_identity()` 抛出）；均为 `failed`，不再合并。`rag_pending` 保持 `queued`，job 保留 `RAG publication incomplete; rebuild required.`，item 错误为空；未知 `rag_generation_conflict` 同码异文在写入、内部投影和 HTTP 均降级且不含标记。见 `publication.py:69–94,856–902` 和 `knowledge_publications.py:14–19`。

### Worker 投影、事务、恢复与流

- `publication.py:48–66,501–512,583–631,843–854`：唯一生产调用点是 `run_publication()`。查询仍按原 job ID 条件连接同一 `KnowledgeEntry/KnowledgeRevision`、按 `knowledge_entry_id` 排序；仅替换 tuple 第一项。worker 实际从 item 取 `id / knowledge_entry_id / revision_id / expected_lock_version`，四个值均逐字段复制，并在原读事务 rollback 前转成提交 tuple；chunk 构建只使用后两项 ORM 的 entry/revision，投影也保留 item `state` 和脱敏后的 `error`。未发现消费者写入 item ORM、依赖关系/懒加载或依赖其身份；`_build_chunks`/`_prepare` 的 `PublicationItem` 注解仍旧，属于非阻断类型债。
- claim 与 item `preparing` 仍一次事务；写前 rollback、租约与写锁、intent 先落库、提交时对租约/版本/条数的检查、job/item 状态与指针/epoch 的事务边界均未改。定向用例覆盖成功及批处理原子性、竞争、旧 owner、暂停重排、补偿、取消和续租。额外故障探针让写入及首次补偿均失败，再调用**实际** recovery 方法：pending intent 下次删除孤儿、变为 recovered，再调用返回 false，失败 job 保持 failed；日志无合成原文/原栈。恢复直接依赖 intent 和已提交 chunk，不依赖 item 投影；未运行真实 PostgreSQL/真实向量库。
- 重跑真实 `main:app` 的 `h11`、`httptools` 回环探针：流前 500 与日志 ID 关联；正常 SSE 单 `done`、业务流失败单 `error`，普通流中断没有假终止块或二次 500；响应后后台异常不改完整 body，只留替代异常；断流清理和直接 ASGI 三阶段取消保持。补偿、心跳、worker、intent 失败日志无原文或原 traceback。500 的 CORS 头仍与既有表现一致。

### 测试门槛与集成

- 12 个定向文件 **126 通过、1 失败**，3 条依赖弃用警告。失败是 `backend/app/tests/test_knowledge_index_admin.py:158` 的 `test_failed_commit_keeps_prior_pointer_but_blocks_uncertain_reads`：`016fa2b` 单测通过是因为它明确要求泄露 `simulated commit failure`，五笔叠加后实际为通用 HTTP 500 与 `request_id`。另用独立探针逐项执行该断言之后的业务检查：旧指针、旧集合/记录保留；不确定读仍 fail-closed；索引 `current=false`。建议只调整这一条响应断言，验证无原文且有错误码/请求 ID，保留所有状态断言，再跑整组。没有改动仓库测试。
- I8 在复验期间已进入集成（`f9f5ee4 → b5451ad`）；另在 `4421f5b` 归档上叠加同五笔 V8，发布、导入/OCR 和异常相关五个文件 **76 通过**，未发现共享 worker 文件冲突。这不是对 I8 的依赖，也不解除上述索引测试门槛。
- `git diff --check 44bf26e c155425` 通过。均使用原私有 venv、回环以及临时 SQLite/合成故障，无真实出站、业务数据或凭据。临时证据在 `v8-audit.fZJNZH/`：`016fa2b-runtime-c155425-wire.txt`、`016fa2b-plus-c155425-c155425-wire.txt`、`c155425-recovery*.txt`、`c155425-retest*.txt`、`c155425-pytest.txt`、`*-c155425-index-test.txt`、`c155425-index-invariants.txt`、`c155425-i8-pytest.txt`。

## 测试修正 `553998c`：合入门槛复验（集成基线 `6f62409`）

**决定：V8 六笔可按顺序合入 `6f62409`，上一轮唯一阻断已解除。** 顺序为 `b3dc57a → da708f6 → 493aaa0 → 3219bab → c155425 → 553998c`；在独立临时归档逐笔应用，未修改产品或仓库测试、未提交或推送。

- `553998c` 只修改 `backend/app/tests/test_knowledge_index_admin.py`。D1 用例 `test_failed_commit_keeps_prior_pointer_but_blocks_uncertain_reads` 仍要求 HTTP 500，新增检查合成 `simulated commit failure` 不出现在响应、`error=internal_server_error` 且 `request_id` 非空。其余断言逐行保留：原指针、只有原集合、原 `old` 记录；`store.count()` 在不确定时仍抛 `AppError`，索引状态仍为 `current=false`（修正后第 157–167 行）。不以放宽失败关闭行为换取脱敏。
- 在 `6f62409`（含 I2/I8）上叠加完整六笔，上一轮相同 12 个文件 **127 通过**（含 D1，3 条依赖弃用警告）。另跑 I2 动态演化、I8 导入/OCR/AI 理解及 D1，**51 通过**（含同一 D1，1 条依赖弃用警告）；两组数字不累加。共享 worker 的两边改动无须手工调解即可应用，所测兼容路径无回归；不据此推断生产 PostgreSQL 或浏览器全量结果。
- `git diff --check c155425 553998c` 和六笔总差异检查通过。使用原私有 venv、净环境、临时 SQLite 和合成数据（provider stub/MockTransport、回环），无真实配置或出站。证据在同一 `v8-audit.fZJNZH/` 的 `553998c-6f62409-v8-pytest.txt` 与 `553998c-6f62409-i2-i8-pytest.txt`。
