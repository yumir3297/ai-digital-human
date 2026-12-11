# 宁灵 · 晨雾庭院实现报告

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
