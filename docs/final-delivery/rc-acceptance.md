# 参赛候选验收与签字范围

**参赛运行源码：`release/competition-rc` 上的 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`。本机私有双站系统验收通过。** [本机竞赛验收复核](rc-local-verification.md)记录后续专项与本地彩排；生产部署、真实供应商和公开分发不在本轮范围。构建始终传上述运行源码 SHA，后续交付提交存放证据和工具。

## 同一源码的实测结果

| 验收 | 本轮观测 | 证据与边界 |
| --- | --- | --- |
| 后端与前端 | 后端 SQLite 全量 **1545 通过 / 71 跳过**，随后按 node ID 确认 **71/71** 在独立专项通过；前端 **318 通过**；DOCX/OCR SSE 终态断言和双站构建通过。 | `run-integration-regression.sh` 从提交归档执行；见[逐项复核](rc-local-verification.md#后端跳过项逐项补验)。构建有产物体积提示。 |
| 数据、迁移和索引 | 两个空 PostgreSQL 17.11 库迁移并核对 head `f8a1b2c3d4e5`；PostgreSQL **53**、Chroma **34** 项专项通过。 | 同源独立数据目录。旧运营库、正式镜像和目标机灾备未复测。 |
| 本机故障恢复 | 同一源码将迁移后的 PostgreSQL 和合成上传文件备份，恢复到新暂存目录，再还原到空库；校验 schema、知识状态、合成行与文件内容一致。拒绝未声明停写的备份和对已有目录的恢复。 | [`run-rc-restore-drill.sh`](evidence/run-rc-restore-drill.sh)；隔离回环数据库及合成状态，未用目标容器、正式索引卷或业务数据。 |
| 真实本地 BGE 生命周期 | 初次发布用仓库回退；重建后实际使用 Chroma；改草稿仍返回 v1；发布后只返回 v2；撤回隐藏仍物理存在的旧向量，空索引按约定回退。 | `run-managed-index-bge-smoke.sh`；独立 PostgreSQL、Chroma、本地 BGE。此结果没有经过游客浏览器。 |
| 双站私有制品 | 两站发布、回滚、历史 `current` 接入、清单/文件校验、拒绝不合规包，以及 Chrome 下的 SW 接管通过。 | `run-showcase-static.sh`；关闭旧客户端后新缓存接管。没有验证外部 CDN 或所有长期离线客户端。 |
| 常驻入口与交付原包 | 同一原始静态包经本机双站启动，Chrome 实测 DOCX 发布及同版 SSE 引用、OCR 草稿与原件、常驻 worker 行程确认与恢复；重复启动拒绝、关停释放端口、新库再启动通过。 | [`serve-demo.sh`](rc-browser-probe/serve-demo.sh)、[现场操作卡](rc-local-verification.md#现场操作卡)；原始日志 `acceptance/offline-verification/demo-launcher/`。 |
| 管理者 → 游客 | NGINX 为两站服务实际的私有 `current`。管理端编辑并发布合成 DOCX，游客用页面发问、展开来源、点行内引用并高亮；引用与发布 revision 一致。扫描 PDF 进入本机 OCR 草稿，游客不可访问原件、匿名管理操作被拒；管理侧下载字节一致。 | [独立 P4 和浏览器报告](rc-browser-probe/FINAL-db06e2b.md)。实际问答为资料库回退；静态后端兼容清单使用合成镜像字段。 |
| 游客行程、评委视角 | 独立进程运行行程 worker，游客确认后在页面内请求接口读回 `version=3`。独立浏览器覆盖原创 2D 首页、知识发布与引用、景点探索、示意地图、桌面和 390×844 视口、离线提示和管理只读页，并目检引用和移动地图截图。 | 合成行程服务走回环。首轮 P4 在确认后未刷新整个页面；新增检查见[本机竞赛验收复核](rc-local-verification.md)。无独立评委门户，无真人桌面操作、真机或实时 TTS 口型验收。 |
| 语音和情境降级 | 独立归档专项 **100 通过**；百炼非流式空响应、错误 JSON、单帧和截断第二帧触发文本回退；天气观测与有效预警分开列证。 | HTTP 合成响应与真实候选适配器，另有独立复核。两帧检查不等于完整解码或外部供应商联调。 |

环境：macOS 26.5.1、Apple M5（16 GiB）、Python 3.13.16、Node 26.7.0、PostgreSQL 17.11、NGINX 1.28.3、Chrome 159，预置离线 npm 缓存、本机 OCR/中文语言模型。浏览器回环网关保留带端口 Host；这不覆盖正式 HTTPS、代理头信任和管理网准入。

### 实际浏览器读入时延

从应用 `fetch` 起算，单位毫秒；三轮分别使用新的浏览器上下文，服务和进程缓存不重启，无人工延时。三次 HTTP 均为 200，依次拿到文本和唯一完整终态。

| 轮次 | 首业务帧 | 首非空文本 | `done` |
| --- | ---: | ---: | ---: |
| 1 | 12.9 | 14.8 | 26.5 |
| 2 | 13.5 | 13.5 | 18.4 |
| 3 | 14.7 | 14.7 | 18.4 |

终态均 `complete`、`degraded=true`，文本与终态在不同 reader 读取中到达。这里验证的是本机回退链路和浏览器接收顺序；未压测生产负载或统计真实供应商、移动网络时延。

## 安全验收与待签条件

- **本机已检查：** 游客与管理双站路由边界、匿名管理拒绝、公开知识仅限当前发布版、游客原件隔离、行程所有权与版本回归；生成网关策略、日志隐私回归和私有静态完整性门禁通过。
- **上线另验：** 目标 Linux、Compose 镜像、TLS/可信代理、管理网、运营库恢复和真实负载均不属于本机演示。以[运行手册](../deployment/RUNTIME.md)及[扩大范围的验收条件](rc-freeze-gates.md#超出本轮的验收范围)为准。
- **真实服务与数据另验：** 本机未调用真实供应商；本地 SenseVoice 验证使用公开录音样例。语音录音寿命、上游诊断、天气配额、真机麦克风、GPS、实景、口型和真实游客效果没有本轮结论。
- **公开传播另验：** 两站包均为 `purpose=private`。DOMPurify 许可路径、限制再分发的素材、地图和历史 SW/CDN 适用原有放行条件。

## 证据索引与复跑

测试、发布和索引入口均位于 [`evidence/`](evidence/)；用精确候选 SHA、独立输出目录及离线缓存运行。P4 环境参数和清单摘要见[独立验收报告](rc-browser-probe/FINAL-db06e2b.md)。以下路径相对于本机受限 `PRIVATE_TEMP_ROOT`；脱离验收机时使用随附的实验和验收证据包。

| 路径 | 内容 |
| --- | --- |
| `integration-regression.n4he67/` | 后端、前端、SSE、构建、网关、迁移及专项日志 |
| `integration-static.enlLll/` | 双站构建、私有制品清单、真实静态回滚、SW 浏览器结果 |
| `competition-rc-db06e2b-bge.log`、`i7-bge.2gBFZZ/` | 权重哈希、迁移、真实索引阶段、原始返回与回退 |
| `competition-rc-db06e2b-restore.log`、`rc-restore.LYz2gF/` | 隔离备份恢复、逐字节比对、空库读回及预期的拒绝 |
| `product-gateway-worker.DNk8K0nd/` | 两站发布清单、独立浏览器 JSON、OCR、worker 与私有截图 |
| `competition-rc-db06e2b-data/` | 各创新点逐例结果；见[实验报告](rc-research-evidence.md) |

准备阶段保留了两类环境失败：旧依赖 overlay 缺 `docx/openpyxl`，macOS 下不指定合法 locale 导致 PostgreSQL 启动失败。最终同一源码使用补齐的离线依赖和 `LC_ALL=C` 复跑；这两次准备失败不计入通过项，也不表示目标部署已经验证。

交付文件位于本地工作树 `eval/results/competition-rc-db06e2b-handoff/`（Git 忽略）：`private-evidence.tar.gz` 含验收记录、逐例原始数据、工具、输入和分创新点小包；`private-web.tar.gz` 含此次实际服务的两站静态包。以同目录的 `SHA256SUMS` 核对。后端以本地标签 `competition-rc-local-db06e2b` 指向的运行提交为准，未生产目标镜像。
