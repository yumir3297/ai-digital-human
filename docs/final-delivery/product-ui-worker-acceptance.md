# P4｜管理发布与独立行程 worker 验收

2026-12-22，本机 macOS；代码为 `git archive e713283` 独立私有临时目录，真实 PostgreSQL 17、API 的知识发布后台任务、独立工具 worker 和两个 Vite 站点。**两个指定流程在合成数据下通过，不是生产验收或真实 AI 验收。** 未修改业务代码、提交或推送。执行前阅读 `docs/DEVELOPMENT.md`、`docs/knowledge-workspace-operations.md`、`product-acceptance.md`、`security-acceptance.md` 和两个现有 E2E；没有运行会导入真实资料的初始化脚本。

## 流程与证据

- **管理行发布：通过。** 管理员在真实登录页面登录，测试用 API 创建独立合成草稿并验证游客 catalog 不含它，随后在知识管理的对应行**实际点击“发布”**；真实 POST 返回 202，轮询 job `40019b50-8db4-40eb-aeff-33c75ed193ad` 为 `succeeded`，管理员条目 published revision 与草稿 revision `d4cc6c4e-ffa2-404b-a0ff-31df82a2dc61` 相同；游客站 API 返回同一版本，展开两层辅助面板后对应选项存在。不是管理 UI 创建草稿，也未验证问答检索质量。
- **游客行程：通过。** 在游客界面新建空白游览、升级 V2、输入合成指令；此时没有启动工具 worker，观察提案 202、`execution_status=queued`、base version 2。然后由测试脚本单独启动 `python -m app.services.tool_execution.worker --worker-id p4-independent --once`；独立进程访问仅回环的合成 provider 并退出 0，PostgreSQL 记录 job `0c9afa29-da1f-42d2-ae61-fe28b7ead5c6` 为 `succeeded`、attempt `succeeded/confirmed_success`，事件含 queued/running/step_started/external_call_started/step_succeeded/succeeded。界面显示模拟声明，点击“确认并保存新版本”，响应 version 3、revision `656dda82-2164-4927-89ee-cb36808d24cf`；同一游客身份 GET 重读版本与 revision 一致，界面重开路线可见合成休息点及模拟标识。独立处理证据是任务排队后才启动的唯一工具 worker、进程记录和数据库状态的组合；非长期驻留/重启恢复测试。
- [通过记录](evidence/product-p4-pass.log)、[数据库记录](evidence/product-p4-db-proof.log)、[浏览器脚本](evidence/product-p4-browser.mjs)、[API 日志](evidence/product-p4-api.log)。日志仅合成内容。

## 隔离和限制

空 UTF-8 PostgreSQL 集群 127.0.0.1:15464；API 8000、游客 Vite 5173、管理 Vite 5174、合成 provider 18765 均仅回环。`env -i`、私有 HOME、上传/Chroma/缓存均在临时树，`ENABLE_SAMPLE_DATA=false`；不导入历史景点。浏览器拦截非 localhost 域名，禁止地图瓦片等外部请求；没有使用真实凭据和真实数据。所有配置的业务 provider 为 stub，唯一例外是 `LLM_PROVIDER=demo_synthetic` 与本机固定规则 provider；实际开关还须 `APP_ENV=development`、`LLM_BASE_URL=http://127.0.0.1:18765/v1`、非空合成 key/model，源码 handler 限定回环 HTTP。`DEMO_SYNTHETIC_CONFIRM=1` 是合成 provider 的启动保护。关闭 Hugging Face 下载；simple-dev-embedder 是开发向量，非真实模型。缺 `sentence-transformers` 的 reranker 降级见 API 日志；不证明向量检索或真实模型质量。没有系统级出站防火墙，依靠显式回环配置、离线标志及浏览器拦截，不能声称操作系统层强制断网。前端依赖复用 P2 本地缓存（实际 Vite 7.3.3），非锁文件全新安装。

**实际失败保留**：首轮发布已经成功，但用 `waitFor` 要求原生 `<option>` 可见导致超时；选项确实存在但浏览器不将其作为可见元素，改为 count 断言，见 [首轮](evidence/product-p4-first-failure.log)。第二轮保存成功，但文字记录 dialog 仍打开，拦截路线按钮；脚本补真实点击“收起文字记录”，第三轮通过，见 [第二轮](evidence/product-p4-second-failure.log)。此外首次 API 背景启动因调用方超时被 SIGTERM，重新以长时限启动成功。不是声称初次测试全通过。

本次使用 Vite 实际双站，无 Docker、无 NGINX 生产网关；未构建，未做截图人工视觉审查、桌面真人交互、移动真机、真实供应商、外部地图或性能测试。Vite 本机可加载仓库历史素材，仅私有回环使用、未分发。测试结束已停止本次 PostgreSQL、API、两个 Vite 和 provider。

## 复跑命令（仅私有一次性环境）

优先使用[正式构建双站与实际 NGINX 的复跑入口](product-gateway-worker-acceptance.md)。以下命令用于复查本页的历史 Vite 试跑。预备条件：本机 `initdb`/`pg_ctl`/`createdb`、Chrome、Node、项目所需 Python 3.13 依赖及 frontend 依赖；设 `PY` 指向已安装依赖的 Python、`PYDEPS` 指向可选的只读 Chroma 依赖 overlay、`NODE_MODULES` 指向缓存的前端依赖，端口须空闲。历史浏览器脚本使用默认 Chrome 安装路径。以下命令会在新目录写库、索引和合成记录；执行前确保业务网络受阻，且只使用新建的数据库。

```sh
ROOT="$PWD"; D="$(mktemp -d "${TMPDIR%/}/product-p4.XXXXXX")"; chmod 700 "$D"
git archive e713283 | tar -x -C "$D"
mkdir "$D/home" "$D/sock"; ln -s "$NODE_MODULES" "$D/frontend/node_modules"
git -C "$ROOT" show 0a6a6a3:docs/final-delivery/evidence/product-p4-browser.mjs > "$D/frontend/p4.mjs"
initdb -D "$D/pg" --no-locale --encoding=UTF8 --auth=trust
pg_ctl -D "$D/pg" -l "$D/pg.log" -o "-h 127.0.0.1 -p 15464 -k $D/sock" start
createdb -h 127.0.0.1 -p 15464 p4
cat > "$D/env.sh" <<ENV
export HOME="$D/home" PATH="/opt/homebrew/bin:/usr/bin:/bin" PYTHONPATH="$PYDEPS" DATABASE_URL="postgresql+asyncpg://$(whoami)@127.0.0.1:15464/p4" APP_ENV=development ENABLE_SAMPLE_DATA=false EMBEDDING_MODEL_NAME=simple-dev-embedder LLM_PROVIDER=demo_synthetic LLM_BASE_URL=http://127.0.0.1:18765/v1 LLM_API_KEY=synthetic LLM_MODEL=synthetic VISION_PROVIDER=stub ASR_PROVIDER=stub TTS_PROVIDER=stub ADMIN_PASSWORD=synthetic ADMIN_TOKEN_SECRET=synthetic-local-test-secret CASS_ENABLED=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ANONYMIZED_TELEMETRY=false
ENV
(cd "$D/backend"; env -i /bin/bash -c 'source ../env.sh; exec '"$PY"' -m uvicorn main:app --host 127.0.0.1 --port 8000') >"$D/api.log" 2>&1 & API=$!
(cd "$D/backend"; env -i /bin/bash -c 'source ../env.sh; export DEMO_SYNTHETIC_CONFIRM=1; exec '"$PY"' scripts_local_demo_itinerary_provider.py') >"$D/provider.log" 2>&1 & PROVIDER=$!
(cd "$D/frontend"; env -i HOME="$D/home" PATH="/opt/homebrew/bin:/usr/bin:/bin" ./node_modules/.bin/vite --config vite.admin.config.js --host 127.0.0.1) >"$D/admin.log" 2>&1 & ADMIN=$!
(cd "$D/frontend"; env -i HOME="$D/home" PATH="/opt/homebrew/bin:/usr/bin:/bin" ./node_modules/.bin/vite --config vite.tourist.config.js --host 127.0.0.1) >"$D/tourist.log" 2>&1 & TOURIST=$!
# 确认 /health 和两站可达后执行：
(cd "$D/frontend"; env -i /bin/bash -c 'source ../env.sh; export PYTHON='"$PY"' BACKEND="$PWD/../backend"; node p4.mjs') | tee "$D/pass.log"
# 用 pass.log 的 execution_job_id 核查 tool_jobs、tool_attempts、tool_events。
kill "$API" "$PROVIDER" "$ADMIN" "$TOURIST"; pg_ctl -D "$D/pg" stop -m fast
```
