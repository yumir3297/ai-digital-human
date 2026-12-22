# 参赛交付台账

## 当前候选

本地 `release/competition-rc` 的运行源码为 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`。现场操作和补验见[本机竞赛验收](rc-local-verification.md)；同源材料包括[系统验收与制品](rc-acceptance.md)、[创新证据](rc-research-evidence.md)、[架构与分支取舍](rc-architecture.md)、[工作台账](rc-task-ledger.md)和[冻结范围](rc-freeze-gates.md)。

## 历史集成基线与协作约定

- 正式集成分支：`integration/competition-final-delivery`，独立工作区 `RuanJianBei-final-delivery`。
- 历史集成验收使用 `b6f6f8718fce72ad9f339a2762cf85d229aa1555`。[该次验收和放行条件](release-acceptance.md)保留双站制品、浏览器、数据库和实际模型证据。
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
| I2 / V2 | `delivery/evolution-gate`：检索演化候选与管理界面 | [`75b0f95` 独立复验](evolution-review.md)通过 22 次关闭门禁、18 次历史保护、3 次生效策略关联保护及 Chrome 实际规则展示；逐笔合入至 `6f62409`。正式交付库仍须核对迁移种子与当前实际规则。 |
| I3 / V4 | `delivery/provider-dispatch`：ASR、视觉的配置派发 | [独立复验](provider-review.md)通过；已合入 `737323a`、`f107a53`、`7a05674`。百炼检查配置是否齐全；真实供应商与公开录音仍未放行。 |
| I4 / V6 | `delivery/licensed-showcase`：原创导游和静态发布 | [`7b3cb30` 独立复验](showcase-review.md#7b3cb30-独立复验2026-12-22)通过双站发布/回滚、只读和模拟口部动画，合入至 `422c3c6`；`35ab4fc` 独立通过展示名称及只读文案，合入 `4a12b83`。[通知候选 `4f40323`](showcase-review.md#第三方材料进展与独立阻断)通过实际随包材料、旧 `current` 升级/回滚、新格式缺项拒绝及旧 SW 复验，整体合入 `b6f6f87`。 |
| I5 / V5 | `delivery/frontend-dependency-fixes`：锁文件及版本约束 | [独立复验](frontend-dependency-review.md)通过，已合入 `80513cf`。干净安装、310 项测试和双站构建通过；生产图审计 0 项，现有 glTF CLI 开发链余 4 项 moderate。 |
| I6 / V8 | `delivery/public-error-privacy`：错误与旧发布状态 | [`553998c` 独立复验](error-privacy-review.md)关闭旧断言阻断，127 项定向及 51 项 I2/I8 交叉检查通过；逐笔合入至 `f30bb66`。 |
| K1 / I7 / V9 | `delivery/managed-index-startup`：发布到检索的索引代际 | [独立复验](knowledge-index-review.md)的 BGE/Chroma 生命周期通过；`4774cb6`、`e713283` 已合入。首次发布走回退，首次向量索引必须显式重建。 |
| P2 / P3 / V7 | 双站浏览器与脚本 | [实际流程](product-acceptance.md#p2本机真实应用与隔离数据库2026-12-21)：PostgreSQL、合成 DOCX 导入与发布、游客可见及数据库回退问答。[流式断言返修](browser-smoke-review.md)通过独立离线复验，已合入至 `e1e7d4d`。 |
| P4 | 管理端导入/发布和游客行程确认 | [`b6f6f87` 已发布双站 + NGINX](product-gateway-worker-acceptance.md#b6f6f87-同-sha-已发布制品回归)通过真实 DOCX、本机 OCR、管理 UI 编辑发布、游客同版本引用、独立 worker 完成合成行程及 version 3 读回。 |
| D3 / Q3 / R4 | 安装、历史 schema、真实模型对照 | [干净 macOS 安装](deployment-audit.md#d3-复验macos-后端干净安装成功)及导入通过；[W02](postgres-acceptance.md#w02-历史对照复验)四项通过；[固定 BGE/Chroma 对照](research-method-and-evidence.md)已落盘，未观察到重排改善。 |
| I8 | `i8-error-privacy`：知识导入和理解的错误边界 | [`783e6a8` 独立复验](knowledge-import-privacy-review.md)通过 89 项及 worker、OCR、旧 `stage` 探针；逐笔合入 `f9f5ee4`、`b5451ad`。 |
| I9 | 百炼 ASR/TTS 错误边界 | [`09f7745 → 03ba040` 独立返修复验](provider-error-privacy-review.md)95 项及并发、取消、真实日志配置探针通过，逐笔合入 `d7c3aef`、`32da4c3`。保留 TTS 200 非音频问题记录；公开录音和生产出站未放行。 |

`620705c` 已在集成分支历史中；浏览器双移动视口已确认核心地图全屏行为，不重复移植。外网瓦片、手机真机、现场地图信息仍未验收。独立的[创新证据复核](research-review.md)确认当前只支持场景机制说明，没有可用于申报真实用户收益或模型准确率的量化结果。

## 发布门槛

1. 游客能在浏览器打开数字人导览、读取景点并完成问答或导览流程；管理者能完成资料导入、审核、发布，并在游客端观察到发布输入的可追溯证据。
2. 运行时凭据由环境提供。管理员、游客与不同景区的数据边界按正常授权和拒绝路径验证。
3. 在隔离环境复现安装、数据库迁移、构建与启动；记录操作系统、依赖和真实供应商的可用范围。
4. 创新主张须能定位到当前提交的真实组件、对照条件、数据、逐例结果与失败。受控合成评测和模拟服务仅作为工程回归；离线证据不能替代真实游客结论。
5. 实施人不得作为唯一验收人。未通过项写明影响、负责项和复验条件；未运行的场景不标为通过。
