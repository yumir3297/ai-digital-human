# 宁灵 · 晨雾庭院实现报告

## 实拍庭院版

- `frontend/src/assets/guide-page.css` 在庭院模式按视口方向选择石径/月洞门实拍 WebP。桌面保留导览和讲解两翼；竖屏把月洞门安排在人物右侧，给头像留深色树荫。照片请求失败时仍有纯色底和交互。
- `frontend/src/components/courtyardScene.js` 用透明受影平面把方向光产生的投影叠到石径上，保留两脚软接触影。删去人工亭廊、池水、地坪与远山几何。投影与 VRM 姿态同步，照片机位固定。
- `frontend/src/components/courtyardLighting.js` 采用左前上方主光、低强度冷补光和半球环境光。降低发材质的自发光、MatCap 和边光；肤色与衣料仅调整运行时 MToon 参数，眼、眉、口仍用原材质。Legacy 同画布恢复参数及投影开关；卸载移除庭院组并释放阴影贴图、平面和材质。
- 管理员背景保持优先。Canvas 2D 不可用时跳过软接触影，实拍背景与 GPU 方向影仍可用；庭院整体初始化失败保持既有 legacy 回退。

## 首版归档

实验入口为游客页 `/tourist`；`/tourist?stage=legacy` 可切换原舞台。后台存在自定义游客背景时，继续显示该背景。切换舞台复用同一个宁灵实例和画布。

| 位置（相对仓库根目录） | 职责 |
| --- | --- |
| `frontend/src/components/courtyardScene.js` | 真实三维青石地面、飞檐亭廊、岸边植物和软接触阴影；管理舞台几何、材质和纹理寿命。 |
| `frontend/src/components/courtyardVista.js` | 一次性绘制天空、山脊、岸线和雾层，作为远处平面；水面也使用静态纹理。 |
| `frontend/src/components/courtyardLighting.js` | 暖主光、冷色半球补光、弱后缘光；按皮肤、发丝、衣料调整 MToon，并可恢复原参数。 |
| `frontend/src/components/ThreeAvatar.vue` | 舞台切换、镜头和输出参数；沿用原有 VRM、动作、表情、音频分析和口型更新。 |
| `frontend/src/views/tourist/ChatView.vue`、`frontend/src/assets/guide-page.css` | 自定义背景优先和旧舞台回退；竖屏、桌面舞台构图及交互颜色。 |

环境保持静态：灯光、透视、遮挡和远雾负责纵深；无新粒子、后期辉光、实时阴影图或镜头动画。此阶段继续验证人物现有动作和讲解，未增加环境动态。

本地运行：`cd frontend && npm run dev:tourist`。生产构建：`cd frontend && npm run build`。截图与盲审见 [VISUAL_REVIEW.md](VISUAL_REVIEW.md)，实测范围与费用见 [ACCEPTANCE_REPORT.md](ACCEPTANCE_REPORT.md)，参考及许可见 [REFERENCE_USAGE.md](REFERENCE_USAGE.md) 与 [ASSET_LICENSES.md](ASSET_LICENSES.md)。
