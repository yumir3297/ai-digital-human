# 产品体验与浏览器验收记录

> **P2 更新**：下方 P1 的定位失败已定位为脚本没有展开两层辅助面板；临时副本补上真实点击后 mock 定位生命周期通过。P2 的真实本机服务结果和限制见文末，P1 记录保留当时证据。

基线 `392c853`；2026-12-21；macOS，Node 24.11.0，系统 Google Chrome 无头模式。工作区浏览器 MCP 不可用，使用项目现有 Playwright 脚本。该记录不是完整上线验收。

## 范围与安全边界

先阅读 `docs/DEVELOPMENT.md`、`docs/knowledge-workspace-operations.md` 和实际测试脚本。完整系统需要独立 PostgreSQL、后端 API、行程 worker、本地检索模型及配置的模型/语音服务；首次导入会迁移和写入目标数据库，知识发布、上传和索引重建还会写数据库、上传目录及 Chroma。理解候选可能将原文发送外部模型服务。此次没有连接数据库、后端、真实供应商或真实凭据，也没有导入、发布或修改真实业务数据。前端复制到独立临时目录后 `npm ci`、构建；浏览器静态测试服务器仅监听本机，离线测试使用随机端口，其余为 15145/18145。地图可能加载外部瓦片，离线专项的离线地图无在线瓦片请求。

## 结果与证据

| 层次 | 结果和边界 |
| --- | --- |
| 构建 | `npm run build` 成功，游客和管理端均构建；有大于 500 kB chunk 警告。不是浏览器验收。 |
| 自动化 | `npm test` 310/310 通过；主要是项目单元/组件与静态边界检查，不代表真实后端和供应商通过。 |
| 浏览器：离线 | `npm run test:offline-e2e` 16/16 通过；项目静态服务器 `/health` 为假成功、`/api/**` 为 404，断网由浏览器模拟。覆盖预缓存、离线地图缩放、求助、游戏、弱网横幅、恢复和 320×640、844×390、1440×900 布局断言，详见 [日志](evidence/product-offline-e2e.log)。并非真机断网或真实业务链路。 |
| 浏览器：管理端 | `admin-workbench-smoke.mjs` 以假登录 token、其余 API 503 运行；1440、736、390 宽的七个管理路由导航及无横向溢出断言通过，知识不可用时不误报空列表；[日志](evidence/product-admin-smoke.log)。没有真实认证、编辑、上传、发布和检索。 |
| 浏览器：定位 | `guide-location-smoke.mjs` 将地址改为隔离端口后失败：[日志](evidence/product-location-smoke.log)。首个 `.cass-state` 存在但隐藏，等待可见超时，未进入后续地图打开、模拟坐标和清理回调步骤；不能声称定位生命周期通过。是否为测试前置条件过时或 UI 回归尚未确定。脚本的定位和 API 均为 mock，本来也不验证真实权限。 |
| 视觉 | 实际查看了离线地图截图：未核验占位及不可用于救援导航的警示可见。原始截图留在私有工作区，未纳入交付记录；未作完整人工视觉审查、桌面真人交互或移动真机检查。 |

## 游客与评委路径、未接入项

1. `/tourist` 是数字人导览和提问主入口；`ChatView.vue`、`AvatarDisplay.vue`、`ThreeAvatar.vue` 负责界面及形象。离线脚本只断言游客页面有导览相关文本和无特定致命错误，**没有验证** VRM 实际呈现、动画、口型、语音、对话质量或 AI 响应。真实模型、TTS/ASR 和视觉能力需单独配置、授权后验收。
2. 主界面“实时地图”进入地图工具，`MapView.vue` 包含地图图层、景点、路线、演示客流及讲解入口。页面明确注明自动讲解采用演示坐标且仅在模拟定位触发；真实定位下须选景点手动讲解。地图底图来自外部服务；本次未验证外部瓦片、天气、路线或真实对话联动。
3. 点击“开启讲解设置”涉及定位；`useGeolocation.js` 对拒绝或不可用采用模拟位置并提示，对越界、低精度不触发讲解。以上为源码行为，真实设备授权弹窗、拒绝/恢复权限、位置信息准确性及清理未验证。
4. 离线地图目前是 `frontend/public/offline/map/placeholder-scenic-map.svg` 未核验占位，不含已核验设施；`frontend/public/offline/help/contacts.json` 联系方式也未核验，不能作为官方救援信息。测试确认未核验时不显示拨号按钮，但不证明号码准确或能联系救援。现场标识和工作人员优先。
5. 管理端 `/admin/knowledge` 提供知识资产、导入、草稿和发布相关入口；`KnowledgeManage.vue`、`components/knowledge/ImportBatchPanel.vue`、`PublicationStatus.vue` 是主要检查点。当前仅验证模拟故障界面；完整链路还需独立数据库及检索索引，验证导入、冲突、审核、发布、游客引用与失败恢复。

## 消障优先级与验收条件

1. **P0 信息安全与演示口径**：在使用场景中明确未核验地图与电话、演示客流及模拟定位，禁止宣传为真实救援导航。涉及 `frontend/public/offline/map/`、`frontend/public/offline/help/contacts.json`、`frontend/src/views/tourist/MapView.vue`；只有景区授权、核验来源与更新机制齐全后才替换占位并重新验收，不自行猜测号码或坐标。
2. **P1 定位测试阻塞**：检查 `frontend/tests/e2e/guide-location-smoke.mjs` 对 `.cass-state` 可见性的前置假设，以及 `frontend/src/components/guide/GuideContextStatus.vue`、`frontend/src/views/tourist/ChatView.vue` 的显示条件；先确认是否须展开面板，再修测试或界面。验收要求 mock 权限授予、拒绝、不可用、精度不足、越界、关闭/重开及旧回调隔离均通过；另在独立设备真实授权测试，不能把模拟坐标当实测。
3. **P1 完整主链路**：在隔离演示环境用合成资料、独立账号及经授权供应商，验证数字人加载/失败提示、发送问题和引用、地图选点讲解、语音停止及移动端适配；检查 `ChatView.vue`、`MapView.vue`、`ThreeAvatar.vue` 和对应 API。验收需浏览器录屏/日志与真实供应商实际响应，失败时有明确降级；不要把 mock 成功当供应商验收。
4. **P1 知识闭环**：隔离库、上传及 Chroma 目录中验证登录、导入合成资料、冲突审核、草稿发布、游客检索引用和失败恢复；检查 `KnowledgeManage.vue`、知识组件及 `backend/app/tests/test_knowledge_workspace_e2e.py`。验收需确认未发布草稿不可被游客检索、发布结果与引用一致，失败保留既有发布版本。
5. **P2 性能和视觉**：构建 chunk 警告需按实际设备测首屏和模型加载再决定优化；对游客主界面和管理工作台做桌面/移动视口与真机的可读性、滚动、触控和截图复核，不以构建通过代替。

## 复验步骤

在干净隔离目录复制 `frontend/`（不要复制真实 `.env`），执行 `npm ci`、`npm run build`、`npm test`。设 `PLAYWRIGHT_EXECUTABLE_PATH` 指向本机 Chrome，设 `OFFLINE_EVIDENCE_DIR` 指向隔离目录后执行 `npm run test:offline-e2e`。项目测试服务器默认随机端口，截图写入指定目录。若依赖安装需要网络，它只下载依赖，不应连接业务数据库。

管理端模拟验收可在复制目录以 `scripts/offline-test-server.mjs` 的 `startStaticServer` 将 `dist/admin` 仅绑定本机空闲端口，再设置 `DEMO_SYNTHETIC_CONFIRM=1 DEMO_ADMIN_PASSWORD=synthetic DEMO_MOCK_API=1 DEMO_ADMIN_URL=http://127.0.0.1:<端口>`，运行 `node tests/e2e/admin-workbench-smoke.mjs`；结束后只停止自己启动的服务。定位脚本写死 5173，须仅在临时副本将地址改为自己的游客静态服务器端口后运行；当前预期会遇到上述隐藏元素超时。完整后端复验另依 `docs/DEVELOPMENT.md` 建全新独立数据库、模型缓存和文件目录，不复用历史数据；确认外部服务成本和数据流后才启用供应商。

## P2：本机真实应用与隔离数据库（2026-12-21）

**结果：合成数据的发布到游客页面/问答来源闭环通过，但采用开发用合成 embedding 和 stub 业务 provider，且问答实际发生了检索降级；不代表真实 AI、真实向量检索质量或生产就绪。** DOCX 浏览器导入到未发布草稿通过。真实数据库、API、知识后台任务和两个 Vue 站点均参与；业务供应商没有调用。

### 环境与隔离

独立临时副本、新建 PostgreSQL 17.11 UTF-8 集群和空库（127.0.0.1:15445），Python 3.13.16 使用指定只读 venv；在私有目录安装 `chromadb==1.5.9` 及其依赖，没有更改 venv 或后来提供的 Q3 overlay。Context7 查询因配额耗尽不可用；本次使用仓库既有接口与脚本，不声称已核验外部新版文档。`env -i` 设置私有 HOME、上传/索引/配置默认相对路径均落在临时副本；未加载用户环境文件。禁止模型网络下载（`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`），没有使用真实密钥、业务 provider 或真实数据。

配置 `EMBEDDING_MODEL_NAME=simple-dev-embedder`：这是仓库内开发专用确定性合成向量，**不是 BGE**。虽然发现 BGE-small 缓存，所给 venv 缺少 `sentence-transformers`，没有下载大型依赖/模型；CrossEncoder 及 BM25 依赖均缺失，后端日志显示降级为稳定向量顺序。LLM、视觉、ASR、TTS 使用 stub；天气未配置。独立行程 worker 曾启动并持续运行，但未提交行程任务，因此其任务处理能力未验证；知识导入/发布 worker 是 API lifespan 启动的真实后台任务。

首次 `initdb --no-locale` 得 SQL_ASCII，迁移启动报服务端版本为 bytes 的类型错误；重新初始化 UTF-8 后迁移及启动成功。API 18045、游客 15145、管理 18145 均仅绑定回环；前端副本仅改代理地址，原项目代码未修改。`/health` 200；发布前 `/ready` 503 `knowledge_chunks_empty`，发布后 [200](evidence/product-p2-ready.txt)，此接口在本开发配置不证明真实 provider、embedding 或检索健康。

### 实际浏览器结果

1. **真实登录与导入**：用合成 DOCX、真实登录页面提交至真实 API，导入任务 `drafts_created`、界面出现条目，API 确认来源关联且无发布版本，游客流不含草稿 revision；[通过日志](evidence/product-p2-docx4.log)。首次测试用 DOCX Title 而非 Heading 1，解析为“正文第 1 块”；改用 Heading 1 后又因测试预期文件名不同失败，改成预期文件名后通过。这不是原生产代码修改。
2. **发布与游客端**：首次按默认 `CASS_ENABLED=false` 运行，bootstrap 没有 `catalog`，脚本在发布前失败；启用 `CASS_ENABLED=true` 后真实发布成功，游客 API 已返回相同 revision，但脚本等隐藏的情境面板超时。仅在临时测试脚本增加依次点击“讲解辅助”和“情境导览”后重跑，[通过](evidence/product-p2-publish3.log)：管理员创建草稿、发布前目录不可见、提交发布任务并成功、两端 API 与游客页面可见、普通问答来源含合成资料。此脚本创建草稿和发布使用浏览器请求 API，**不是在管理 UI 点击发布**；对话使用 stub，不是外部模型真实回答。
3. **检索降级重要限制**：后端日志记录 `vector index generation is stale`，问答使用 repository-backed fallback；[摘录](evidence/product-p2-api-excerpt.log)。因此尽管发布及来源可见，**未验证真实向量检索命中**。须检查 `backend/app/api/chat.py` 的 generation 检查与知识发布/索引代际，确认同一已发布代际并重跑真实模型后才能声明向量 RAG 闭环。
4. **地图与权限**：运行真实 Vue + 真实 API，浏览器明确拦截外域瓦片，请求定位默认拒绝；390×844、844×390 两个窗口对话框均覆盖视口，1440×900 为 720×638 面板，地图标记渲染，信息面板可展开，拒绝定位后提示切换模拟位置；见[数据日志](evidence/product-p2-map.log)和[脚本](evidence/product-p2-map-check.mjs)。三张历史构建截图含未核验形象或背景，留在私有工作区。全部外域瓦片被拦截，日志显示 0 tiles，不能认定真实底图、天气或现场位置可用；未测真实手机/触摸。
5. **定位超时根因**：`ChatView.vue` 的 `#assist-panel` 初始 `v-show` 关闭，内部 `GuideContextStatus` 又受 `cassExpanded=false` 隐藏。原 `guide-location-smoke.mjs` 不点击两层开关就等待 `.cass-state` 可见，因而超时；在临时副本增加“讲解辅助”→“情境导览”点击后，[地图激活、隐藏、重开及旧回调隔离通过](evidence/product-p2-location-fixed2.log)。该脚本使用模拟 API 和模拟定位回调，不能等同真实位置、GPS 或系统权限验收。

### 关于 620705c

`620705c` 是当前 `392c853` 的祖先，不需要重拣。当前实现保留 `map-task`、全屏地图工作区、可折叠信息面板和选点卡；现有静态布局测试通过，以上两个移动视口实测对话框全屏、信息面板能打开，故**这些核心行为表现一致**。中间已有其他布局修改，未逐帧比较旧提交，未核验全部交互、真实瓦片和真机安全区域，不能断言两版视觉或所有行为完全等价。

### 复验与剩余验收

按开发指南新建私有 UTF-8 PostgreSQL 集群，独立目录安装锁定依赖；指定空库、合成管理员密码、私有 HOME、关闭模型联网、`EMBEDDING_MODEL_NAME=simple-dev-embedder` 和全部 provider `stub`，启动 API；`CASS_ENABLED=true` 才能运行发布脚本的 catalog 分支。分别将临时前端副本代理指向隔离 API、以本机空闲端口启动两站。DOCX 用 Heading 1 `合成导入景点`、正文及测试所要求表格，文件名 `synthetic.docx`；按 `docx-import-smoke.mjs` 须在**临时副本**替换写死的端口。发布测试设置其 `DEMO_*` 变量并先在临时副本补齐两次展开点击；定位脚本同理。不要把独立库、上传和 Chroma 目录指向现有数据；只结束自己启动的进程。

后续优先：修复/解释向量 generation stale 并确认真实本地模型检索；更新两个脚本的面板前置操作与 CASS 禁用处理；在授权隔离环境验证真实 provider 和管理 UI 发布、行程 worker 任务；在允许的地图服务及真机上检查底图、真实权限、定位恢复、移动布局和数字人/音频。联网及发送资料前须另行确认授权。
