# 数字人舞台美学实验 — 前期调研
日期：2026-12-10
范围：先完成一套满意场景，再尝试复用第二套，最多三套。不建设生产流水线、编辑器或通用框架。

## 基线与待定位
主线 master README 确认 Vue 3 / Vite / Pinia / Three.js / VRM，frontend/ 与 blender/ 为相关目录。远程代码关键词检索未返回组件，尚未确认具体渲染入口。执行端先用 rg --files frontend 与 rg -n 'WebGLRenderer|PerspectiveCamera|VRMLoaderPlugin|scene.background|scene.environment|requestAnimationFrame' frontend 定位现有实现，核对 package.json、资源路径、渲染循环、生命周期、口型和动作接口。不要迁移框架或重写交互。

## 已查阅参考（项目说明与官方文档，未运行）
|参考|链接|借鉴点|限制|
|---|---|---|---|
|AnimeVRM engine|https://github.com/uemegu/AnimeVRM.engine / https://uemegu.github.io/AnimeVRM.engine/ |动漫人物阴影、时间段光照、背景、镜头、后处理|先看演示，核对许可及版本，不直接引入整库|
|VRM Stage|https://github.com/ryuseiinomoto/vrm-stage / https://ryuseiinomoto.github.io/vrm-stage/ |主题、站台、灯光、构图变化|仅借鉴视觉与实现思路；构建依赖额外脚本，资产许可分别核查|
|Jev Stage|https://github.com/GY19A/jev-stage |三点布光、程序化环境光、慢镜头、竖屏布局|动画许可存在未解决问题，不复制其动画资产|
|three-vrm|https://github.com/pixiv/three-vrm |保留现有人物加载、MToon 与动画|依赖版本以本仓库为准|
|Three.js 色彩管理|https://threejs.org/manual/pages/color-management.html |颜色纹理与非颜色纹理区分、线性色彩计算、后处理输出转换|避免重复 gamma 转换|

## 资源候选
- 首选实物：Poly Haven Chinese Garden https://polyhaven.com/a/chinese_garden ，Andreas Mischok，CC0。园林、亭子、池塘、石路与明确日照。先下载 1K HDR 用于环境光测试，背景可另用适当分辨率的色调映射图。避免直接使用 18K。HDRI 不具备近景遮挡或平移视差。
- 备选光照：Studio Garden https://polyhaven.com/a/studio_garden ，页面有 backplate；下载前记录许可及作者。Courtyard https://polyhaven.com/a/courtyard （CC0）适合光照对照而非中国园林内容。
- 近景优先用已有资产或少量程序化几何（石台、栏杆、柱、花盆），避免为首轮采购资产。纹理候选 https://ambientcg.com/ 与 https://polyhaven.com/textures ，逐项记录 URL、作者、许可、尺寸、用途；尚未选定具体纹理。
- 技术参考：https://threejs.org/examples/ 、https://threejs.org/manual/pages/shadows.html 、https://threejs.org/manual/pages/backgrounds.html 。按实际依赖版本核对 API。
- 所有外部资产先核查许可再提交；不要把参考截图当可分发素材。真实景区与示意园林须区分。当前未下载或提交二进制资产。

## 第一套场景：候选现代东方庭院（待用户确认）
目标是安静、有空间纵深、人物突出而非炫技。以黛青 #344B48、玉青 #87A99A、米白 #F2EBDD、暖金 #C6A36D 为初始参考，按人物服饰调整。
构图：前景少量叶片/柱边框景；人物脚下真实地面与接触阴影；中景亭廊/池塘；远景低对比山林或全景。人物脸部背景避免高频纹理，字幕及按钮留白；先按 390×844 竖屏，再检查桌面。参考效果页面见上方链接，不声称已获得目标截图。
光影：统一主光方向与背景太阳，柔和补光，必要时弱轮廓光。MToon 与 PBR 分别调节；环境贴图不保证改善 MToon。地面用真实或模拟接触阴影。
动态：静态验收后才加入缓慢叶片、云、水面等一至两项；镜头默认稳定，微动可关，尊重 reduced-motion。Bloom、DOF 仅在对照截图确有收益时加入。

## 执行顺序与 MiniMax 交接
1. 现有模型完成源码定位、基线截图、性能记录与资产下载/许可清单；保留原背景作为回退。
2. 将相关组件、依赖版本、基线截图、参考链接与已下载资产清单交给 MiniMax；让其优先提出构图与静态实现并直接修改实验分支。不要让付费模型重复扫描全库。
3. 同一 VRM、相同镜头和视口记录前后截图，人工确认静态效果后再做光影与微动画迭代。若所用模型不支持图片输入，由其他视觉模型或人工提供截图反馈。
4. 普通修复和测试交回现有模型；第二套只在第一套满意后启动。
5. 模型具体版本、官方价格、充值门槛需执行前重新核实；20 元是试验消耗目标而非已确认充值额。API key 不入库。

## 验收（建议值，待基线校准）
- 人物无悬浮感、光向一致、背景不抢主体、字幕与交互不被遮挡；竖屏与桌面截图人工审阅。
- 保留语音、口型、动作、讲解、场景切换和组件销毁行为。
- 实机连续运行 60 秒记录帧时间、FPS、加载耗时、网络传输量、renderer.info；移动端初始目标稳定约 30 FPS，场景增量资源暂定不超过 5 MB，按基线调整；降低 DPR、阴影分辨率或关闭后处理作为降级。无实机测试不得宣称通过。
- 交付基线/静态/最终截图、资源许可清单、实际费用、性能对比和变更文件。仅当用户满意才复用第二套。
