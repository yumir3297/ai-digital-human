# 灵山入境 3D 功能导览入口 — 前期调研与艺术设计方案

- **独立开发分支**：`feat/antigravity-3d-portal`
- **交付基线**：`release/competition-rc` (`0ad5f67a51426f30a73e8060e757990f10929401`)
- **独立预览路由**：`/portal-3d`（默认不改变 `/` 指向 `/tourist`，可通过 `VITE_ENABLE_PORTAL_3D_HOME=true` 受控启用首页接入）
- **技术栈**：Vue 3 + Three.js `0.184.0` + Custom GLSL + Procedural PBR Canvas Textures（零额外第三方重量依赖、零外部 CDN 依赖）

---

## 1. 核心参考与技术提炼

| 参考来源 | 提取的核心视觉/工程规律 | 本项目采用方式 |
| --- | --- | --- |
| `experiment/minimax-scene` (`LEARNING_AND_IMPLEMENTATION.md`, `VISUAL_REVIEW.md`, `ASSET_LICENSES.md`) | 明确 `NeutralToneMapping` 色彩保真与 sRGB 管理；严控资产许可（区分 `licensed` 与 `internal` 构建）；重视移动端 390×844 构图与 30+ FPS、组件退出时完整释放 WebGL 资源 | 延续 `ACESFilmic` / `Neutral` 实测比对；100% 原创程序化几何与材质确保 `licensed` 构建零泄漏；退出 `/portal-3d` 时同步 `dispose` 与释放上下文 |
| Bruno Simon (`bruno-simon.com` / `folio-2025`) | 将功能直接融入三维世界；暖阳冷影的统一色调；以场景焦点为中心的距离雾/大气透视；风动植被与阻尼镜头 | 5 个功能入口分别锚定灵山核心地标；主光暖金+阴影冷青；远景三重山脉平滑溶入晨雾；InstancedMesh 植被风动着色器 |
| PartJava (`partjava.com`) | 开场镜头穿越前景进入全景的仪式感；平滑缓动曲线与选择后的空间推进切换 | 四段式镜头编排（入境→揭示→交互→推进转场），支持随时跳过与重播 |
| Japanese Garden (`orlandocarnate/japanese_garden`) | 东方园林的水面反射、石桥建筑群层次与安静留白 | 五明桥、香水海倒影与祥符禅寺/五印坛城的滨水构图 |
| Stylized Components / Three-Stylized (`three-stylized`) | 实例化植被、风吹摆动 GLSL、轻量化风格水体与清晰释放 | 450+ 株 `InstancedMesh` 江南松柏/菩提树 + 顶点风动着色器；自定义 GLSL 水面波纹与菲涅尔反射 |
| 无锡灵山胜境真实建筑与地形资料 | 背靠小灵山、南临太湖的南北中轴线：五智门/五明桥 → 九龙灌浴 → 登云大道 216 级台阶 → 88 米青铜灵山大佛；东侧灵山梵宫（五座金顶华塔）与湖心五印坛城（白红藏式金顶）；西侧祥符禅寺 | 保留真实空间拓扑与建筑剪影辨识度，做艺术化尺度压缩与微缩山水化表达 |

---

## 2. 三套艺术方案内部比选

| 维度 | 方案 A：晨曦青绿山水立体画卷（采用） | 方案 B：暮夜禅灯金阁 | 方案 C：水墨白描极简沙盘 |
| --- | --- | --- | --- |
| 视觉冲击力 | 高：宋画青绿设色 + 金色晨光 + 碧水白雾，现场投影高亮清晰 | 较高：夜景戏剧性强，但竞赛强光投影易发灰死黑 | 中：意境雅致，但远观缺乏体量感与材质丰富度 |
| 景区契合度 | 极高：与灵山太湖晨雾实景及现有米白/黛绿/暖金游客端品牌色无缝衔接 | 中：与现有明亮宣纸色数字人导览页切换割裂 | 中高：抽象过度会削弱梵宫/坛城/大佛的材质辨识度 |
| 交互效率 | 极高：冷暖分层明晰，建筑剪影与留白天空便于放置空间标注 | 中：暗部发光体多，易与标注争抢焦点 | 高：对比纯粹，但地标色彩区分度弱 |
| 可实现性与性能 | 极高：程序化 PBR + 定制 GLSL + InstancedMesh，零外部大包体，60 FPS 桌面 / 30+ FPS 移动 | 中：需大量点光源或后处理辉光，移动端开销高 | 极高：开销最低但视觉完成度易显单薄 |

**最终选择方案 A**：以「**灵山入境 · 晨曦青绿山水画卷**」作为统一美学指导。

---

## 3. 空间布局与功能映射（复用后台 `touristSettings.modules`）

| 业务入口 | 目标路由 | 对应三维地标 | 空间位置与视觉角色 |
| --- | --- | --- | --- |
| AI 数字人导游（主入口） | `/tourist` | **灵山大佛 · 登云大道** | 北侧视觉制高点 `(0, y, -20)`，中轴收束中心 |
| 景点探索 (`explore`) | `/tourist?tool=explore` | **灵山梵宫** | 东侧台地 `(20, y, -2)`，五座金色华塔地标群 |
| 实时地图 (`map`) | `/tourist?tool=map` | **祥符览胜台 · 五智门** | 西侧高台与南门全景节点 `(-18, y, 6)`，俯瞰全园拓扑 |
| 智能路线 (`route`) | `/tourist?tool=route` | **九龙灌浴 · 游览金脉** | 中轴核心广场 `(0, y, 10.5)`，金色流动路线脉络枢纽 |
| 文化故事 (`quiz`) | `/tourist?tool=quiz` | **五印坛城** | 东南香水海湖心岛 `(20, y, 15.5)`，红白金顶藏式文化圣殿 |

所有模块名称、启用状态与排序均动态读取 `useVisitorConfig` / `useScenicBackground` 返回的 `touristSettings.modules`，无后台时自动回退至既有默认配置。

---

## 4. 性能与 WebGL 隔离策略

- **自适应画质**：依据设备像素比、视口与实时帧耗时自动在 `high` / `medium` / `low` 三档间调节 DPR、阴影分辨率、雾层与树冠实例密度。
- **单渲染上下文保障**：点击进入业务页面时，先完成推进镜头与柔和雾化转场，随即完整释放 `PortalCanvas` 的所有 Geometry / Material / Texture / RenderTarget、取消 `requestAnimationFrame` 并主动释放 WebGL 上下文，确保与 `/tourist` 页面的 `ThreeAvatar` VRM 渲染零竞争。
- **降级与无障碍**：支持 `prefers-reduced-motion`；WebGL 不可用或初始化异常时自动切换至具备完整导航能力的 `PortalFallback`。
