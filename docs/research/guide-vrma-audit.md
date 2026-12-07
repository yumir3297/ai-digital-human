# 数字人开源动作库审查

## 推进计划与验收边界

项目基线为 `0135aef058230a63dc3e2026f1df8a10046155ca`。下表中的“通过”必须有命令、版本、环境和结果；资源存在、静态解析成功和真实人物播放是不同证据等级。各阶段按可独立审查的结果提交，不为凑数量声称通过。

| 阶段 | 交付与验收门槛 | 当前状态 |
|---|---|---|
| 0 现状及基线 | 固定远端版本，保护原工作区；检查实际依赖、模型、功能、许可；基线启动/构建记录 | 已建立独立基线和实现工作树；基线双端构建通过，启动和实时性能待测。 |
| 1 调研和版权 | Hanami 与 Open-VRMA 指定 revision、实际文件和逐来源许可；选定 5–8 个文件及来源 | 上游调查已完成；六个 Overte 候选已下载，尚未完成运行时和视觉验证。 |
| 2 最小接入 | 至少 5 个授权清晰动作经现有 VRM 实际加载并逐个可见播放；核查骨骼、缩放、穿模、服饰、口型、表情、视线、回位和中断；提供复现步骤、单测和双端构建 | 实现中。Node 解析、动画采样和构建不能替代浏览器中的可见播放及人工观察；不得据此宣布最低验收通过。 |
| 3 资源库 | 小范围候选建立固定 revision、原始路径、体积、摘要、许可和实测状态；实际筛出 20–40 个才称进阶达标 | 初期 6 个为候选，不代表均适合业务；20–40 个未完成。 |
| 4 编排 | 证明原有淡入淡出及中断恢复满足新增动作，检查同骨骼覆盖和连续切换；只在实测不满足时局部修改 | 既有代码已检查，新增动作的切换仍待实测；不以存在平滑权重公式替代视觉验证。 |
| 5 导游场景 | 使用真实存在的交互/语音状态，语义意图必须有可追溯输入；目标方向缺失时不自动指向 | 规范已查阅；动作意图接入尚未实现，未获视觉确认的动作仅手动预览。 |
| 6 对比与发布 | 同设备、浏览器、模型和固定场景分别记录加载、FPS/帧时间、内存、资源量、人工观察、语音表情回归；通过后按阶段提交并推送独立分支 | 基线构建通过；运行时指标、人工视觉与语音回归未测，未提交、未推送。 |

**最低验收边界：** 能解析、加载或骨骼发生变化只能证明技术兼容的一部分，不能等同“动作自然、服饰合适、五个动作可用于导游”。需要真实浏览器里逐个播放并逐项记录观察；连续语音/口型、表情与视线回归需要可运行的完整测试环境。缺少任何一项时保留可复现的最小成果并标注阻塞，不推送为已验收成果。

**发布边界：** 原工作区及其未提交内容不纳入；不提交密钥、依赖缓存、构建产物、模型或许可不明文件。本项目线上基线既有模型元数据禁止再分发，因而不新增模型文件；外部部署和已有文件的授权仍由项目方确认。只将通过审查的新增内容推到对应主仓的独立功能分支，不强推或直接改写默认分支。

**性能边界：** `npm ci --prefer-offline` 后，同一台 Windows 机器（Ryzen 7 6800H；Radeon Graphics / RTX 3060 Laptop GPU；Node v24.14.1）上，基线 `npm run build` 游客端与管理端均通过，输出文件总大小分别为 29,490,341 和 31,448,535 字节（含复制的公共资源）；安装时报告 16 个依赖审计项（1 low、4 moderate、10 high、1 critical），构建有大包警告。这不是运行时 FPS 或内存基线。后续对比须注明实际浏览器、渲染器、视口、模型、固定文本与操作步骤；无法测量的指标保留空白并说明原因。

## Phase 0：线上基线

以 GitHub 主仓 `yumir3297/ai-digital-human`（本地 `origin` 的旧地址仍可重定向）默认分支 `master` 的 `0135aef058230a63dc3e2026f1df8a10046155ca` 为基线。独立的 `frontend/main` 停在 `7b41a9911a62550738a7d187d6526723f5161eaf`，不作为实施基线。原工作区 `feat/emotion-recall` 在 `7877412`，有大量未提交文件、无暂存改动，与线上主线的独有提交分别为 15 和 526；已单独创建开发工作树和基准工作树，未将本地未提交内容纳入。

| 检查项 | 基线源码或实物 |
|---|---|
| 构建 | 游客端与管理端分开构建；锁文件实装版本 Vue 3.5.35、Vite 7.3.3、Three.js 0.184.0、`@pixiv/three-vrm` 和 `@pixiv/three-vrm-animation` 均为 3.5.4。 |
| 模型 | 直接读 `frontend/public/models/` 四个 GLB 容器内的 `VRMC_vrm`：`hanfu.vrm`、`hanfu-small-sleeves.vrm`、`male-guide.vrm`、`林二女.vrm` 均为 VRM 1.0，均登记 54 个人体骨骼；元数据为 `onlyAuthor`、`allowRedistribution: false`、`modification: prohibited`。只使用现有文件做本地验证。既有线上资产的使用或部署授权需由项目方复核；不纳入本次新增提交或另行打包发布。 |
| 动作 | `frontend/public/motions/` 根目录含 39 个 VRMA、18 个 GLB。`ThreeAvatar.vue` 使用官方加载器解码 VRMA，再在归一化骨骼上采样旋转；不是 Mixer 驱动的双动作叠加。已有动作缓存、优先级、冷却、状态候选、淡入淡出和中断后的姿势回收。会忽略根位移、表情和 `lookAt` 轨道，不能把世界行走片段直接视为场景位移。 |
| 功能隔离 | 语音时间轴和音频能量参与口型；表情/眨眼通过 VRM 表情管理器；视线由 `vrm.lookAt.target` 及自然状态逻辑驱动。动作用旋转轨道不等于眼神连续：头颈运动会改变观感，切换时仍需测视线。 |
| IK 与已知问题 | 已有若干 Blender 离线 IK 手势，未在当前动作播放路径看到通用运行时 IK 或袖口碰撞求解。原 `CREDITS.md` 记录了讲解时宽袖交叠、部分腕部姿态不合适等已有问题。 |
| 许可 | 仓库根目录未发现项目许可文件；`frontend/public/motions/CREDITS.md` 已按来源维护 TK256 MIT、Quaternius CC0 和本地预演说明。不假定无根许可的项目可以直接引入 AGPL 衍生代码。 |

## Phase 1：上游实物和许可

| 项目与固定版本 | 实际文件和分类 | 使用结论 |
|---|---|---|
| [Hanami `5cf4afa`](https://github.com/Undi95/Hanami/tree/5cf4afaac1ad8499d0890101a7c93762bf1dc8b0) | Git 树实数 166 个 VRMA：根目录 151，`vrma/extra/` 15。其 [动作 NOTICE](https://github.com/Undi95/Hanami/blob/5cf4afaac1ad8499d0890101a7c93762bf1dc8b0/vrma/NOTICE.md) 拆分为 126 个 Overte、38 个 Rocketbox、2 个 Quaternius。可定位待机、讲话、点头、左右张望式思考、听众姿态、指向、挥手及转身；`rb-listen*` / `rb-wave*` 是 Rocketbox，不标成 Overte。 | 只根据逐项来源采用已转换动作；代码的 AGPL-3.0 与动画资产许可不能混用。预备动作 `extra/point.vrma` 上游未进入播放池，本项目也不按文件名认定适配。 |
| [Open-VRMA `9c72828`](https://huggingface.co/datasets/Sanami/open-vrma/tree/9c72828e908cc314200a9abff7e2dffcc7a47208) | 固定 revision 的文件清单和 `catalog.jsonl` 分别计为 2,749 个 VRMA 和 2,749 行：CMU 2,503、KayKit 159、Quaternius 87。索引分类含手势 315、待机 47、步行 837，以及舞蹈、跑跳、坐姿、运动等。`catalog.csv`、`catalog.parquet` 与逐文件 `.motion.json` 也实际存在。 | 先用目录筛 `kind`、`duration`、`loopable`、`bodyParts`、`locomotion`、`rootMotion` 和业务语义，再取目标 sidecar 与 VRMA。时间、语义标签、姿势和相位可能是自动估计。Quaternius、KayKit 和转换/元数据为 CC0；CMU 原始动作许可仍适用，禁止直接转售（含转换后），保留来源致谢。示例 `cmu/111_37.motion.json` 确认 `Wave`、2.67 秒、原始 BVH、`LicenseRef-CMU-Mocap`；并非整个数据集都是 CC0。 |
| [Overte `c06508d`](https://github.com/overte-org/overte/tree/c06508dfa2adb1db9e52350247e1a1177df3d0fe) | `interface/resources/avatar/animations/` 有 127 个 FBX，该仓无 VRMA。已核对 Hanami 转换的原始 `idle.fbx`、`talk_armsdown.fbx`、`emote_agree_headnod.fbx`、`idle_once_lookaround.fbx` 和 `emote_point01_all.fbx` 均存在。该路径版权由 Hanami NOTICE 给出，Overte 根许可也明确指出第三方组件另有条款。 | 复用 Hanami 的已转换文件，不把 FBX 转换流程变为运行依赖。参考 Overte 原始 Apache-2.0 数据/实现时保留原版权和许可。 |

Open-VRMA 可用 `.../resolve/<revision>/catalog.jsonl` 只读目录（不下载全部动作），选中后用 `.../resolve/<revision>/<file>` 和相邻 `.motion.json` 分别取单个文件。建议索引保留固定版本、上游路径、大小、摘要、原始来源、估计元数据与实测状态；未知字段保持为空。现有 Quaternius 转换已经覆盖基础待机和讲话，避免仅为换来源重复引入同动作。Mesh2Motion、BoneDry、Forma 暂不展开：当前可直接使用 VRMA，不应为了预演引入重定向或生成依赖。

## Phase 4–5：编排与导游场景决策

Hanami `vrma/transitions.json` 实读 `machines` 数组 34 项，其 `etats` 合计 165 项；每项记录条件、目标状态、源帧窗口、循环、淡入与插值类型。它是 Overte `interface/resources/avatar/avatar-animation.json` 的 Apache-2.0 导出，不是本项目可直接执行的配置。Hanami `vrmStage.ts` 实际使用 `AnimationMixer` 和 `setEffectiveWeight`，为候选记住前次选择；`fades.ts` 区分基础动作、手势、转向和走停曲线；`legIk.ts` 有两骨骼腿部 IK 与极向量过渡，`jointLimits.ts` 实现摆动/扭转及铰链约束，`gaze.ts` 包含随机注视变化与微扫视。这些移植代码受 Hanami 根许可约束。Overte `AnimStateMachine.cpp`、`AnimBlendLinearMove.cpp`、`AnimInverseKinematics.cpp` 是相应原始参考。当前站姿导游已有手势淡入淡出和中断恢复，不整套接管视线或引入移动图；后续若有加入长时讲话基底的需求，先测骨骼所有权和连续过渡。

[GB/T 15971—2023](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7EB3A3260704E318F6C8AA102B300EC8) 第 4.2.1.2 条要求合理使用体态语言。[旅游景区讲解服务规则](https://zwgk.mct.gov.cn/zfxxgkml/hybz/202607/W020260708571069827374.pdf) 第 5.5 条提出引导游客关注讲解对象、保持讲解与游览节奏一致。它们是场景选择依据，不是数字人符合标准的认证，也没有指定某个手势动画。建议使用当前前端语音和交互阶段作为硬条件：问候、正在听、正在播报、打断、收尾。讲解段落可选用可靠的语义意图，但不按单关键词触发；无可用目标位置和空间坐标变换时不自动指向。资源层按角色服饰许可名单、姿势和冷却去重，程序仍负责优先级、中断及取消。当前未验证服饰的新增动作只做预演。
