# 评审运行指南

这条路径从源码构建，使用独立空库、合成知识和本地替身。首次安装需访问软件包仓库；安装后，下述演示无需模型下载或云端账号。只在自己机器的回环地址运行。

## 1. 准备环境

准备 Python 3.13、Node.js（`^20.19.0` 或 `>=22.12.0`）、npm、PostgreSQL 和桌面浏览器。为本次演示创建一个空白 UTF-8 PostgreSQL 数据库，例如 `guide_review`，确认能用自己的本地角色登录。不要使用业务库。以下命令适用于 macOS/Linux shell，从仓库根开始：

```sh
cd backend
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
(umask 077; cp -n .env.review.example .env)
```

编辑 `backend/.env`：将 `DATABASE_URL` 改为新库的真实连接信息，分别设置本机管理密码与随机 `ADMIN_TOKEN_SECRET`。已有 `.env` 不会被覆盖；使用前逐项与评审模板对照。评审模式不运行 `import_official_data.py`，也不使用任何真实游客数据。

## 2. 启动本地双站

在 `backend/` 启动 API：

```sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

另开两个终端，在 `frontend/` 执行：

```sh
npm ci
npm run dev:tourist -- --host 127.0.0.1 --strictPort
# 另一个终端，同在 frontend/：
# npm run dev:admin -- --host 127.0.0.1 --strictPort
```

游客端 `http://127.0.0.1:5173/`，管理端 `http://127.0.0.1:5174/`。API `http://127.0.0.1:8000/health` 应为 `200`；空库发布第一份资料前，`/ready` 返回 `503` 且包含 `knowledge_chunks_empty` 属预期。端口冲突时请另选隔离环境；前端开发代理固定指向本机 `8000`。终端按 `Ctrl-C` 可停止对应进程。

## 3. 发布知识并核对出处

可使用随文提供的[合成资料](review/synthetic-guide.json)：使用管理密码登录 → **知识管理** → 上传 `docs/review/synthetic-guide.json` 并解析，核对或编辑草稿，将标题设为「合成导入景点」、分类设为「景点信息」、景点编号设为 `synthetic-docx-demo`，保存后发布。若需要演示 DOCX，可在文字处理软件把相同正文另存为 `.docx` 再上传。发布完成后，在游客端输入「合成导入景点是什么？」→ **文字记录** → 展开本条参考资料，点行内编号核对来源。改动草稿后新开游客会话，核对草稿、发布新版和撤回后的区别。

## 4. 体验显式确认的行程变更

在 `backend/` 的两个新终端分别启动本机合成提供方和 worker 两个进程：

```sh
DEMO_SYNTHETIC_CONFIRM=1 .venv/bin/python scripts_local_demo_itinerary_provider.py
```

```sh
LLM_PROVIDER=demo_synthetic LLM_BASE_URL=http://127.0.0.1:18765/v1 \
LLM_API_KEY=synthetic LLM_MODEL=synthetic .venv/bin/python -m app.services.tool_execution.worker
```

游客端进入**智能路线** → 新建空白游览 → 升级为 V2；收起导览工具后，在**键盘输入**中发送「演示：行程增加十分钟休息」。提案出现时检查原行程；点击**确认并保存新版本**，刷新后重开同一行程，检查增加的「演示休息」和新版本。`synthetic` 是本机替身的标记，不是外部凭据。

## 5. 构建与范围

在 `frontend/` 执行 `npm run build`，产物为 `dist/tourist/`、`dist/admin/`。离线缓存的体验应使用生产构建，等待缓存就绪后再断网；开发服务器不用于确认离线行为。Linux 网关、独立 worker 与发布见[部署手册](deployment/RUNTIME.md)。该路径不验证实景定位、云端视觉识别、真实语音效果或现场负载。
