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
