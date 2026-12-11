# 新场景资产与许可

## 实拍庭院版

宽屏 `frontend/src/assets/courtyard/garden-wide.webp`（1500×1000，136,030 B）和竖屏 `frontend/src/assets/courtyard/garden-portrait.webp`（760×1300，99,874 B）均来自 Poly Haven 的 [Chinese Garden](https://polyhaven.com/a/chinese_garden)，作者 Andreas Mischok。[网站许可](https://polyhaven.com/license)为 CC0；作者可由[资产接口](https://api.polyhaven.com/info/chinese_garden)核对。两图均可随项目分发，资产费用为 0 元。

从官方 [4K HDR](https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/4k/chinese_garden_4k.hdr) 投影成透视平面：宽屏 yaw 158°、pitch −15°、视角 94°×65°；竖屏 yaw 151°、pitch −15°、视角 51°×72°。做 Mobius 色调映射、水平翻转、降低饱和度、提亮中间调、轻微柔化后以 WebP Q87 保存。运行时只加载适合当前方向的一张图，原始 HDR 不随应用分发。

## 首版资产归档

| 文件 | 来源 / 作者 | 许可 | 处理与用途 |
| --- | --- | --- | --- |
| `frontend/src/assets/courtyard/paving.webp` | [Paving Stones 036](https://ambientcg.com/view?id=PavingStones036)，ambientCG（Lennart Demes 维护的项目；该素材条目没有单列作者） | [CC0 1.0](https://docs.ambientcg.com/license/) | 从官方 `PavingStones036_1K-JPG_Color.jpg` 缩小至 512×512，饱和度降至原来的 25%，编码为 WebP。文件约 39 KiB，用于近景地面。 |

人物 VRM、动作文件和旧景区背景均由项目原分支提供。宁灵使用 `frontend/public/models/林二女.vrm`，其嵌入作者为 `lyn`，元数据要求署名，且限制使用者、用途、修改与再分发；本实验未改动或新增模型文件，也未获得新的授权。新增截图中的宁灵同样来自这一已有模型。远山、水面和软影纹理由项目代码绘制。参考项目中的图片、模型、声音没有并入仓库。付费美术资产：0 元。
