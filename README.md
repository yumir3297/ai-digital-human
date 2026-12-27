# AI 数字人智能导览平台

**第九届传智杯全国大学生数智创新与 AI 应用大赛 · AI WEB 网页开发挑战赛**

[快速体验](#评委快速体验) · [安装与运行](#安装与运行) · [技术栈](#技术栈) · [交互与 AI 实现](docs/competition/WEB_GUIDE.md) · [实验结果](docs/acceptance-audit/mainline.md) · [团队信息](#团队信息)

![三维导览门户：从景区地标进入数字人讲解、景点探索、实时地图、智能路线、文化故事或离线伴游](docs/review/portal3d-desktop.png)

景区公告更新后，游客怎么知道回答用的是哪一版资料？临时想多休息十分钟，AI 会不会直接改掉原行程？本项目把这两个问题放在游客端解决：回答附带可展开的出处，行程调整先展示差异，游客确认后才保存。运营人员在独立管理端审核、发布和撤回资料，还能从游客问答中追踪知识盲区。

## 评委快速体验

首次体验使用合成资料、原创二维导游和示意地图，无需云模型账号。打开游客站后默认进入三维门户，也可直接访问 `/tourist` 进入对话页。

1. **发布 → 回答 → 查看出处**：管理端上传并发布示例资料；游客端询问同一景点，在文字记录中点引用编号，核对资料来源。可另存新草稿、发布新版或撤回，再开新会话确认可见性。
2. **提案 → 确认 → 读回新版本**：启动本地模拟行程服务，提交休息请求，观察确认前后的版本差异，刷新后再打开行程。
3. **情境切换与离线提示**：观察剩余时间变化时的讲解建议；静态站缓存就绪后可断网查看离线页。示意地图不可作实地导航，离线页不提供完整 AI 问答。

| 游客端 · 核对回答出处 | 管理端 · 查看运营概况 |
| --- | --- |
| ![游客从文字记录打开合成景点的参考资料](docs/review/reference.png) | ![管理总览中的问答趋势与待处理事项](docs/review/admin-dashboard.png) |
| **问答分析 · 查看回答路径** | **知识盲区 · 追踪待补录问题** |
| ![问答分析页面](docs/review/admin-analytics.png) | ![知识盲区处理列表](docs/review/admin-blindspots.png) |

管理端截图使用合成演示数据。公开版默认展示二维导游；完整演示中的 VRM、动作与庭院素材需另行授权。详见[素材说明](docs/ASSETS.md) · [离线伴游截图](docs/review/offline.png) · [管理端操作卡](docs/admin-final-demo.md)。

## 技术栈

| 模块 | 技术与用途 |
| --- | --- |
| 三维门户与双站 | Vue 3、Vite、Pinia；Three.js 与 GLSL 绘制地标，Service Worker 缓存离线页。 |
| 导览与问答 | FastAPI 通过 SSE 推送回答、引用和语音；BGE、Chroma 与 BM25 支持混合检索。 |
| 运营与行程 | PostgreSQL、SQLAlchemy 与 Alembic 管理知识版本及任务；独立 worker 处理行程提案。 |

## 安装与运行

准备 Python 3.13、Node.js `^20.19.0` 或 `>=22.12.0`、npm 和空白 UTF-8 PostgreSQL 数据库。下面以 macOS/Linux 为例。首次安装需要联网；[评审运行指南](docs/REVIEWER.md)包含知识发布、行程 worker 和离线体验的完整步骤。

```sh
git clone https://github.com/yumir3297/ai-digital-human.git
cd ai-digital-human/backend
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
(umask 077; cp -n .env.review.example .env)
```

编辑 `backend/.env`，填写 `DATABASE_URL`、本机 `ADMIN_PASSWORD` 和独立随机值 `ADMIN_TOKEN_SECRET`。接着在三个终端分别启动：

| 终端与工作目录 | 命令 | 检查入口 |
| --- | --- | --- |
| 1 · `backend/` | `.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000` | `http://127.0.0.1:8000/health` |
| 2 · `frontend/` | 先 `npm ci`，再 `npm run dev:tourist -- --host 127.0.0.1` | `http://127.0.0.1:5173/` |
| 3 · `frontend/` | 等安装完成后执行 `npm run dev:admin -- --host 127.0.0.1` | `http://127.0.0.1:5174/admin/login` |

空库首次启动时，`/ready` 可能返回 `knowledge_chunks_empty`。登录管理端，按[发布步骤](docs/REVIEWER.md#3-发布知识并核对出处)导入并发布[合成资料](docs/review/synthetic-guide.json)，再到游客端问「合成导入景点是什么？」，展开参考资料核对原文。

评审配置用本地替身生成回答，便于复查交互与数据流。接入真实模型、配置语音服务或在 Windows 上运行，见[开发与运行](docs/DEVELOPMENT.md)。

## 核心设计

| 设计 | 用户可验证的行为 | 代码入口 |
| --- | --- | --- |
| 版本化资料与可追溯引用 | 草稿与发布分离；新版发布或撤回后，新问答使用当前可见证据 | [知识服务](backend/app/services/knowledge)、[问答证据](backend/app/services/qa/evidence_retrieval.py)、[检索与索引](backend/app/services/rag) |
| 多模态证据范围与行程确认 | 视觉候选经确认后才参与证据范围判断；行程由独立 worker 生成提案，确认才保存 | [视觉证据](backend/app/services/qa/vision_evidence.py)、[行程服务](backend/app/services/itinerary)、[工具任务](backend/app/services/tool_execution) |
| 情境导览与降级 | 根据剩余时间等状态选择讲解方式；缺资料时提示核验；断网可访问已缓存的离线资源 | [情境策略](backend/app/services/guide_context/policy.py)、[游客界面](frontend/src/views/tourist)、[离线构建](frontend/scripts/offline-sw-plugin.mjs) |

GuideLoop、GuideMatch 和检索策略预览（DynEvo）是受控的研究功能。参见[主线后端与实验结果对照](docs/acceptance-audit/mainline.md)，核对情境感知（CASS）、问答证据和反馈演化的代码入口、启用条件与复跑结果。合成评测用于验证机制和边界；现有数据不能证明真实游客收益、实际图像识别准确率或检索优于 BM25。

## 工程验证与实验边界

| 验证范围 | 结果与条件 |
| --- | --- |
| 前端回归 | 技术文档基线 `07bd8cd` 上，330 项前端测试全部通过，游客站和管理站均构建成功。 |
| [三维门户](docs/experiments/portal3d/DELIVERY_AND_INTEGRATION.md) | Chrome 历史测试中，5 种视口均记录到 60 FPS。移动尺寸为浏览器视口，不代表手机实机性能。 |
| [管理端接口](docs/admin-final-acceptance.md) | `0e3b0a4` 在本机 SQLite 合成库上对 9 个场景发起 936 次请求，其中 900 次正式串行采样无错误。 |
| [问答引用](docs/acceptance-audit/mainline.md) | 两批已审核寄存测试中，8 道可答题均精确引用，8 道缺证题均未错引。通用冻结问答中，14 道无答案题仍有 12 道错引，通用拒答尚未达标。 |

## 架构与运行入口

```text
游客站 / 管理站 → FastAPI → PostgreSQL（知识版本、会话、行程）
                         → Chroma（可选真实向量检索）
独立行程 worker ← PostgreSQL 任务队列 → 提案 → 游客确认
```

| 目录 | 用途 |
| --- | --- |
| [`frontend/apps/`](frontend/apps) · [`frontend/src/`](frontend/src) | 两站入口与共用组件，Vue 3、Vite、Pinia。 |
| [`backend/main.py`](backend/main.py) · [`backend/app/`](backend/app) · [`backend/alembic/`](backend/alembic) | API、业务服务和数据库迁移。 |
| [`deploy/`](deploy) · [`scripts/`](scripts) | NGINX、Compose、构建打包及运行维护工具。 |
| [`eval/competition_rc/`](eval/competition_rc) · [`eval/scenario_rubric/`](eval/scenario_rubric) | 实验运行器、合成样本与评分协议；[按版本核对结果](docs/acceptance-audit/mainline.md)。 |
| [`docs/`](docs) | [评审指南](docs/REVIEWER.md)、[开发配置](docs/DEVELOPMENT.md)、[Linux 部署](docs/deployment/RUNTIME.md)、[资源与授权](docs/ASSETS.md)。 |

依赖：[后端清单](backend/requirements.txt) · [前端清单](frontend/package.json) · [前端锁文件](frontend/package-lock.json)。配置：[评审模板](backend/.env.review.example) · [开发、双站与部署模板](docs/DEVELOPMENT.md#环境)。

## 团队信息

- 学校：广州南方学院
- 队长：罗粤文
- 队员：赖嘉慧
- 指导老师：李志中
