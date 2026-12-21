# 参赛交付台账

## 基线与协作约定

- 正式集成分支：`integration/competition-final-delivery`，独立工作区 `RuanJianBei-final-delivery`。
- 起始版本：`392c853`（2026-12-20），包含远端主分支 `c9af839` 和 `3126cfc` 的统一导览改进。`505e15c` 是另一条知识工作台分支，存在功能重叠和独有变更；以实际差异决定是否移植。
- 远端分支头已用 `git ls-remote --heads origin` 比对。原工作区、历史研究分支和已有工作树继续保留。正式推送与打标签待验收及授权。
- 总控、架构及独立审查使用 GPT-6.2 Sol。目录中没有 GPT-6.2 Terra，推进组使用 GPT-6.1 Terra；编码优先使用已查实可调用的 Luna 或 OpenCode Go 模型。
- 调查组各自只写下列报告与证据目录；编写代码使用单独工作树。数据库迁移、公共接口和部署配置由总控安排互斥修改顺序；浏览器、评测与安装验证使用各自的数据目录及端口。

## 任务与依赖

| 编号 | 职责 | 首轮产出 | 依赖与验收 |
| --- | --- | --- | --- |
| A1 | 架构、历史分支与集成 | `architecture-audit.md` | 核对实际链路、提交差异和冲突风险；给出可验证的移植清单。 |
| R1 | 公平基线、消融与实测 | `research-method-and-evidence.md`、`evidence/research-*` | 实测运行真实组件，保存输入、环境、逐例输出与失败；区分回归、离线证据与真实用户效果。 |
| D1 | 依赖、文档、独立部署 | `deployment-audit.md`、`evidence/deploy-*` | 核对干净环境、素材出处与可发布范围；列出无法验证的生产条件。 |
| P1 | 游客与管理端实际体验 | `product-acceptance.md`、`evidence/product-*` | 在浏览器核对典型游客流程与知识工作台；单列真实供应商和设备未覆盖结果。 |
| Q1 | 权限、数据和发布边界 | `security-acceptance.md` | 独立防御审查，可定位、可复验；安全修复通过另一上下文确认。 |
| Q2 | 单元、集成与迁移质量基线 | `quality-baseline.md`、`evidence/quality-*` | 保留运行环境、命令、通过、失败与跳过；定位阻断和复验入口。 |
| Q3 | 真实 PostgreSQL 迁移及并发 | [postgres-acceptance.md](postgres-acceptance.md) | 基线三个起点迁移成功；`e713283` 用两个新库复跑，53 项 PostgreSQL、34 项 Chroma 专项通过。 |
| I | 修复与集成 | 独立变更提交与任务记录 | 根据 A1、D1、P1、Q1、Q2 分配文件所有权；实验性变更按 R1 的证据决定准入。 |
| V | 独立复验和正式交付 | [发布验收汇总](release-acceptance.md) | 上述变更通过独立审查；重新测试同一集成提交，形成部署说明和明确的已知限制。 |

## 已安排的修复与复验

| 编号 | 工作分支 / 文件范围 | 完成边界 |
| --- | --- | --- |
| I1 / V1 | `delivery/gateway-policy`：路由清单与生成器 | `44bf26e` 通过[独立审查](gateway-review.md)；[本机 NGINX 双站](gateway-local-acceptance.md)通过。运行时路由测试修正已合入 `6099935`、`2731dd3`，定向 5 项及清单检查通过。 |
| I2 / V2 | `delivery/evolution-gate`：检索演化候选与管理界面 | [独立复验](evolution-review.md)通过 22 次关闭门禁和 18 次历史记录保护；`5c73099` 修正迁移种子说明。overview／有样本生成仍写策略，当前策略展示与实际不符，另有被生效策略引用的旧候选可改，正在返修。 |
| I3 / V4 | `delivery/provider-dispatch`：ASR、视觉的配置派发 | [独立复验](provider-review.md)通过；已合入 `737323a`、`f107a53`、`7a05674`。百炼检查配置是否齐全；真实供应商与公开录音仍未放行。 |
| I4 / V6 | `delivery/licensed-showcase`：原创导游和静态发布 | [`2a44974` 独立复验](showcase-review.md)确认双站构建、正常发布回滚和本地 2D；存量配置覆盖、Leaflet 通知、数字人管理按钮、口型动画和嵌套清单校验已返修为 `7b3cb30`，待复验。 |
| I5 / V5 | `delivery/frontend-dependency-fixes`：锁文件及版本约束 | [独立复验](frontend-dependency-review.md)通过，已合入 `80513cf`。干净安装、310 项测试和双站构建通过；生产图审计 0 项，现有 glTF CLI 开发链余 4 项 moderate。 |
| I6 / V8 | `delivery/public-error-privacy`：错误与旧发布状态 | [`3219bab` 独立复验](error-privacy-review.md)通过流和日志路径；新增 `items` 超出原接口、非失败态旧错误未脱敏、两条 RAG 提示读出被降级，正在返修。 |
| K1 / I7 / V9 | `delivery/managed-index-startup`：发布到检索的索引代际 | [独立复验](knowledge-index-review.md)的 BGE/Chroma 生命周期通过；`4774cb6`、`e713283` 已合入。首次发布走回退，首次向量索引必须显式重建。 |
| P2 / P3 / V7 | 双站浏览器与脚本 | [实际流程](product-acceptance.md#p2本机真实应用与隔离数据库2026-12-21)：PostgreSQL、合成 DOCX 导入与发布、游客可见及数据库回退问答。[流式断言返修](browser-smoke-review.md)通过独立离线复验，已合入至 `e1e7d4d`。 |
| P4 | 管理端发布和游客行程确认 | [双 Vite 站点](product-ui-worker-acceptance.md)和 [`0006b87` 构建双站 + NGINX](product-gateway-worker-acceptance.md#0006b87-同-sha-回归)均通过：管理 UI 点击发布，游客读取同一版本；独立工具 worker 处理合成行程，确认后保存并读回。 |
| D3 / Q3 / R4 | 安装、历史 schema、真实模型对照 | [干净 macOS 安装](deployment-audit.md#d3-复验macos-后端干净安装成功)及导入通过；[W02](postgres-acceptance.md#w02-历史对照复验)四项通过；[固定 BGE/Chroma 对照](research-method-and-evidence.md)已落盘，未观察到重排改善。 |
| I8 | `i8-error-privacy`：知识导入和理解的错误边界 | [`d841927` 独立复验](knowledge-import-privacy-review.md)确认常规新写入及旧 `error` 读侧脱敏；worker 领取异常、四条 OCR 提示及旧 `stage` 已返修为 `783e6a8`，待复验。 |
| I9 | 百炼 ASR/TTS 错误边界 | ASR 诊断出站和 TTS 上游原文日志已返修为 `09f7745`，待独立复验。范围仅为错误响应和日志；公开录音和生产出站仍未放行。 |

`620705c` 已在集成分支历史中；浏览器双移动视口已确认核心地图全屏行为，不重复移植。外网瓦片、手机真机、现场地图信息仍未验收。独立的[创新证据复核](research-review.md)确认当前只支持场景机制说明，没有可用于申报真实用户收益或模型准确率的量化结果。

## 发布门槛

1. 游客能在浏览器打开数字人导览、读取景点并完成问答或导览流程；管理者能完成资料导入、审核、发布，并在游客端观察到发布输入的可追溯证据。
2. 运行时凭据由环境提供。管理员、游客与不同景区的数据边界按正常授权和拒绝路径验证。
3. 在隔离环境复现安装、数据库迁移、构建与启动；记录操作系统、依赖和真实供应商的可用范围。
4. 创新主张须能定位到当前提交的真实组件、对照条件、数据、逐例结果与失败。受控合成评测和模拟服务仅作为工程回归；离线证据不能替代真实游客结论。
5. 实施人不得作为唯一验收人。未通过项写明影响、负责项和复验条件；未运行的场景不标为通过。
