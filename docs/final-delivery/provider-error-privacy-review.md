# I9｜百炼 ASR / TTS 诊断隐私独立验收

**首轮结论：`09f7745` 单独不合入。** ASR 返回给 API 的错误已收敛为固定文案或固定模板加 HTTP 状态码；TTS 适配器自身的日志清理通过。阻断项是独立的 `httpx` INFO 日志：应用启用 INFO 时，百炼的上游媒体 URL 和 HTTP 原因短语仍可进入日志，不符合 I9 的日志隐私要求。这是基线已有的路径，不是本提交新增的泄露。后续补丁复验通过，两笔分别合入 `d7c3aef`、`32da4c3`；适用范围及原 TTS P2 见下文。

## P1（阻断）｜HTTP 客户端仍输出完整请求 URL 和上游原因短语

- **证据：** `backend/main.py:191–194` 调用 `configure_logging()`；`backend/app/core/logging.py:6–10` 在未被宿主预配置时将根 logger 配为 INFO，没有为 `httpx` / `httpcore` 加专项限制。项目锁定的 HTTPX 0.28.1 在 `httpx/_client.py:1740–1747` 用独立 logger 记录请求方法、完整 URL、HTTP 版本、状态码及原因短语；`httpx/_models.py:619–626` 的原因短语可来自上游 HTTP/1.1 响应。记录发生在适配器的 `raise_for_status()` 和降级处理之前。
- **触发与影响：** ASR 将上游任务 ID 拼入轮询地址，并 GET 上游返回的 `transcription_url`（`backend/app/services/asr/bailian.py:114–126,135–147`）；native TTS GET 上游提供的 `audio_url`（`backend/app/services/tts/bailian.py:164–181`）。因此，只要这些请求收到 HTTP 响应且 INFO 日志被收集，成功和 HTTP 失败都可能将任务 ID、媒体路径及查询串写到日志；若 URL 带短期签名，日志读者可能获得签名有效期内的媒体访问能力。compatible TTS 不下载媒体，但其 HTTP 响应原因短语走同一条日志路径。该 INFO 记录本身不记录请求 JSON 或响应正文。`httpcore` 的 HTTP/1.1 DEBUG 跟踪还可包含响应头和原因短语；这不是默认 INFO 下的发现。以上依据项目配置和本机锁定依赖的源码，不假定真实百炼返回敏感原因短语、部署正在收集这些日志，或真实媒体 URL 含签名。
- **当前测试盲点：** `backend/app/tests/test_tts_bailian.py:86–111` 的合成下载故障在 GET 直接抛连接异常，没有产生可供客户端 INFO 记录的下载 HTTP 响应，也未将捕获级别设为 INFO，不能排除这条独立日志路径。
- **合入门槛：** 在部署生效的日志边界抑制这类原始客户端记录，或改为明确白名单的输出（固定 provider/阶段、数值 HTTP 状态），不要记录完整 URL、查询串、响应原因短语、头和异常原文；不要靠将全应用日志提到 WARNING 来丢掉既有安全的成功/降级信号。以项目实际 INFO 配置捕获应用 logger 和客户端 logger，覆盖 ASR 转写结果、native 音频下载及 compatible/native HTTP 失败，再确认无原始字段且状态诊断仍在。

## P2（既有行为）｜TTS 的部分 HTTP 200 无音频响应仍被归为成功

独立合成测试确认：native 的 JSON 缺少音频时返回空音频、时长 0、`bailian_unavailable`，且只写固定警告（`backend/app/services/tts/bailian.py:122–132`）。但 compatible 不区分 200 JSON 与音频，直接将正文编码为 `base64_audio`、标记 `bailian` 并写固定成功日志（`:60–73`）；compatible 和 native 的 200 空音频正文也仍标记 `bailian`（`:60–73,111–120`）。这些响应没有在所测日志里写入正文，但会把非音频当作播放结果；例如讲解 API 依赖 `base64_audio` 是否为空来标识 `tts_unavailable`（`backend/app/api/guide.py:178–199`），非空错误 JSON 会绕过该降级。基线已如此，不是日志修复引入的回归。建议单独补齐成功响应的音频形状/非空校验和固定降级；如果 I9 要求两种模式都识别所有 200 无音频响应，此项也应在合入前修复。未验证百炼实际会发送这些响应形状。

## 已通过的功能与隐私检查

| 范围 | 独立验收结果 |
| --- | --- |
| 真实 ASR `transcribe()`，仅上游 transport 替身 | 提交、轮询、结果下载 HTTP 错误只返回固定模板加数值状态；读超时/总超时、连接失败分别返回固定提示；任务 `FAILED` / `CANCELED` / `CANCELLED`、坏 JSON、缺任务 ID 只返回 `百炼 ASR 暂时不可用。`。专用模块日志不含所测合成正文或异常原文/类型。失败保留空文本、`0.0`、`unavailable`、须确认及耗时。正常轮询、结果读取、空转写保留 `bailian` / `heuristic`，有文本为 `0.78`、无文本为 `0.0`，均保留耗时与确认语义（`asr/bailian.py:37–70,179–219`）。 |
| ASR API 和重试 | 仅替换录音 URL 准备函数及上游 transport，使用合成内存 WAV 调实际路由；API 原样使用已安全化的 `ASRResult.error_message`（`backend/app/api/voice.py:122–141`）。首次上游失败返回 HTTP 200 的结构化降级；同键重试复用该安全结果、不再次提交；新键重新提交并成功。现有幂等协调器保护共享任务，取消等待者不等于取消共享上游作业（`backend/app/services/idempotency.py:39–61`）。 |
| 真实 TTS `synthesize()`，两种模式 | JSON/文本 HTTP 错误、合成异常、native 下载 HTTP 错误均保留空音频/零时长/`bailian_unavailable`，适配器 HTTP 日志只带状态码；在所测常规 HTTP 响应的 INFO 捕获中未见合成输入原文、错误正文、`code/message/request_id` 或异常栈。正常音频与时长语义保留，compatible 固定成功日志仍在；两种模式均能在失败后由调用方重新调用并成功，没有新增隐式重发。200 无音频的例外见 P2。 |
| 取消 | 通过实际 `Task.cancel()` 分别取消 ASR 提交、ASR 轮询、compatible TTS 合成、native TTS 合成、native 音频下载，均向外传播且没有被记为普通失败。这与 ASR 上游返回 `CANCELED` 后的安全降级不同；未验证供应商端远程作业取消。 |

## 证据与边界

- 在 `ca5211a` 上的独立 worktree，核对 HEAD `09f7745`，`git diff --check ca5211a..09f7745` 通过。定向 pytest 共 **82 通过、1 项主动排除**，一条 Starlette/AnyIO 依赖弃用警告。覆盖 ASR/TTS、voice API、ASR 确认、TTS factory、幂等、音频回放缓存和语音事件。排除的 ASR 成功测试虽使用替身，但写有公开样式录音地址；成功和结果下载改用 `.invalid` 合成替身另行验证。独立私有内存检查另覆盖 **14 个 ASR、1 组路由/重试、13 个 TTS、2 组 TTS 重试、5 个取消**场景。
- 复用现有依赖环境，清空继承的业务环境变量，测试进程由 macOS sandbox 禁止网络；仅用进程内 mock/ASGI transport、合成数据及 `.invalid` 占位 URL。不运行真实录音发布/读取端点、不调用百炼、不使用真实凭据、不验证实际部署日志采集或全量套件。客户端日志阻断项来自源码审阅，未构造泄露复现；外部依赖文档查询未成功，判断以本机安装且与项目锁定版本一致的源码为准。未修改候选代码、提交或推送。

## 返修复验｜`ad30852` + `09f7745` → `03ba040`

**结论：原 P1 在所测百炼 ASR / TTS 客户端日志边界通过，解除该项的离线合入阻断。** 此结论不覆盖原 P2 的音频响应校验，也不放行公开录音、供应商出站或生产部署。

| 检查项 | 独立复验证据 |
| --- | --- |
| ASR / TTS 原始 HTTP 诊断 | 在两种日志配置中各走 13 个适配器场景：ASR 提交、轮询、转写结果下载；native TTS 合成及音频下载；compatible TTS 合成。覆盖成功、各阶段 HTTP 失败、合成读错误及 native 无音频。探针只替换网络 I/O，保留 HTTPX 请求记录和 httpcore HTTP/1.1 的真实 trace 路径。应用和客户端日志均未出现合成 URL 路径、查询串、任务 ID、原因短语、响应头、正文、输入、认证占位值或异常原文；ASR 固定降级及数值 HTTP 状态、TTS 固定成功/降级信号仍在。 |
| 实际启动与重复配置 | 独立进程导入真实 `main:app`（`backend/main.py:191–194,250`，不启动 lifespan）。空根 logger 被 `configure_logging()` 配为 INFO，只有一个 handler；已有根 DEBUG handler 的宿主配置则保留不变。两种情况下，在进入私有 scope 前没有装专项 filter；进入后，六个发出记录的 logger 各只有一个相同的 filter 实例。多次进入 scope、重复创建应用及重复调用 `configure_logging()` 都没有累积 filter 或根 handler。给客户端 logger 单独挂 handler、关闭传播，结果仍一致。 |
| 并发、异常与取消 | 同一事件循环中，百炼请求阻塞期间，普通 sibling 请求仍有 HTTPX INFO；宿主 DEBUG 下也实见普通请求的 httpcore 连接及 HTTP/1.1 响应头 trace。各配置分别在 ASR 提交、轮询、结果下载和 TTS 两种合成及 native 下载阶段真实调用 `Task.cancel()`；取消向外传播，不写普通失败日志。同一 task 在捕获取消后发起普通请求仍可记录；另验 ASR 总超时、读异常及嵌套 scope 在异常后正确恢复。TTS 测试连接均已关闭。 |
| 实际 ASR 路由 | 通过进程内 ASGI transport 提交合成内存 WAV，只替换录音 URL 准备与出站 transport。HTTP 失败返回结构化安全结果；同键请求不重发，新键重新提交并成功。无幂等键的路由任务取消后，所持客户端关闭、容量租约可立即重新获取（`backend/app/api/voice.py:122–161`）；不表示已取消远端作业。 |

**范围和残余：** filter 由 `private_provider_http_logs()` 惰性安装在 `httpx`、`httpcore.connection`、`httpcore.http11`、`httpcore.http2`、`httpcore.proxy`、`httpcore.socks`，并非由 `configure_logging()` 安装。实例持续挂载，但只在当前 `ContextVar` 作用域内拒绝这些 logger 的记录；`finally` 重置，未改应用或客户端的日志级别（`backend/app/core/logging.py:8–39`；`asr/bailian.py:52–66`；`tts/bailian.py:36–47`）。它不是按域名过滤，也不会继承到未列出的子 logger；探针确认未列的父/子 logger 和应用日志不受抑制。作用域内派生任务可继承上下文，不适合把脱离作用域的后台任务当作普通并行请求；当前适配器请求路径没有这样派生任务。ASR 路由在 scope 退出后调用客户端 `aclose()`；所测 keep-alive 连接的 DEBUG 清理仅出现常规 `close` 事件，无原始字段。没有动态验证 HTTP/2、代理、SOCKS、第三方 trace 回调、宿主热重配或部署采集；前述三个可选分支只核对本机源码的 logger 名称和专项 filter。若更新依赖或传输配置，应重验发出记录的 logger 名称和采集边界；原 P2 的 compatible `200` 非音频及空音频语义未改。

**验证环境：** 从 `ad30852` 导出私有归档；两笔补丁依次通过 `git apply --check --whitespace=error-all` 并叠加。定向 pytest **95 通过**（一条既有 Starlette/AnyIO 弃用警告），含原 ASR/TTS、voice API、ASR 确认、TTS factory、幂等、语音事件和回放缓存测试，以及返修日志、预算防线测试。原 ASR 成功用例中的 `example.com` 占位地址只经过 `MockTransport`；独立探针全部使用 `.invalid` 和内存流。运行时清空业务环境变量、使用隔离 HOME，并由 macOS sandbox 拒绝全部网络，包括回环。证据来自项目锁定的 HTTPX 0.28.1 及本机解析的 httpcore 1.0.9；外部依赖文档查询不可用。未读取真实凭据或录音，未调用公网、未运行全量套件，未修改产品代码、提交或推送。
