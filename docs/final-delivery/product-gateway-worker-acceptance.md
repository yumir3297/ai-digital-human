# 本机 NGINX 双站与 worker 验收（冻结前试跑）

2026-12-22，`git archive 7a05674d2e318f2c8af9746e4608a101afcc3c08`，独立私有一次性目录。**管理行发布和游客行程确认两条流程通过；尚未对之后冻结 SHA 独立复跑，也不代表目标 HTTPS、真实供应商或生产验收。** 入口为 [run-product-ui-worker.sh](evidence/run-product-ui-worker.sh)，浏览器测试为 [product-p4-browser.mjs](evidence/product-p4-browser.mjs)。

## 结果

- **编译**：从归档的 lockfile 用离线 npm 缓存执行 `npm ci --offline` 和 `npm run build`，游客/管理端均构建成功，有大 chunk 警告。[构建日志](evidence/product-gateway-worker-build.log)、[依赖日志](evidence/product-gateway-worker-npm-ci.log)。使用运行时 Python 现成只读虚拟环境和 overlay，并非全新锁定后端依赖，实际 reranker 因 tokenizers 版本冲突加载失败并降级；不是检索质量验收。
- **实际 NGINX**：`render_api_policy.py --check --render-nginx` 成功，生成的两个 map 与归档文件逐字节一致，[证据](evidence/product-gateway-worker-maps.log)；NGINX 1.28.3 `-t` 成功，[日志](evidence/product-gateway-worker-nginx-test.log)。从两个正式构建目录服务真实页面和生成的路由策略。模板只适配回环监听、静态根、snippet 位置、上游，以及转发 Host 为 `$http_host` 以保留非默认端口。原始模板 `$host` 在两端口本地配置下会丢端口，使后端 Origin 与 Host 不一致；这是本地配置适配，不声称线上 HTTPS 已验证。
- **管理发布**：真实浏览器登录，API 创建合成草稿，确认游客端发布前不含条目，管理端知识行实际点击发布；job `f17d0b2c-43dd-4640-8391-530c620728e3` succeeded，管理条目与游客 API 均指向 revision `faee3183-0a7c-40f1-a865-fa0ac6ef9a87`。游客页重新加载后相应选项存在。草稿创建不是通过 UI。
- **独立工具 worker**：游客界面提交后先观察 `queued` 和 base version 2，才启动独立 `--once` worker；它请求本地 synthetic provider 并退出 0。PostgreSQL job `4c4ab309-6f35-4c27-ad1a-cfa181bfdd08` succeeded，attempt succeeded/confirmed_success，事件顺序 queued → running → step_started → external_call_started → step_succeeded → succeeded；界面确认后保存 version 3、revision `f43491a4-618d-4d58-b986-793487a02c4a`，游客同身份 GET 读回一致且界面显示模拟休息点。[浏览器记录](evidence/product-gateway-worker-browser.log)、[数据库证据与断言](evidence/product-gateway-worker-db-proof.log)。知识发布 worker 是 API lifespan 内后台任务，工具 worker 是单独进程。
- **网络与失败**：浏览器阻止非两个本地 origin 请求并记录，最后拦截数 0；记录到一次本地 welcome-audio `ERR_ABORTED`，发生于刷新，不影响本次两个断言链。API、provider、NGINX、浏览器及构建进程应用 macOS sandbox 的 outbound 限制，仅允许 localhost；PG 仅本地 TCP。未对 sandbox 实施完整对抗性验证，不保证其他进程的系统级隔离。没有业务网络、真实身份、真实点位或真实业务数据。`simple-dev-embedder` 和固定规则 synthetic planner 不是真实模型。

## 实际试跑中失败

首次 PostgreSQL 因私有目录过长造成 Unix socket 超长，随后改为仅监听本地 TCP；[日志](evidence/product-gateway-worker-failure-pg-socket.log)。另一次 NGINX 进程因环境变量 `NGINX` 与其内部继承 socket 变量冲突、守护进程阻塞脚本；改为移除该变量、前台运行并回收。浏览器独立请求上下文无法解析 `admin.localhost`；改为页面内同源 fetch，让 Chrome 的回环域名映射生效，[日志](evidence/product-gateway-worker-failure-dns.log)。游客页面在发布前就已载入 catalog，发布后未重载导致选项断言失败；脚本补真实刷新，[日志](evidence/product-gateway-worker-failure-stale-ui.log)。清空环境后 PostgreSQL 因 locale 启动失败，显式 `LC_ALL=C` 后通过，[日志](evidence/product-gateway-worker-failure-pg-locale.log)。[最终完整运行摘要](evidence/product-gateway-worker-run.log)中的两次 curl 拒绝连接是 API 启动前健康检查重试，最终通过。

## 独立复跑

在 macOS、仓库根目录运行，先将 `FROZEN_SHA` 设为待验源码提交。所有路径必须指向本机预先准备、可信且离线可用的依赖，不使用生产配置，端口 15464、18044、18765、15144、18144 须空闲。`PY` 是具备项目依赖的 Python；`PYDEPS` 可选，为已有 Chroma 等 overlay；`NGINX` 和 `MIME_TYPES` 来自现有本地 NGINX；`NPM_CACHE` 为 npm 缓存根目录。脚本复制缓存后离线安装，不修改输入缓存；构建直接来自指定 SHA。Chrome 可执行路径通过 `CHROME` 传入。需要足够磁盘存放私有缓存副本、构建、数据库和日志。

```sh
SHA="$FROZEN_SHA" \
PY=/绝对路径/python3.13 PYDEPS=/绝对路径/只读依赖overlay \
NGINX=/绝对路径/nginx MIME_TYPES=/绝对路径/mime.types \
CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' \
NPM_CACHE=/绝对路径/npm缓存 TMPDIR=/绝对路径/私有临时目录 \
./docs/final-delivery/evidence/run-product-ui-worker.sh
```

退出 0 且输出 `GATEWAY WORKER PASS` 才算脚本通过；`PRIVATE_EVIDENCE` 给出各阶段日志。脚本清空继承环境，自动停止其进程和一次性数据库；目录和合成数据保留供检查，需操作者之后在确认路径后清理。运行会加载快照内历史前端素材，只限私有本机，不对外分发。未进行完整视觉检查、真人桌面交互、移动真机、目标 TLS、权限边界全覆盖、真实 AI、真实定位或地图测试。未改业务代码、未提交推送。

要一并运行浏览器导入，给同一命令传 `DEMO_DOCX_PATH`、`DEMO_SCAN_PATH` 和 `KNOWLEDGE_OCR_EXECUTABLE` 三个绝对路径。DOCX 命名为 `synthetic.docx`：以 Heading 1 写「合成导入景点」，正文写合成描述，表格含同行「示例字段」「演示内容」。扫描 PDF 须为纯图像，使用清晰中文印刷体写「蓝石园开放时间为上午八点」并可另加标题。OCR 执行器指向本机 `ocrmypdf`，预装 Tesseract 的 `chi_sim`。脚本打印夹具哈希；浏览器记录 `DOCX PASS`、`OCR PASS`，另核对引用 revision、下载字节和草稿隔离。只使用合成文件。游客问答用 stub；独立行程 worker 单独启用回环固定规则服务。

若要从已发布的私有制品复跑，另设 `P4_PACKAGED_STATIC=1`。脚本用同 SHA 的双站构建生成私有包、运行两次静态发布，再让 NGINX 从两站 `current` 供给页面。`static-publish.log` 记录切换；用于静态切换的后端清单是测试夹具，后续 API、PostgreSQL 和浏览器仍实际运行。该模式不验证后端镜像清单。

### `0006b87` 同 SHA 回归

该快照也完成了[全量回归](quality-baseline.md#0006b87-干净归档回归)和[实际 BGE 生命周期](knowledge-index-review.md#集成快照-0006b87-复跑)。使用同一入口从干净归档构建，在真实 NGINX 1.28.3 和 PostgreSQL 17.11 下复跑：管理端实际点击发布，job 成功且游客读到同一 revision；行程先排队，独立 worker 处理，再经游客确认保存 version 3，读回同一 revision。浏览器无外站请求被拦截。[本次浏览器、数据库和停止摘要](evidence/product-gateway-worker-0006b87.txt)。一轮在缓存准备阶段遇主机休眠而超时，日志未生成；延长外层超时并以 `caffeinate -disu` 启动后通过。仍为本机合成数据验收。

### `6f62409` 同 SHA 回归

合入展示和演化预览后，从干净归档用同一入口复跑。双站构建、NGINX 配置检查、管理行发布、同 revision 游客可见、独立行程 worker 和 version 3 的确认保存/读回均通过；浏览器无外站请求被拦截。启动期间三次 API 健康探测尚未连上，之后健康检查和两条流程均通过。临时 PostgreSQL 已停止。[浏览器和数据库摘要](evidence/product-gateway-worker-6f62409.txt)。

### `f30bb66` 同 SHA 回归：浏览器上传到游客引用

[证据摘要](evidence/product-gateway-worker-f30bb66.txt)，退出 0。通过真实双站 NGINX、PostgreSQL 和 API 中的知识 worker，管理员在浏览器上传 DOCX、改分类和编号并实际点击发布；编辑前后的草稿修订均不进入游客流。发布后游客目录、页面选项和 SSE 证据命中同一 published revision（仓库回退路径）。同轮上传图像 PDF，实际 `ocrmypdf` + Tesseract 识别，核对正文关键句、`ocr_mixed`、界面校对提示、原件下载字节一致和草稿隔离。标题和另一个句子有错字，不能推广为准确率结论。早期一轮分类定位器被占位层拦截；下一轮原先要求标题逐字正确导致断言失败，记录实际识别错例，改为验证正文关键句。行程排队、独立 worker、确认保存/读回 version 3 同轮通过，临时数据库已停止。

### `4a12b83` 同 SHA 回归

[证据摘要](evidence/product-gateway-worker-4a12b83.txt)，退出 0。百炼日志及展示界面修复合入后，两个实际站点在新 PostgreSQL 库上用同一合成夹具复跑。DOCX 的编辑、来源保留、游客引用，OCR 的识别、提示、原件和草稿隔离，以及独立行程 worker 的 version 3 保存/读回均通过；两段浏览器运行均无外站请求被拦截，临时库已停止。独立验收用相同 SHA 分别运行原脚本和私有补测，均退出 0；同时验证编辑前后草稿、按标题和关键句的 OCR 草稿来源隔离、游客原件地址 404、管理无令牌 401。其证据索引是 `$PRIVATE_TEMP_ROOT/p4-4a12b83-independent.Xtcm23/acceptance.txt`。游客引用核对使用实际 SSE 终态来源，未检查渐进到达时序或界面引用气泡。

同一 SHA 加上 `P4_PACKAGED_STATIC=1` 再次退出 0。核对 NGINX 两个根均指向发布后的 `current`；浏览器 DOCX、OCR、独立行程 worker 和 version 3 读回通过。日志：`$PRIVATE_TEMP_ROOT/product-gateway-worker.OS2CPyZb/logs/`。

### `b6f6f87` 同 SHA 已发布制品回归

[证据摘要](evidence/product-gateway-worker-b6f6f87.txt)，退出 0。使用 `P4_PACKAGED_STATIC=1`，真实 NGINX 从两站发布后的 `current` 读取文件。DOCX 在管理 UI 上传、编辑及发布，游客目录和 SSE 终态引用同一 revision；两次草稿隔离通过。扫描 PDF 实际 OCR，校验正文关键句、校对提示、原件字节及游客 404、匿名管理 401。独立 worker 使用回环固定规则服务，完成合成行程，游客确认并读回 version 3。两轮浏览器拦截外站请求均为 0，临时 PostgreSQL 已停止。游客问答走仓库回退；未测 SSE 渐进时序、引用气泡或真实供应商。
