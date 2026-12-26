# AI 数字人智能导览平台

第九届传智杯全国大学生数智创新与 AI 应用大赛 · AI WEB 网页开发挑战赛

游客可以在一个界面向数字人提问、核对答案出处、查看示意地图和调整行程。运营人员通过独立管理端导入景区资料，核对草稿后发布；游客从回答中的引用回到相应资料。作品以景区导览为例，解决知识更新后仍引用旧资料、以及 AI 提议被误认为已修改行程的问题。

## 评委快速体验

从[评审运行指南](docs/REVIEWER.md)安装并启动。第一次体验不需要云模型账号：使用空白数据库、合成资料、原创二维导游和示意地图。

1. **发布 → 回答 → 查看出处**：管理端上传并发布示例资料；游客端询问同一景点，在文字记录中点引用编号，核对资料来源。可另存新草稿、发布新版或撤回，再开新会话确认可见性。
2. **提案 → 确认 → 读回新版本**：启动本地模拟行程服务，提交休息请求，观察确认前后的版本差异，刷新后再打开行程。
3. **情境切换与离线提示**：观察剩余时间变化时的讲解建议；静态站缓存就绪后可断网查看离线页。示意地图不可作实地导航，离线页不提供完整 AI 问答。

![游客从文字记录打开合成景点的参考资料](docs/review/reference.png)

[查看离线伴游界面](docs/review/offline.png)

## 核心设计

| 设计 | 用户可验证的行为 | 代码入口 |
| --- | --- | --- |
| 版本化资料与可追溯引用 | 草稿与发布分离；新版发布或撤回后，新问答使用当前可见证据 | [知识服务](backend/app/services/knowledge)、[问答证据](backend/app/services/qa/evidence_retrieval.py)、[检索与索引](backend/app/services/rag) |
| 多模态证据范围与行程确认 | 视觉候选经确认后才参与证据范围判断；行程由独立 worker 生成提案，确认才保存 | [视觉证据](backend/app/services/qa/vision_evidence.py)、[行程服务](backend/app/services/itinerary)、[工具任务](backend/app/services/tool_execution) |
| 情境导览与降级 | 根据剩余时间等状态选择讲解方式；缺资料时提示核验；断网可访问已缓存的离线资源 | [情境策略](backend/app/services/guide_context/policy.py)、[游客界面](frontend/src/views/tourist)、[离线构建](frontend/scripts/offline-sw-plugin.mjs) |

GuideLoop、GuideMatch 和检索策略预览（DynEvo）是受控的研究功能。参见[主线后端与实验结果对照](docs/acceptance-audit/mainline.md)，核对情境感知（CASS）、问答证据和反馈演化的代码入口、启用条件与复跑结果。合成评测用于验证机制和边界；现有数据不能证明真实游客收益、实际图像识别准确率或检索优于 BM25。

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
| [`docs/`](docs) | [评审指南](docs/REVIEWER.md)、[开发配置](docs/DEVELOPMENT.md)、[Linux 部署](docs/deployment/RUNTIME.md)、[资源与授权](docs/ASSETS.md)。 |

安装使用 [`backend/requirements.txt`](backend/requirements.txt) 和 [`frontend/package-lock.json`](frontend/package-lock.json)；开发、游客、管理及部署变量模板见[环境说明](docs/DEVELOPMENT.md#环境)。

## 团队信息

- 学校：广州南方学院
- 队长：罗粤文
- 队员：赖嘉慧、何禹铭
- 指导老师：李志中
