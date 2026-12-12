# 园林氛围与按钮分组

## 改动

- 默认园林增加带文字的「园林音乐」开关：初始关闭，点击后才请求 MP3。录音、讲解、安全暂停或页面隐藏时让出音频；条件解除后只恢复用户已开启的音乐。关闭音乐会取消尚未完成的媒体加载。管理员自定义背景优先；Legacy 不启用园林氛围。
- 一只小型 SVG 蝴蝶约每 20 秒在边侧短暂飞过，完整一次约 3 秒，避开面部和主操作；遵循系统「减少动态效果」，在录音、讲解或安全暂停时也隐藏。
- 青绿色圆角矩形是导览工具，暖棕色胶囊是讲解辅助和文字记录，深灰按键是拍照与键盘；居中的浅色语音键保持主操作。手机维持四入口单排，以保留人物画面和操作空间。

音乐是本地合成的 28 秒拨弦循环（112,448 B），蝴蝶为内联绘制，无外部采样或贴图。资产费用 0 元；模型未购买或充值，OpenCode Go 实际结算未核实。

## 截图与独立审查

[桌面](screenshots/atmosphere-desktop.png) · [竖屏](screenshots/atmosphere-mobile.png) · [短横屏](screenshots/atmosphere-landscape.png) · [窄屏](screenshots/atmosphere-narrow.png) · [蝴蝶飞行帧](screenshots/atmosphere-butterfly.png)

MiniMax M4 和 Claude Haiku 5.5 分别审查了布局与融合。综合采用带标签的音乐开关、单只蝴蝶避开人物面部、按用途分组并保留语音主键。DSF 实现氛围组件；独立只读复核发现慢请求在关闭后仍可能完成并显示失败提示，已修复并复测。

| 最终截图评分 | 构图 | 光影 | 融合 | 控件层级 | 总分 |
| --- | ---: | ---: | ---: | ---: | ---: |
| MiniMax M4 · 桌面 | 20 | 14 | 13 | 20 | 67 |
| Claude Haiku 5.5 · 桌面 | 19 | 15 | 14 | 19 | 67 |
| Claude Haiku 5.5 · 竖屏 | 18 | 15 | 14 | 18 | 65 |

视觉目标 85/100、光影和融合各 20/25 均未达到。两位评审都指出人物光向偏平、与地面的接触感不足，以及人物轮廓和实拍纹理之间的落差。

## 验证

- Chrome 驱动的四个视口通过；验证了打开前无媒体请求、开关、安全暂停与恢复、延迟请求关闭、404 提示、减少动态效果与 Legacy。
- 既有全幅布局、管理员背景、无 Canvas 2D、Legacy、图片失败降级、宽屏地图和虚拟麦克风安全暂停回归通过；游客端和管理员端构建通过。真实语音服务与手机实机未验收。

Apple M5、Chrome Headless（ANGLE / Apple Metal），本地 Vite 与固定游客 API 响应。开启音乐（测试浏览器静音输出）并保留蝴蝶动画，等待 VRM 就绪后连续采集实际渲染帧。FPS 根据第一帧至末帧的跨度计算，移动一栏是同一台 Mac 上的触控及 DPR 模拟。

| 视口 | 帧跨度 | 平均 FPS | 帧间隔 P95 | 原始记录 |
| --- | ---: | ---: | ---: | --- |
| 桌面 1440×900，DPR 1 | 60.55 s | 60.00 | 17.8 ms | [CSV](measurements/atmosphere-active-desktop.csv) · [摘要](measurements/atmosphere-active-desktop.json) |
| 移动模拟 390×844，DPR 3 | 60.67 s | 60.00 | 18.2 ms | [CSV](measurements/atmosphere-active-mobile.csv) · [摘要](measurements/atmosphere-active-mobile.json) |

CSV 中的 CPU 提交时长不等于 GPU 帧时间；移动模拟结果不能替代低端手机实机验收。

## 半身构图与收起音乐入口

[桌面 1440×900](screenshots/portrait-desktop.png) · [竖屏 390×844](screenshots/portrait-mobile.png) · [窄屏 320×568](screenshots/portrait-narrow.png) · [短横屏 844×390](screenshots/portrait-landscape.png)

默认园林用接近平视的半身镜头，保留头肩、表情和腰部衣饰，上裙在操作区前淡出。桌面人物中心落在约 45% 屏宽，右侧留给月洞门；竖屏居中，窄屏按舞台宽高比拉远镜头，为肩部和动作留出空间；短横屏沿用左操作、右人物。裁切与淡出只作用于 3D 舞台，字幕保持清晰。管理员背景和 `?stage=legacy` 维持原镜头。

音乐缩为右上角的小音符，保留 44×44 CSS 像素热区、键盘焦点、屏幕阅读器名称与开关状态。初次不加载音频，以及播放中暂停、恢复和失败提示的规则保持不变。

四种视口已截图检查；音乐请求、开关与恢复，减少动态效果、管理员背景、Legacy 往返、讲解口型和安全暂停的浏览器回归均通过。游客端与管理员端构建通过。

两组独立复核认可眼部附近的构图位置，均认为竖屏双臂与屏边的留白有限。桌面对人物大小的意见相反。最终保留平视腰部构图，优先保证表情与口型清楚，并让月洞门、姓名及操作区分别保有空间。

| 半身版评分 | 构图 | 光影 | 融合 | 控件层级 | 总分 |
| --- | ---: | ---: | ---: | ---: | ---: |
| MiniMax M4 · 桌面 | 20 | 17 | 16 | 20 | 73 |
| MiniMax M4 · 竖屏 | 19 | 17 | 16 | 20 | 72 |
| Claude Haiku 5.5 · 桌面 | 19 | 17 | 16 | 18 | 70 |
| Claude Haiku 5.5 · 竖屏 | 15 | 16 | 15 | 17 | 63 |

半身版仍未达到总分及光影、融合目标；本轮调整的是构图与音乐入口。

同一台 M5 Mac、Chrome Headless，开启音乐与动画复测：桌面 60.52 秒、移动模拟 60.55 秒，平均均为 60.00 FPS，帧间隔 P95 分别为 17.4 和 17.3 ms。[桌面 CSV](measurements/portrait-active-desktop.csv) · [移动模拟 CSV](measurements/portrait-active-mobile.csv)。手机实机未测。

## 首访提问与人物光影

[竖屏](screenshots/starter-mobile.png) · [桌面](screenshots/starter-desktop.png) · [短横屏](screenshots/starter-landscape.png) · [窄屏](screenshots/starter-narrow.png) · [同机位光影对照（左旧右新）](screenshots/lighting-comparison.jpg)

### 需求与实现

- 参考 [National Gallery 虚拟导览](https://www.nationalgallery.org.uk/visiting/virtual-tours) 的任务式入口和 [Material 3 Chips](https://m3.material.io/components/chips/overview) 的建议标签。园林页只给一条可直接发出的示例，使用现有青绿控件配色、低于语音主键的视觉权重，复用原生按钮和现有常用提问链路。
- 读取「展示素材 → 常用提问」中第一条非空配置。无问题就不显示；用户开始提问后收起。输入框、工具或记录面板打开时隐藏；录音、识别或讲解占用时不能发送；安全暂停时隐藏。键盘激活后焦点转到「文字记录」或由已有对话框接管。保持原请求、路线确认、文字记录和错误回退逻辑。
- 人物光影对照固定相机和姿态。降低环境填充与发边高光，拉开脸颊亮暗，保留眼、眉、口材质和口型。设置只用于默认实拍园林，Legacy 恢复旧材质。

### 独立视觉复核

两组复核都看到发边更收敛、眼口仍可见；面部光向改善细微，人物与背景树荫尚未完全融合。「可以问」未抢语音主键，但竖屏已有多层操作，标签与辅助按钮略密。

| 评审 | 视口 | 构图 | 光影 | 融合 | 层级 | 总分 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| MiniMax M4 | 桌面 | 21 | 17 | 17 | 21 | 76 |
| MiniMax M4 | 竖屏 | 20 | 18 | 18 | 20 | 76 |
| Claude Haiku 5.5 | 桌面 | 20 | 17 | 18 | 21 | 76 |
| Claude Haiku 5.5 | 竖屏 | 21 | 18 | 19 | 22 | 80 |

视觉 85/100、光影和融合各 20/25 的目标仍未达到。独立评分基于截图，不能替代动态观感。

### 功能验收

Chrome 四视口检查通过；浏览器固定响应验证了后台配置顺序与空项、80 字长问题、安全暂停、手动提问后收起、键盘单次发送与焦点回落、答复可在文字记录查看、接口失败回退，以及管理员背景和 Legacy。既有布局、语音口型、音乐和虚拟麦克风安全暂停通过回归；游客端与管理员端均构建通过。真实后端和手机实机未验收；无新增素材采购。

独立 DSF 代码盲审后补验：80 字问题在 320px 触屏完整换行，发送前可读全文；焦点停在标签时，如遇安全暂停则移到安全提示，切换出园林舞台时回到「文字记录」。两项修复及首访回归已用 Chrome 验证。

同一台 M5 Mac、Chrome Headless，开启音乐与动画：桌面 60.57 秒、移动模拟 60.67 秒，平均均为 60.00 FPS，帧间隔 P95 分别为 17.4 和 18.3 ms。[桌面 CSV](measurements/starter-active-desktop.csv) · [移动模拟 CSV](measurements/starter-active-mobile.csv)。

## 渐变卡片与折叠

[竖屏](screenshots/fold-mobile.jpg) · [桌面](screenshots/fold-desktop.jpg) · [短横屏](screenshots/fold-landscape.jpg) · [窄屏](screenshots/fold-narrow.jpg) · [讲解辅助](screenshots/fold-mobile-assist.jpg) · [景点探索](screenshots/fold-mobile-tool.jpg) · [文字记录](screenshots/fold-mobile-transcript.jpg) · [拍照识景](screenshots/fold-mobile-vision.jpg)

- 「数字人导览」改为浅色字、亭阁线条图标和局部渐隐底衬；「宁灵」继续作为舞台主标题。底部按钮共用向实景渐隐的墨绿底衬，四个导览入口仍带文字，浅色语音键保持最高操作层级。
- 展开态使用同系浅青渐变，保留足够的内容对比度。讲解辅助在原位展开；手机上的景点探索等使用底部面板，短横屏留出左侧舞台空间。地图保留现有视口策略，桌面可以同时打开地图和情境导览。
- 模态面板打开时收起辅助、服务菜单与键盘面板；文字草稿保留。面板内提供「收起」，支持 Escape 和原生模态背景点击退出，关闭时将键盘焦点交回入口。安全暂停继续显示安全内容。系统减少动态效果时跳过淡入，减少透明度时改用实底。
- Chrome 四视口通过。覆盖面板切换、Escape、背景点击、焦点、草稿、减少动态和透明度、首访提问、音乐、管理员背景、Legacy 与虚拟麦克风安全暂停。游客端和管理员端构建通过。测试使用固定 API 响应；真实后端与手机实机未验收。

渐变与折叠版第一次复测（末轮微调字号和面板底色前），M5 Mac、Chrome Headless 开启音乐与动画：桌面 60.55 秒、移动模拟 60.62 秒，平均均为 60.00 FPS，帧间隔 P95 分别为 17.5 和 18.1 ms。[桌面 CSV](measurements/fold-active-desktop.csv) · [移动模拟 CSV](measurements/fold-active-mobile.csv)。

最终截图由 MiniMax M4 与 GPT-6.3 Astra 独立评分。两方都认为顶部标题清晰、展开面的「收起」容易找到。首轮意见后加大竖屏标题和桌面控件字号，加实展开面底色，消除文字记录下方的控件残影。

| 评审 | 视口 | 构图 | 光影 | 融合 | 层级 | 总分 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| MiniMax M4 | 桌面 | 22 | 21 | 21 | 22 | 86 |
| MiniMax M4 | 竖屏 | 21 | 20 | 20 | 19 | 80 |
| GPT-6.3 Astra | 桌面 | 23 | 21 | 22 | 22 | 88 |
| GPT-6.3 Astra | 竖屏 | 24 | 22 | 23 | 23 | 92 |

四项光影、融合评分均达到 20/25；MiniMax 的竖屏总分低于 85。其主要意见是底部渐变和四行控件挤占裙摆，Astra 指出人物受光仍比园林树影均匀。评分仅针对截图。无新增素材采购，模型未购买或充值；实际模型结算未核实。
