# V7 双站浏览器 Smoke 独立评审

**最终合入结论（`8210c5d`）：没有发现阻断合入的问题。** 初审和首轮返修指出的 SSE 误通过均已关闭。两条 smoke 独立通过既有反例、正常流和尾部心跳复验。下方保留历史结果和最终复验；本结论限于代码和本地合成验证，不代替冻结后的真实双站复跑。

评审对象：`7a4ea866`（基线 `44bf26e`）。**有 1 个 smoke 验收 blocker；未发现新增产品运行时代码缺陷。** DOCX 测试在游客问答不可用时仍能报绿，不能作为「游客正常问答不暴露草稿」的合入凭据。P3 记录的成功运行不反驳这个断言缺口。

## 发现（按严重性）

1. **P2 · 合入 blocker · 已用本地桩确认：DOCX 的游客侧断言接受失败流。** `frontend/tests/e2e/docx-import-smoke.mjs:86–91` 只要求 HTTP 2xx 和响应体不含草稿 ID。将上游响应替换为 `200 text/event-stream`，仅返回 `status` 和 `error`、没有 `done`，脚本仍打印 PASS；换成 `200 text/html` 也一样。真实后端在流开始之后捕获异常时会发送 `error`，不再改变 HTTP 状态（`backend/app/api/chat.py:487–524`）。这是继承自基线的断言缺口，但本次把检查从直连 API 改到游客代理，错误上游或流内失败也能被误当作双站隔离通过。最小修复：检查 SSE 媒体类型和正常终止事件、拒绝 `error`，保留原草稿与可选编辑草稿的 ID 断言。
2. **P3 · 非 blocker · 已用本地桩确认：发布脚本可以跳过游客 CASS UI 仍打印 UI PASS。** `frontend/tests/e2e/knowledge-publish-tourist-smoke.mjs:88–101,113`：若初始 API 预检成功，而浏览器随后收到 `200`、含目标版本目录但 `enabled: false` 的不一致响应，UI 分支会被跳过。同一未改动后端在禁用时不返回 `catalog`（`backend/app/api/guide_context.py:26–30`），因此这不是正常单后端下已观察到的故障；它是 smoke 对分站响应不一致的漏检。建议把浏览器返回的 `available/enabled/catalog` 作为硬断言，再无条件检查景点选项。
3. **P3 · 非 blocker · 已确认断言范围，未观察到真实误报：普通 Q&A 未核对本次发布的版本。** `frontend/tests/e2e/knowledge-publish-tourist-smoke.mjs:106–113` 只找固定来源说明；复用合成库时，旧运行写入的条目有同一说明（`:37–43`），若只返回该旧来源，也能满足检查。游客目录 API 已核对本次版本 ID，但 Q&A 没有。普通检索的 `sources` 载荷已有 `revision_id`（`backend/app/services/qa/evidence_retrieval.py:28–37`），可比对本次版本，并将可见性断言限定在当前回答的参考资料内。脚本还依赖回复后自动打开「文字记录」；当前普通提问不主动打开它，主要由语音回退或错误触发（`frontend/src/views/tourist/ChatView.vue:1019–1068,1651–1664`）。这一点在 P3 stub 配置下已有通过记录，但换成正常语音路径时可能超时；建议测试显式打开记录，不把回退当成前置条件。

## 核对结果

- **真实双站边界：** 默认 admin `5174`、tourist `5173` 与分应用开发配置一致；两站代理都指向同一个后端，因此开发模式通过不等于网关隔离。生产 NGINX 映射允许游客 `GET /api/guide/bootstrap` 和 `POST /api/chat/stream`，管理端相同路径不放行；管理端允许登录、知识导入、草稿创建和发布轮询，游客映射不放行这些管理操作。发布脚本的管理员操作走 admin，发布前后目录检查与页面内同源请求都走 tourist；DOCX 导入走 admin，问答走 tourist。定位 smoke 仅把真实游客页面当 UI 宿主，定位和同源 API 是模拟的，不能证明真实 API 或设备 GPS。
- **CASS 预检无业务写入：** `frontend/tests/e2e/knowledge-publish-tourist-smoke.mjs:22–46` 先向游客站发 `GET /api/guide/bootstrap`；只有状态和目录判定通过才创建管理页、登录及写草稿。停用时路由直接返回，启用时目录走已发布版本 `SELECT`（`backend/app/services/itinerary/catalog.py:132–147`）。内存桩验证了禁用、404、启用但无目录三条失败路径只有一次游客 GET，随后关闭浏览器；未触及管理站或写请求。空数组可通过，符合空合成库首跑。
- **合成数据 guard：** 两个写入脚本都在启动浏览器前要求 `DEMO_SYNTHETIC_CONFIRM=1` 与管理员密码，DOCX 另要求文件路径。内存桩验证了 6 个缺项组合均不启动浏览器。它是人工确认，不验证目标地址、数据库或 DOCX 内容是否隔离；必须传已确认的本机合成站点与夹具，不能在真实业务环境运行。两个脚本会留下合成条目；DOCX 每轮需使用干净库或独立夹具，不能将未清理的重复导入当作稳定性复测（同内容可被导入逻辑跳过，`backend/app/services/knowledge/imports.py:392–402`）。
- **定位回归：** 新定位选择器对应具名 CASS 区域和独立的「定位：」状态行；先打开两层折叠，再检查地图启停、清除第一个 watch、重新监听及旧错误回调隔离。与 `frontend/src/views/tourist/MapView.vue:548–567` 和 `frontend/src/composables/useGeolocation.js:105–130` 的生命周期一致；此前断言保留。本轮未发现定位专项 blocker；现有 `100ms` 等待不是长延迟或其他视口覆盖。

## 实际检查与证据边界

- 三个 smoke 文件均通过 `node --check`（Node `v24.11.0`）；`git diff --check 44bf26e 7a4ea866` 通过。逐项对比原始断言，并追查前端路由、折叠菜单、定位生命周期、网关与后端目录、SSE 和 Q&A 来源字段。
- 对脚本原始控制流做了不启动浏览器、不联网的 Node 内存桩检查：6 个 guard 缺项组合、3 个 CASS 失败预检、2 种 DOCX 误报响应，以及发布脚本浏览器 `enabled` 真/假分支。桩只验证脚本行为，不等于运行了真实浏览器。
- P3 仓库证据：[`evidence/product-p3-browser-smokes.txt`](evidence/product-p3-browser-smokes.txt) 第 2–10 行记录本地 UTF-8 PostgreSQL、真实 API/worker、Vite `15146/18146` 与 NGINX `15147/18147` 三项通过，及 NGINX 管理端 bootstrap `404`、游客端 `200`；第 11–14 行记录禁用预检、补 `mime.types` 后通过及 vector fallback。该路径是已提交的运行摘要，不是原始日志、浏览器 trace 或 DB 差分；不能据此确认可选 DOCX 理解分支、真实定位、真实语音或向量主路径。
- 未读取真实业务配置或数据，未做外部调用，未重复完整 baseline E2E，未改动源文件或提交。冻结后建议在独立合成库复跑三项，保留游客 SSE 终态、发布 Q&A 的精确来源版本，以及 CASS 禁用前后的写入证据。

## 返修定位与最小离线复跑

**失败定位：** `7a4ea866:frontend/tests/e2e/docx-import-smoke.mjs:86–91` 的 DOCX 导入和草稿断言都通过后，游客问答仅检查 2xx 与响应体不含草稿 ID。错误响应恰好不会带草稿 ID，因而被当作隔离通过。下面固定从 V7 提交读取脚本；无需假设集成分支已包含 V7。

**现有 SSE 合约：** 响应媒体类型为 `text/event-stream`（`backend/app/api/chat.py:519–529`），事件按 `event: <类型>\ndata: <JSON>\n\n` 编码（`backend/app/services/qa/stream_events.py:16–18`）。正常终止示例（末尾有一空行）：

```text
event: done
data: {"chat_log_id": 1, "hit_level": "miss", "total_ms": 42, "degraded": false, "provider": "local", "completion": "complete"}

```

`done` 也可能带 `completion: "incomplete"`（`backend/app/services/qa/stream_terminal_policy.py:38`），不能仅凭 `done` 判正常完成。最小验收是校验媒体类型、拒绝 `error`、要求 `done` 的 `completion` 为 `complete`，然后再核对草稿 ID。`incomplete`、无终态且无 `error`、正常终态但含草稿 ID 均可作为返修补测，未计入下面已复现的两个反例。

**离线复跑：** 只用 Git 和 Node 内置模块。管理端路径返回最小合成夹具，仅替换游客问答响应，不启动浏览器、服务器，不读取凭据或写数据库。已在 V7 上复跑：`200 text/html` 和 `200 text/event-stream`（`status` → `error`，无 `done`）均打印原脚本 PASS。

```sh
set -o pipefail
repo=/Users/yumir/RuanJianBei-delivery-smoke
git -C "$repo" show 7a4ea866:frontend/tests/e2e/docx-import-smoke.mjs | node --input-type=module -e '
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const source = readFileSync(0, "utf8").replace(/^import .*;\n/gm, "");
const run = new vm.Script(`(async () => {\n${source}\n})()`);
const response = (code, body, mime = "application/json") => ({
  status: () => code, ok: () => code >= 200 && code < 300,
  json: async () => body, text: async () => typeof body === "string" ? body : JSON.stringify(body),
  headers: () => ({"content-type": mime}),
});
const entry = {id: 1, draft_revision_id: "fixture-revision", title: "合成导入景点",
  published_revision_id: null, content: "合成资料 示例字段 | 演示内容", source: "synthetic.docx"};
const ui = {fill: async () => {}, click: async () => {}, waitFor: async () => {},
  locator: () => ui, getByText: () => ui, getByRole: () => ui, first: () => ui,
  setInputFiles: async () => {}, innerText: async () => "草稿条目：1"};
for (const [label, broken] of [
  ["HTML", response(200, "<html>Not SSE</html>", "text/html")],
  ["SSE error", response(200, "event: status\ndata: {}\n\nevent: error\ndata: {}\n\n", "text/event-stream")],
]) {
  const logs = [];
  const page = {...ui, goto: async () => {}, waitForURL: async () => {},
    waitForResponse: async () => response(202, {id: "fixture-batch"}), request: {
      get: async (url) => url.includes("/knowledge-imports/")
        ? response(200, {jobs: [{state: "succeeded", knowledge_entry_ids: [1]}]}) : response(200, [entry]),
      post: async (url) => url.endsWith("/api/auth/login") ? response(200, {token: "fake"}) : broken,
    }};
  await run.runInNewContext({assert, chromium: {launch: async () => ({newPage: async () => page, close: async () => {}})},
    process: {env: {DEMO_SYNTHETIC_CONFIRM: "1", DEMO_ADMIN_PASSWORD: "fake", DEMO_DOCX_PATH: "synthetic.docx"}},
    console: {log: (message) => logs.push(message)}});
  assert.match(logs.at(-1), /visitor stream excludes its revision/);
  console.log(`REPRODUCED ${label}: broken tourist response printed PASS`);
}
'
```

该命令用最后的 PASS 断言证明旧版误报；验证返修时改为读取返修版本，并要求两个反例都拒绝通过。

## 返修头独立复验：`b357df7358d9bff26a3fb204af3ad7f13e19fe6e`

### 生产 completion 契约

- 生产 `POST /api/chat/stream` 走 `backend/app/api/chat.py:444–524`：先发 `status`，然后按顺序转发 `pipeline.stream_chat`，流内异常发 `error`，不会把已开始的 HTTP 200 改成失败状态。心跳是 `: keepalive\n\n` 注释，不是业务事件（`backend/app/services/qa/stream_events.py:284–298`）。因此可以允许终态附近的心跳，但不能允许业务事件在 `done` 之后出现。
- 快速路径在文本和 `followups` 后发 `done`，使用 `pipeline.py:706–725` 的默认 `completion: "complete"`（`fast_path_answer_factory.py:59–75`、`fast_path_answer_coordinator.py:59–64`）。生成路径也在文本和 `followups` 后发 `done`，但由终态策略显式传 `completion`（`stream_completion.py:114–128`、`stream_completion_effects.py:90–107`、`stream_terminal_policy.py:27–41`）。普通生成只有 `stop` 算正常；`length` 或无结束原因是 `incomplete`。完整证据回退可以同时带 `degraded: true` 和 `completion: "complete"`，不应误拒。
- 用 Python 标准库直接执行仓库中的终态策略、`_done_event` 函数 AST 和 `StreamEvent.to_sse()`，确认 `stop`、`length`、缺失结束原因、完整回退、无/有证据的中断六种映射及快路径默认值；未启动真实 ASGI 服务。这验证的是生产代码的终态字段和编码，不是完整 handler 集成运行。

### 发现（按严重性）

1. **P2 · 合入 blocker · 两条 smoke 均已离线复现：没有验证唯一、顺序正确的终态。** `frontend/tests/e2e/docx-import-smoke.mjs:5–26,114–117` 与 `frontend/tests/e2e/ocr-import-smoke.mjs:6–27,73–75` 只记录最后一个 `done` payload，并无条件丢掉最后一个未分帧片段。两条均放过：`done(complete) → done(complete)`；`done(incomplete) → done(complete)`；`done → text → followups`；`done → status → text`；合法 `done` 后紧接只有一个末尾换行的 `error` 帧。触发时会把乱序、重复或终态后截断当成正常完成，即使草稿 ID 断言本身仍有效。最小返修方向：将 `done` 作为唯一终态，终态之后允许空行和心跳注释，但拒绝业务帧以及残留的未闭合业务片段；单独断言终态 payload 的 `completion`。不要把 TCP 分块与完整 HTTP 响应中的 SSE 分帧混为一谈。
2. **P3 · 非 blocker · 两条均已离线复现：媒体类型正则接受错误后缀。** DOCX `:112` 和 OCR `:71` 用 `^text/event-stream\b`，合法 SSE 形状的正文即使标为 `text/event-stream+json` 也通过。应提取分号前的媒体类型并做不区分大小写的精确比较，继续接受 `; charset=utf-8`。

### 实际执行与覆盖

- 五个脚本（DOCX、OCR、提交自带的离线回归、定位、发布）通过 `node --check`；`git diff --check 44bf26e b357df7` 通过。执行 `node frontend/tests/e2e/docx-import-sse-assertion-regression.mjs` 通过。该自带用例只执行 DOCX 的响应断言，对 OCR 仅检查文本形状；所谓传输分块用例是把两个子串拼回原文，不是逐块传输验证。
- 另用 Node 内存桩分别从 **两份** smoke 提取并执行实际解析函数及游客响应断言。每条均接受 4 种正常流：生产形状 `status → text → done(complete)`、完整但降级的回退、CRLF/charset/结尾心跳、跨多个 `data:` 行的合法 JSON。每条均拒绝 10 种：非 2xx、原始 200 HTML、原始流内 `error`、无 `done` 截断、单个 `done(incomplete)`、缺 `completion`、坏 JSON、`done` 少帧尾空行、完整 `error` 跟在 `done` 后、原草稿 ID 泄露；DOCX 另独立拒绝编辑草稿 ID。两条各有上面列出的 6 种误通过（5 个终态/顺序问题及 1 个媒体类型问题）。
- 最小独立用例可沿用原离线响应桩：令 `ok = status + text + doneComplete`，再分别传入 `ok + doneComplete`、`status + text + doneIncomplete + doneComplete`、`status + doneComplete + text + followups`、`doneComplete + status + text`、`ok + error.slice(0, -1)`（`error` 原以 `\n\n` 结尾）、以及携带 `text/event-stream+json` 的 `ok`；均应拒绝，现版本均接受。保留 `ok + ': keepalive\n\n'` 作为通过对照。用相同桩分别执行 DOCX/OCR 的 `assert.ok(chat.ok())` 至 PASS 日志前的实际断言，而非只执行 DOCX helper。
- 未重跑完整浏览器/NGINX/PostgreSQL E2E，未读取业务配置、未联网、未改产品或 smoke 脚本。OCR 仍沿用直连 `127.0.0.1:8000`（`:69`），此复验覆盖其响应断言，不等于它验证了分站代理。初审的发布 UI/Q&A 非 blocker 项不在本次返修 diff 内。

## 最终候选独立复验：`8210c5df03cda10a56723a8bc42a8dec5021c010`

**合入结论：无 blocker。** 此前记录的重复终态、不完整终态被覆盖、业务帧乱序、终态后截断和媒体类型后缀误通过，在 DOCX 和 OCR 均已关闭。复验直接从此提交提取两份 smoke 的 `validateVisitorSSE` 及 HTTP/草稿断言，未用另一份实现代替测试对象。

| 离线检查 | DOCX / OCR 结果 |
| --- | --- |
| 正常流 | 各通过 7 项：常规完成、`followups` 在终态前、完整的降级回退、多行 `data:` JSON、CRLF + charset + 尾心跳、LF 尾心跳、大小写混合且含参数的合法媒体类型。 |
| 失败流 | 各拒绝 20 项：非 2xx、200 HTML、`error` 无终态、无 `done`、单独 `incomplete`、缺 `completion`、坏 JSON、终态帧缺空行、终态后完整 `error`、原草稿 ID 泄露、重复 `done`、`incomplete` 后 `complete`、坏终态后正常终态、终态后 `text/followups`、终态抢在 `status` 前、终态后截断的 `error`、终态后截断的 `text`、`text/event-stream+json`、`application/json`、缺媒体类型。DOCX 另独立拒绝编辑草稿 ID。 |
| 仓库自带回归和语法检查 | `node frontend/tests/e2e/docx-import-sse-assertion-regression.mjs`、五个 `node --check`、`git diff --check 44bf26e 8210c5d` 均通过。独立用例对两份真实断言分别执行，补足自带回归对 OCR 只做源码形状检查的限制。 |

**生产契约复核：** 最终候选相对首轮返修未改 `backend/app/api/chat.py` 或 `backend/app/services/qa`。再次用 Python 标准库执行实际终态策略、`_done_event` 与 `StreamEvent.to_sse()`，6 个策略输入及快路径默认值均通过。实现在 `status` 后转发业务事件、最后发 `done`；正常终态有 `completion: "complete"`，可合法携带 `degraded: true`；`incomplete` 不是正常完成。生产心跳实际写出 `: keepalive\n\n`，候选两条均接受它。解析器现在拒绝任何带数据的终态后业务帧，非空未闭合尾片段也会失败；媒体类型精确比对分号前的值（DOCX `:5–36,121–127`；OCR `:6–37,80–85`）。

**非 blocker 边缘（已用合成响应核对）：**

- **P3 · 可增强生产形状断言。** 单独一个 `done(complete)` 仍可通过，未要求生产 handler 必发的首个 `status`（两个解析器的终态判断处，DOCX `:27–35`、OCR `:28–36`）。如果未来要求 smoke 同时防止代理吞掉前序业务帧，可显式检查首个业务事件，而不是把完整终态等同于完整协议回放。本候选仍满足此次已经复现的终态/顺序回归。
- **P4 · 格式容错。** 正常 `done` 后仅追加 `: keepalive\n`（没有空行）会被视为未闭合尾片段，而不是丢弃该尾注释；当前生产心跳固定以双换行写出，不会触发。另一个边缘是只有 `event: error`、没有 `data:` 的空帧会被忽略；它不会被分派为业务 SSE 事件，生产异常路径也始终写 JSON `data:`，故不视为回归（DOCX `:9–23`；OCR `:10–24`）。

本轮仅本地合成验证；未访问业务配置/数据、未调用外网、未重新启动浏览器/NGINX/PostgreSQL，未改产品或 smoke 脚本、未提交。初审的发布 UI/Q&A 非 blocker 与 OCR 直连范围仍不变。
