# 参考源码与视觉取舍

## 实拍庭院版：复用实景资产

对 Poly Haven 的 CC0 全景试投影，比较了亭池、月洞门与石径、白墙竹林等机位。亭池画面近处缺少可站立的路面；白墙竹林的高亮边缘容易与头部重叠。最终取石径与月洞门，两端分别取景，让鞋落在石径上，并将月洞门置于头像右侧。原图硬树影仍会影响角色与背景的融合，工程上使用低强度方向投影对齐主光方向。资产作者、许可证与处理参数见 [资产许可](ASSET_LICENSES.md)。

## 首版归档

以下提交为实际检视版本。第三方演示截图仅用于内部学习，不随分支分发。

| 来源 | 视觉机制与源码依据 | 对本场景的作用 |
| --- | --- | --- |
| [Bruno Simon Folio](https://github.com/brunosimon/folio-2025/tree/70764a9)，Three `^0.187.0`；根许可为 MIT，`package.json` 写 ISC，资产未逐项授权 | 仓库 `static/social/share-image.png` 展现暖色前景、冷色水岸、统一远雾把车和各类资产纳入同一画面。`sources/Game/Fog.js` 以 `radialCenter/Start/End` 混合背景色，用 `fogNearRatio/fogFarRatio` 控制同色雾；`Trees.js` 对应独立树木 GLB。公开页采样时仍在启动。 | 把雾当作远景色彩过渡，降低远景对比以突出人物；不移植 WebGPU/TSL 或树木资产。 |
| [Japanese Garden](https://github.com/orlandocarnate/japanese_garden/tree/f42e267)，Three `^0.129.0`，`UNLICENSED` | 仓库成品图中，桥和河岸的对角线把视线引向门；`src/script.js` 把 `baked_japanese_garden.jpg`（sRGB、`flipY=false`）绑定给 GLB 的 `MeshBasicMaterial`，水面单独用着色器（`uWavesAmplitude` / `uColorOffset`）。 | 采用近处栏廊与远处水岸的空间节奏，环境明暗尽量静态；没有复制 GLB、烘焙贴图或着色器。 |
| [Sakura City](https://github.com/Isk5434/sakura-city/tree/de0f35e)，Three `0.184.0`，未找到许可 | 公开页观察到冷蓝背景和暖色樱花开场；三维场景以 `src/core/palette.js` 的暖日照/冷天光为准，`src/world/scene.js` 使用 `Fog(0xe9e2ee, 52, 215)`、太阳和半球光。其阴影纹理默认 2048，启动配置桌面可达 4096。 | 复用暖主光与冷补光的配色原则；固定镜头避免随玩家移动的大面积实时阴影。 |
| [Stylized Components](https://github.com/cortiz2894/stylized-components/tree/1cece0a)，MIT，Three `^0.182.0` / R3F `^9.5.0` | `public/assets/demos/demo-water.mp4` 的水面属于高振幅、高对比的动漫表现。`src/components/waterFloor/shaders/fragment.ts` 把世界坐标、`uTime` 与噪声扰动用于水面低频漂移；`WaterSparkles/shaders/fragment.ts` 用点精灵作镜面闪烁。 | 只选择平面水面层次的原理，避免噪声 Voronoi、点击波纹模拟和闪点；不引入 React。 |
| [Three-Stylized](https://github.com/Steve245270533/three-stylized/tree/8eb0dde)，MIT，Three `^0.185.1` | Grass Lab 实际页提供草密度、风向、风强视觉对照；`src/grass/GrassLayer.ts` 用 `InstancedMesh`、独立 uniforms 和生命周期；`src/grass/shaders.ts` 控制同一风场下的叶尖位移。 | 借鉴重复植被的批次复用和远近密度设计，不部署整片草地的顶点动画或影子。 |
| [AnimeVRM Engine](https://github.com/uemegu/AnimeVRM.engine/tree/0e676e3)，Three `^0.183.2` / three-vrm `^3.5.5`，未找到许可 | 实际演示有明确发边高光和强日光。`src/scene/Daylight.ts` 通过 `onBeforeCompile` 添加 `diffuseColor.rgb * uDaylight`，演示管线允许 HDR 溢出。 | 观察到强光可使脸与发高光失去细节；本项目用 MToon 参数和低强度光源，避免移植 HDR/Bloom 或字符串改 shader 的做法。 |
| [MToon 规范](https://github.com/vrm-c/vrm-specification/tree/94e82dd/specification/VRMC_materials_mtoon-1.0) / [three-vrm](https://github.com/pixiv/three-vrm/tree/52e0060)（MIT） | 规范着色坡道说明：`shadingShiftFactor` 移动交界，`shadingToonyFactor` 控制坡道宽度；`mtoon.frag` 把 MatCap 加到边光。按本项目锁定的 three-vrm `3.5.4` / Three `0.184.0` 校对实际属性。规范作为文献使用，未再分发。 | 以材质区域为单位微调皮肤、头发、布料；保留原始贴图和眼唇。 |
| Three.js 官方 [色彩管理](https://threejs.org/manual/pages/color-management.html)、[色调映射](https://threejs.org/examples/webgl_tonemapping.html)、[接触阴影](https://threejs.org/examples/webgl_shadow_contact.html)、[阴影指南](https://threejs.org/manual/pages/shadows.html) | 接触阴影示例使用 512² 深度 RT 与横纵模糊；色调映射示例用同一画面切换 ACES / Neutral。 | 依据地面实际高度投射低成本软影；保留 sRGB 输出，并在同一画面比较色调映射。 |

[Poly Haven Chinese Garden](https://polyhaven.com/a/chinese_garden) 已核验作者 Andreas Mischok、CC0。考虑照片细节密度与动漫人物的差异，保留原照片仅供旧场景回退；新阶段采用风格化远景及经过降饱和处理的 CC0 地坪贴图。
