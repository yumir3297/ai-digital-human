# 数字人高级舞台：统一学习与实践路线
2026-12-10 | 本文为实验分支的主阅读入口，整合 RESEARCH.md 及后续场景、光影讨论；旧文档保留为历史记录。本文优先级覆盖旧文档的阶段建议。

## 0. 目标与边界
在现有 Vue 3 + Three.js + VRM 中实现一套具有高贵、温润、精致气质的数字人舞台。第一套满意后才尝试复用第二套，最多三套。不建设通用编辑器、生产流水线或新框架。以实际截图和移动端体验为准，不以技术数量为准。东方庭院是候选，不是已确认主题。

## 1. 学习材料筛选：只保留高价值原始入口
以下为此前调研候选，尚未逐库运行、锁定版本或审计完整许可；学习与复制是不同权限。
|核心来源|必须学习的内容|产出与复用边界|
|---|---|---|
|[Bruno Simon Folio](https://bruno-simon.com/) / [源码](https://github.com/brunosimon/folio-2025)|统一色彩、空间层次、自然环境动态、整体艺术指导|截图标注与源码定位；不搬运整站或未经许可资产|
|[Japanese Garden](https://github.com/orlandocarnate/japanese_garden)|庭院构图、建筑植被布置、glTF、光照烘焙、水体|重点看预览及实际资源；许可未核实前仅学习|
|[Sakura City](https://github.com/Isk5434/sakura-city)|动漫场景材质、冷暖阴影、程序化纹理与几何|提取设计规律；核实实际 shader 与许可|
|[Stylized Components](https://github.com/cortiz2894/stylized-components)|风格化水体、草地、噪声、风动|仅移植必要底层 GLSL，不引入 React；核对许可|
|[Three-Stylized](https://github.com/Steve245270533/three-stylized)|独立 Three.js 植被、实例化、更新与释放|核对版本、API、许可后再复用|
|[AnimeVRM Engine](https://github.com/uemegu/AnimeVRM.engine)|VRM 人物与环境、镜头和材质综合参考|不引入整套引擎|
|[MToon 1.0 规范](https://github.com/vrm-c/vrm-specification/tree/master/specification/VRMC_materials_mtoon-1.0) / [three-vrm 源码](https://github.com/pixiv/three-vrm)|人物明暗、阴影色、轮廓光、MatCap、材质版本兼容|以本仓库实际安装版本及 VRM 版本为准|
|Three.js 官方 [色彩管理](https://threejs.org/manual/pages/color-management.html)、[色调映射](https://threejs.org/examples/webgl_tonemapping.html)、[接触阴影](https://threejs.org/examples/webgl_shadow_contact.html)、[阴影](https://threejs.org/manual/pages/shadows.html)|正确色彩空间、曝光、接地、低成本阴影|优先使用与现有版本兼容的实现|
|[Poly Haven Chinese Garden](https://polyhaven.com/a/chinese_garden)、[Poly Haven](https://polyhaven.com/)、[ambientCG](https://ambientcg.com/)、[Kenney](https://kenney.nl/assets)、[Quaternius](https://quaternius.com/)|HDRI、石木材质、风格化近景资产|逐项确认许可、作者、尺寸；优先免费可分发资产|

其余参考不再作为必读：VRM Stage/Jev Stage 的主题化舞台、三点布光、慢镜头；VRM Studio 的同一三维空间与 UI 投影；专业虚拟舞台的透视、尺度与主体优先；复刻项目的 shader 技术分析；其他素材平台的逐项许可原则。保留这些结论即可，除非核心来源不足才回查。全景图可旋转但不能提供真实平移视差；HDRI 对 MToon 的效果需验证；RectAreaLight 不应假定支持 MToon。

## 2. ChatGPT 前期学习任务（先于付费模型）
A. 定位主线实际渲染入口、依赖版本、VRM 材质类型、灯光、相机、背景、渲染循环及资源释放；记录基线截图和性能。可用 rg --files frontend 与 rg -n 'WebGLRenderer|PerspectiveCamera|VRMLoaderPlugin|scene.background|scene.environment' frontend。不得凭 README 推断实际实现。
B. 按上表顺序学习实际视觉效果，再追溯源码：每个核心作品只提取与本项目有关的视觉机制、文件路径/行号或 commit、关键参数、依赖、许可、移动端成本。没有实际截图或源码证据就标为待验证，不伪造。参考截图不等于可分发资产。
C. 准备少量可用资源：已有模型优先，候选 HDRI 先用 1K 测光，另选合适分辨率背景；记录下载链接、许可、作者、文件体积。风格不匹配则改用风格化远景，不强行使用摄影背景。
D. 输出一份精简交接包：基线截图、目标参考、实际代码入口、素材清单、可复用模块及约束。MiniMax 不必重新扫描全部参考仓库。

## 3. 从美学到实现的唯一主线
### 3.1 人物单独布光与静态基线
先在中性背景隔离变量，不重建人物。确认 VRM0/1 与 MToon/PBR 材质。主光初始侧偏30–45°、仰角20–35°，弱补光保留层次，克制轮廓光，模拟环境反射；这些是试验起点，不是固定参数。避免均匀照亮、过曝、油亮塑料感和发光描边。
对 MToon 优先试验 shadeColorFactor、shadingShiftFactor、shadingToonyFactor；按实际 API 检查 giEqualizationFactor、matcapTexture、parametricRimColorFactor、parametricRimFresnelPowerFactor、outlineWidthFactor。皮肤柔和、头发高光有组织、服装与饰品材质有区分。不要将 PBR 的灯光响应强加给 MToon。保留原材质及回退方式。
### 3.2 静态场景构图
先做一套：候选现代东方庭院，初始黛青/玉青/米白/暖金，随人物服饰调整。竖屏优先，前景框景、中景人物与建筑、远景低对比环境；脸部背景简洁，字幕与交互留白。采用混合三维：真实近景与地面 + 2.5D 中远景或全景。只在需要遮挡、视差、接地时增加几何。参考 Bruno Simon 的整体色彩、Japanese Garden 的空间布局、Sakura City 的动漫材质。静态不满意，不加动画。
### 3.3 人物与环境统一
让主光方向、色温、阴影与背景一致；天空冷色补光、地面微弱暖色反射等按实际环境选用。脚底接触阴影优先，静态建筑用已有烘焙纹理或低成本模拟；不默认启用全屏 AO。对照 ACES 与 Neutral（若当前版本支持），校验 sRGB/线性色彩及最终输出，避免重复 gamma。人物材质、环境与 UI 不应被错误统一处理。保留脸部细节和自然肤色。
### 3.4 环境微动画与镜头
静态人工确认后才加入一至两项低干扰效果：水面、叶片、云或风。优先借鉴独立 GLSL / 实例化模块；不要为了使用参考库而增加特效。镜头稳定，微动可关闭，尊重 reduced-motion。Bloom、DOF 仅在截图对照有明确收益时启用，避免镜头光斑、色差、过量粒子。
### 3.5 实测、回归、复用
相同人物、视口、姿态下对照基线/布光/静态/最终截图；检查竖屏390×844及桌面。真实移动设备连续运行60秒，记录 FPS、帧时间、资源量、加载耗时、renderer.info。暂定约30 FPS、场景增量5 MB，按基线调整，不宣称已通过。回归语音、口型、动作、讲解、交互与组件销毁。必要时降 DPR、阴影分辨率、关闭后处理。第一套经用户满意后再尝试第二套，只抽取实际重复部分。

## 4. 分工与验收
ChatGPT/现有模型：源码审计、视觉与源码对应学习、资源准备。MiniMax：核心美学设计、构图、渲染实现及视觉迭代；模型版本、价格、图像输入能力执行前核实，20元仅为试验消耗目标。普通工程修复交回现有模型。API key 不入库。
验收以人物高贵感（柔和层次、精致材质、自然轮廓）、空间融合（光向、接地、透视）、主体优先（背景不抢脸和讲解）、移动端流畅为准。输出截图、变更文件、资源许可清单、实测数据、费用。未实际运行的外部参考与未下载资产均为候选，当前仅完成材料整合，不代表源码学习或开发已完成。
