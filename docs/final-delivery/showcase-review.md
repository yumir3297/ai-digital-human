# V6 独立验收：licensed 展示与静态发布

候选 `2a44974a75c1a2d2b0757233d08204c11f17716b`（I4），不是集成分支最终提交。**默认双站构建、已知受限素材排除、正常静态切换、游客与管理端 2D 渲染通过；整体验收不通过。** 管理端保留了可覆盖存量设置的保存操作，且游客包缺少已确认随包所需的第三方署名材料。未修改产品代码。

## 阻断与回归

| 严重性 | 实测及定位 | 复验条件 |
|---|---|---|
| **P1：管理端可把已有游客设置覆盖成默认值** | 用合成 API 预置品牌、欢迎语、`edge_blur=27`。游客端读到预置品牌；正常登录后从导航进入「页面与素材」，它却显示默认品牌和欢迎语，点击「刷新配置」仍不发 `GET /api/admin/display-assets`。未编辑任何字段，点击「保存游客端设置」即发出整表 `PUT`，品牌为 `数字人导览`、`edge_blur=20`。`frontend/src/views/admin/DisplayAssets.vue:430–443,461–480`：仅阻止自定义图片原本可在读取后清空 URL，但 licensed 分支跳过了全部读取；写入口保留。真实后端代码在 `backend/app/api/admin.py:341–349`、`backend/app/services/display_assets.py:63–68` 按整对象替换（本次未写真实后端）。 | licensed 正常入口先加载现有欢迎语与主题，只忽略背景 URL；未取得存量配置前不可提交整表。带非默认值的读、刷新及保存回归不能覆盖未编辑字段；若页面定位为只读，则所有不支持的写入口应显式禁用。 |
| **P1：游客包缺少已识别第三方许可通知，不能据此批准对外分发** | 游客输出 CSS/JS 内联资源与本机依赖 `leaflet/dist/images/{layers.png,layers-2x.png,marker-icon.png}` 及 `leaflet-src.esm.js` 字节匹配。本地 `node_modules/leaflet/LICENSE` 的第 2 条要求二进制分发在随附材料中保留版权、条件和免责声明；当前 `release.json` 文件集无许可材料，包内未检出该通知正文。管理包也有依赖内联素材，未见第三方通知清单，未逐一判定所有依赖授权。`frontend/scripts/prepare-public.mjs:21–33` 生成素材，但未运送第三方许可材料。 | 对两个实际发布物的依赖代码和内联图标逐项核对，随分发物提供所需通知并进入清单；确认项目自绘素材发布权。此条不等同于已认定违法，也不否定旧景区受限素材确已移除。 |
| **P2：数字人管理页的可用按钮无动作** | 管理员正常导航进入「数字人配置」可见两处本地 2D 预览，3D 选项及真实音色试听不显示；「保存数字人配置」「恢复默认」仍可点击，点击后二者均不发请求、无反馈，页面内容不变。`frontend/src/views/admin/AvatarConfig.vue:191–194,395–397,434–440`。游客合成配置选 `hanfu` 时页面人物标题为「清岚」，内联 SVG 标注为「小灵」，管理摘要则仍是「宁灵／沉稳男声」（没有读入服务端，`:290–309,367–379`）。 | 将只读能力与实际运行配置区分；隐藏或明确禁用无效果操作，统一预览身份和命名语义。 |
| **P2：2D 说话状态生效，但口型不动** | 静音 PCM 播放时浏览器观察到 `.state-speaking`、脸颊状态及 `.avatar-mouth.speaking`；口部 `path` 计算出的 `animation-name` 为 `none`。`frontend/src/components/AvatarDisplay.vue:12–17,87–97` 给父 `<g>` 加 `speaking`，CSS 却要 `path` 同时有 `mouth speaking`。 | 在浏览器断言真正的口部路径动画与播放启停匹配，而不仅是状态 class；不把此项当真实 TTS 或口型同步证明。 |
| **P2：严格文件集有一条例外** | 普通未列文件会拒绝，但两站把合成未列的 `assets/release.json` 加到包副本后，发布均退出 0（该文件并未被复制到新 `current`）。`deploy/scripts/static_release.py:95–97` 按文件 basename 排除所有 `release.json`，而不是只排除根 manifest。 | 验证所有相对路径，仅豁免根 `release.json`；同名嵌套文件与其他未列文件都应拒绝，且加入发布/回滚测试。 |

## 构建、素材与发布链

- 私有 `git archive`，无 Git 元数据、无依赖目录或运行配置；只复制现有本机 npm `_cacache`，使用空 `HOME`、空 npm 配置和无网络 macOS sandbox。Darwin arm64 / Node 24.11.0 / npm 11.6.1；`npm ci --offline --no-audit --no-fund` 安装 372 个包。`PUBLIC_BUILD_MODE` 未赋值的 `npm run build` 与显式 `licensed` 双站均通过，打包工具使用 Python 3.13.16 和归档的 SHA。构建仍提示大于 500 kB 的 chunk；这是构建记录，不是生产或浏览器证明。
- [游客包清单](evidence/showcase-v6-tourist-release.json) 19 个文件，[管理包清单](evidence/showcase-v6-admin-release.json) 29 个文件（另各有 `release.json`）；均为 `licensed-showcase`。默认和显式 licensed 的路径集相同，管理端内容全同；游客仅 `sw.js` 与预缓存清单的生成时间导致哈希差异，预缓存 `buildId` 和 10 个 URL 不变、全命中发布文件。`internal` 双站各自构建成功并保留 4 个模型文件（总计 106/113 个文件），各有 `internal-manifest.json`、无生产 manifest；两次打包均退出 2 且无输出，直接交入发布也被拒绝。无展示标记的旧包不能发布或回滚。
- [素材实物扫描](evidence/showcase-v6-assets.txt)：双包非代码资源只剩自绘 SVG、JSON／HTML 等；未见原 VRM/VRMA/GLB、景区轮播图、旧背景、庭院图/音频、旧字体、旧模型路径或高德瓦片端点。逐个哈希比对归档 public，唯一字节一致的文件是游客录音 worklet。包内仍有上述依赖内联小图，不能说「没有 PNG 字节」；也不能把工程排除证明当授权证明。
- 独立脚本用两站各两份实际包、合成后端能力 manifest 和私有锁，实际执行 `publish-static.sh` 两次及 `rollback-static.sh` 一次。每一步 `dist → 包 → current` 的普通文件路径及 SHA256 一致，无旧资源混入；回滚产生新目录、仅改 release ID，`previous` 正确。未列普通文件（嵌套同名例外见上表）、缺文件、改哈希、旧制品混入均按预期拒绝；旧 `current` 为普通目录/文件、或指向无展示标记的旧 release 时均拒绝且未移走旧内容。实测按 RUNTIME 将旧目录先移到站点根外后可继续。这里校验的是正常可信构建产物及所测损坏情形：哈希和自声明不是对制作者、许可或完整供应链的认证。见[发布检查](evidence/showcase-v6-release-check.txt)及[复跑脚本](evidence/showcase-v6-release.py)。
- 项目自动化：Python 发布契约 2 passed；前端 npm 全套 311 passed（其中定向 4 passed）。初次把需监听本机端口的离线测试放进全禁网络 profile 得 `listen EPERM`；改成仅 loopback 后通过。见[命令摘要与输出](evidence/showcase-v6-build-tests.txt)。

## 浏览器实跑与缓存边界

- Chromium 159 headless，独立的临时浏览器资料和双回环站点，加载经实际发布/回滚的 `current` 而非开发服务器；播放、识别和天气服务等均由合成接口或模拟设备提供。外层 macOS sandbox 只允许 loopback IP 及本机 UNIX socket；加上浏览器请求层拦截非两个测试站点。Chromium 自带 renderer sandbox 在该外层 sandbox 内初始化失败；最终仅用合成输入在外层约束下运行 `V6_NATIVE_SANDBOX=0`，未使用个人浏览器资料。此项是浏览器自动化和 1440×1000 截图检查，不是桌面人工操作、移动真机、真实音频、真实供应商或 Linux 网关验证。
- 游客从 `/` 自动进 `/tourist`，浏览器确实渲染本地 2D SVG，默认背景图片请求为 `/licensed-landscape.svg`；即使游客配置给了已发布的合成 `/ui-assets/...` 背景 URL，也没有加载它。用假麦克风观察聆听，键盘提问时观察 thinking，得到合成文本以及静音 PCM 播放时的 speaking；以「停止讲解」结束后回到 idle，文字记录可见合成答案。打开景点探索和地图；本地示意地图有 22 个 marker，可点放大和景区颜色，没有瓦片元素或底图切换按钮；离线页如实显示无已核验地图。地图仍可向同站 API 请求天气等数据；生产代理是否调用供应商不在本结论内。
- 登录和管理侧栏均走正常入口，数字人配置可见 2D，素材页不提供自定义图片上传或预览；现有设置的读写问题见上表。本轮[浏览器请求日志](evidence/showcase-v6-browser-results.json)无外站、旧受限路径、自定义背景图片请求、失败请求或页面异常，记录真实静态响应与合成 API 响应。游客、地图、数字人配置、页面与素材、离线提示五张截图已在本机核对；其中涉及存量品牌、未核验服务号码或素材，截图仅保留私有副本。
- 主流程禁用 SW 以单独验证新文件；另启干净 context 打开真实 internal 离线页并填满旧缓存。**同源切换服务器树后，旧标签页仍得到旧 `unverified` 地图数据**，此时新 worker 在 waiting、两代 cache 共存。关闭最后的旧客户端后，新 worker 激活、清理旧 `a5-offline-*`，再模拟断网重载：仅新缓存，`tiles: []` 且展示无图提示。见 [SW 复验日志](evidence/showcase-v6-sw-results.json)。这不是浏览器全局清缓存：长期打开、长期离线或新 SW 预缓存失败的客户端、既有 HTTP immutable 缓存／其他 cache namespaces、旧域名/CDN、历史下载与已经分发的包不会被服务器 `current` 切换追溯删除。切换计划须另管先前外发和服务器/CDN 缓存；不能靠强制刷新或新 worker 保证回收已经分发的素材。真正生产 TLS、网关、历史凭据处置与权属确认仍适用[部署审计](deployment-audit.md)。

复跑次序：在无网络 profile 的私有归档中执行 `npm ci --offline --no-audit --no-fund`；分别在未设置 `PUBLIC_BUILD_MODE`、`PUBLIC_BUILD_MODE=licensed`、`PUBLIC_BUILD_MODE=internal` 的环境运行 `npm run build`。按[运行指南](../deployment/RUNTIME.md)打包前两种到 `packs/{app}-v6-{default,explicit}`，对无 `.git` 的归档显式传入归档源提交的完整 `--source-sha`。保留默认 `dist` 副本 `dist-default` 及最后一次 internal `dist`。归档父目录保存完整 SHA 的 `sha` 文件及 `src/`，以归档父目录为参数运行[发布脚本](evidence/showcase-v6-release.py)。将[浏览器脚本](evidence/showcase-v6-browser.mjs)与 [SW 脚本](evidence/showcase-v6-sw.mjs)复制到归档 `src/frontend/`，沿用该目录依赖，以同一父目录为参数执行（回环网络 sandbox）。

## `7b3cb30` 独立复验（2026-12-22）

**内部集成：可按顺序逐笔合入，须合齐再复测，不把中间提交当可发布版本。对外分发：不放行。** 私有 `git archive ca5211a` 上依次 `git apply --check` 并应用 `cb8e640 → d2227c5 → 56b3e87 → 2a44974 → 7b3cb30`，五笔均无冲突。I4 涉及的 24 条路径中，23 条与候选相同，`RUNTIME.md` 保留集成侧内容；构建和实测使用的是叠加后的文件及 `ca5211a` 依赖锁，不是 I4 分支原树，也没有创建集成提交。打包日志中的 `source_sha` 仅记录 I4 候选 `7b3cb30cccea95846b30e24cd7ac2d6de3c0cb86`；正式包应在最终集成提交重建并记录其真实 SHA。

### 原五项复验

| 原问题 | 复验结果及剩余项 |
|---|---|
| P1 存量设置覆盖 | **通过。** 正常登录后从侧栏进入「页面与素材」：首次后台 `GET` 读入合成的旧品牌、欢迎语及 `edge_blur=27`；点刷新，第二次 `GET` 读到新的不同值（含 `edge_blur=32`）；第三次故意返回 `503`，界面提示读取失败并保留上一份成功值。licensed 明确只读，内容控件不可编辑，没有编辑、保存、重置或背景上传入口；三次 GET、零设置写入。没有向真实后端发请求。 |
| P1 第三方通知 | **Leaflet 通过；双包整体仍为外发 P1。** 游客包到 `current`（含回滚后）均包含与安装材料逐字节一致的 `licenses/Leaflet-BSD-2-Clause.txt`，在 `third_party_notices` 和哈希表中；移除私有 dist 中的该文件后游客打包退出 2、无产物。管理包也附同文件，但 `third_party_notices: []`；其实际 JS 输出未发现 Leaflet，不能把这份文件当管理端其他依赖的许可证明。具体缺项见下。 |
| P2 数字人管理页无效操作与显示名 | **无效按钮已去除，名称与文案仍有 P2。** 后台正常 GET 读入旧 `hanfu / lively-female`；「保存数字人配置」「恢复默认」及音色试听不出现，页面明确有只读说明。DOM 摘要读到「清岚／活泼女声」，但 1440×1000 下摘要被 `frontend/src/assets/admin-workbench.css:98–99` 隐藏，管理页并未向用户可见地显示该摘要。游客可见标题为「清岚」，游客与管理端的 2D 组件却仍用固定 `aria-label="原创二维数字人导游小灵"`（`ChatView.vue:28–33,485`、`AvatarDisplay.vue:2`）；管理端仍有「保存后应用」文案，素材页标题也仍暗示可上传。建议区分服务端角色与本地 2D 替身、统一可见与辅助技术命名及只读文案。 |
| P2 口部动画 | **原故障修复。** 合成 SSE + 静音 WAV 下，常规说话时口部实际计算为 `mouthTalk…`、每周期 `0.25s`，逐帧采样得到 8 个不同的 SVG `d` 值；点击「停止讲解」回到 idle，口部动画为 `none`。另以合成 PCM 流自然播完，确认退出 speaking，恢复常规动效偏好后口部动画仍为 `none`。说话中切换 reduced motion、以及预先开启后再提问，口部动画均为 `none`；游客页全局规则覆盖组件里的 `0.6s` 声明。初次自然播完测试超时，独立 Web Audio 探针证实当前沙盒的默认音频输出时钟未正常前进；禁用物理音频输出后探针和应用复跑均通过。这是 CSS 模拟，不是口型同步，也未测试实际音频设备。 |
| P2 嵌套未列 `release.json` | **通过。** 游客、管理两站分别在包副本以及历史回滚目标中加入同一无害未列文件 `assets/release.json`；发布和回滚四次均退出 2（`unmanifested or missing files`），失败后 `current`/`previous` 保持原样或未创建。只豁免包根 `release.json`。 |

### 构建、双站发布和旧 SW

- macOS arm64，Node 24.11.0 / npm 11.6.1 / Python 3.13.16 / Chromium 159；构建用干净 HOME、离线 npm 缓存（371 包）及无网络沙盒，运行阶段用 `caffeinate -di`。前端测试 **311/311**，Python 发布契约 **3/3**，叠加树 `render_api_policy.py --check` 退出 0。默认与显式 licensed 均完成双站构建及打包，仍有 >500 kB 的 chunk 提示。游客/管理各 **20/30** 个制品文件（另有包根清单）；默认与显式构建管理端哈希一致，游客仅 SW 和预缓存清单的时间戳不同，10 条预缓存路径全部存在。internal 各 106/113 文件（各 4 个模型），均拒绝打包、直接发布。
- 两站实际各发布两版并回滚一版，包与 `current` 文件集及逐文件 SHA-256 一致，回滚仅改 release ID，`previous` 正确且无旧目录合并。额外普通文件、缺文件、哈希变化、无展示标记旧包均拒绝；旧 `current` 为普通目录/文件或指向旧非 licensed release 时拒绝且不改动原件。
- Chromium 主流程禁用 SW，从实际 `current` 启动游客 `/` 和管理正常登录/导航；仅回环站点与合成 API，外层 macOS 沙盒禁止外部网络，Chromium 内建沙盒因嵌套问题关闭。两站没有请求合成自定义背景、旧模型/动作/景区图/音频/字体或外站；游客背景为 `/licensed-landscape.svg`，本地示意地图有 22 个标记、可缩放、零瓦片请求。两站制品也未扫描到已知受限资产的扩展名、原文件字节或路径标记；少量内联 PNG/GIF 属于 Leaflet、Element Plus 等依赖。主流程唯一非 2xx 为故意注入的管理 GET `503`。已抽查游客首页和管理两页的 1440×1000 截图；不是桌面人工交互、真实音频、移动真机或生产网关验收。
- **旧 SW 边界复现。** 用同源私有站点加载实际 internal 旧 worker `54c80f69efff`，再切到 licensed `98447dff44bc`。旧标签页仍读到 `unverified` 地图缓存，新 worker waiting、两代 cache 同时存在。关闭旧客户端后只剩新 cache；断网重载显示「未包含经核验的景区实景地图」，`tiles: []`。这不回收未退出或长期离线标签页、安装失败客户端、已有 HTTP/CDN 缓存、旧域名或已外发副本，仍须按 `RUNTIME.md` 单独安排迁移和缓存处置。

### 随包许可与外发门槛

在私有构建中仅加只读输出记录，取每个 JS chunk 的实际模块路径及非零 `renderedLength`，与锁文件版本及本机安装材料核对；审计重建与原制品逐文件比对，除游客 SW/预缓存时间戳外字节一致。共定位 **游客 13 个、管理 27 个、去重 30 个** JS 依赖包，另核对 CSS 和内联图标。不能只看顶层依赖或 `npm audit`，也不能把 JS 库随包与旧 3D 模型文件随包混为一谈。

- **游客**：实际 JS 含 Axios、Vue 运行时、Vue Router、Pinia、Marked、Three.js 及两项 `@pixiv/three-vrm*`，还有 DOMPurify 3.5.2（安装声明为 `MPL-2.0 OR Apache-2.0`）。除 Leaflet 外未附第三方通知清单；对 Axios、Three.js、`@pixiv/three-vrm`、Marked、Vue Router 和 DOMPurify，未在实际文件中找到与安装版匹配的完整许可文本。DOMPurify 须选择并记录适用许可路径、履行对应义务。
- **管理**：实际 JS 含 ECharts 6.1.0、zrender 6.1.0、Element Plus 2.11.1 及其图标、Floating UI、Popper 等，包含依赖 CSS/内联资源。ECharts 本机材料有 Apache-2.0 `LICENSE` 与 `NOTICE`，zrender 有 BSD-3-Clause 原文；实际制品未发现这三份全文，Axios、Three.js、图标包、Floating UI 等抽查的 MIT 全文亦未随包。Element Plus 安装元数据声明 MIT，但安装包根未见许可文件，须由分发负责人补查可信的对应版本原文及素材声明。
- **外发条件**：按实际双站产物做可核验的第三方清单，带入完整许可、适用版权/NOTICE 和依赖素材归属，并验证两次发布及回滚不丢文件；另取得项目自绘人物/背景、景区内容和待外发材料的权属批准。旧制品处置及生产检查仍按[部署审计](deployment-audit.md)。上述是本机实物核对，不是法律意见、完整后端许可审计或外发授权。

私有证据目录：`$TMPDIR/opencode/showcase-v6r.ATvBLl`（本机临时目录，可能清理）。`apply.log` / `overlay-delta.log` 记录逐笔叠加；`build.log` / `test.log` / `release.log` 和 `packs/*/release.json` 记录构建、测试与静态切换；`browser.json`、`browser-end-stream.json`、`ac-clock*.log`、`sw-results.json`、`audit-*-chunks.json`、`licenses.log`、`asset-notice-check.log`、`inline-origins.log` 记录运行及许可证据。截图仅留在私有目录；集成工作区只追加本报告，未改产品、提交或推送，也未接触生产、真实数据或供应商。

## `6f62409` 集成复跑

[静态切换与 SW 摘要](evidence/showcase-6f62409.txt)。干净归档用同一离线锁构建默认、`PUBLIC_BUILD_MODE=licensed` 和 `PUBLIC_BUILD_MODE=internal` 双站，三轮分别完成。首次私有执行使用了错误的环境变量名，实际仍是默认构建，检查退出 1；修正变量、启用新目录复跑后确认 internal 双站均拒绝打包。默认/显式展示包使用真实集成 SHA，游客 20 个文件、管理 32 个文件（不含根清单）；两站各两次发布和一次回滚、哈希/文件集核对及三条发布脚本契约均通过，两站均拒绝发布或回滚未列的 `assets/release.json`。真实 Chrome 中，旧客户端关闭前仍读旧缓存；关闭后新 SW 清理旧代，断网可打开无瓦片的示意地图。这里的包只用于本机验收，第三方通知全量和素材外发授权仍未完成。

## 展示名称与只读文案返修

`35ab4fc` 在 `ad30852` 的独立干净归档中叠加验收，8 个变更文件一致，定向 8 项和真实 Chrome 159 通过；已合入 `4a12b83`。游客从正常入口加载内置 2D 小灵，服务端「清岚」不再误作本地人物名，自定义导游名同步到可见标题及图片可访问名称。管理桌面首屏可同时看到已保存的服务端角色、音色与两处本地小灵预览。两页各三次读取，验证 503 保留、后续空配置状态、无保存/重置/上传按钮，除合成登录外零写入。未加载旧模型或自定义背景。合成浏览器验证仍有一个既有视觉问题：「页面与素材」深色标题对比度偏低。私有日志：`$PRIVATE_TEMP_ROOT/i4-35ab4fc-independent.HwL4MZ/acceptance.txt`。

[同 SHA `f30bb66`](evidence/showcase-f30bb66.txt) 和 [同 SHA `4a12b83`](evidence/showcase-4a12b83.txt) 均完成三种构建模式、两站两发一退、文件哈希和旧 SW 的实际运行。新增复跑入口在仓库根目录执行：

```sh
/usr/bin/caffeinate -disu sh docs/final-delivery/evidence/run-showcase-static.sh \
  "$FROZEN_SHA" "$TEST_PYTHON" "$OFFLINE_NPM_CACHE" "$PRIVATE_TEMP_ROOT"
```

参数是可访问的绝对路径，本机 Chrome 应在 `/Applications/Google Chrome.app`。脚本只做私有归档、离线构建和回环浏览器验证，退出 0 才计通过。

## 第三方材料进展与独立阻断

- 上游审计对 `6f62409` 及展示文案候选分别重建，两个构建的 `assets/` 与各自原制品逐字节一致。实际渲染的安装包游客 **13**（原包缺材料 **12**）、管理 **27**（缺 **27**）；另有 Vite/Vue 插件/CommonJS 构建注入及 DOMPurify 内嵌的 Babel helpers，不计入这两个数字。证据索引和逐包、内嵌资产哈希在 `$PRIVATE_TEMP_ROOT/i4-upstream.rXOmRU/`。
- 确认 Element Plus 2.11.1 安装工件省略根许可，已定位锁定版本上游 MIT 原文；其 CSS 的 Check SVG 匹配已锁定图标包，棋盘格 PNG 匹配 Element Plus 与更早 ElemeFE 源，应保留适用的版权材料。DOMPurify 3.5.2 是 `MPL-2.0 OR Apache-2.0`，已确认压缩前版权行 `© Cure53 and other contributors` 对应原文且未发现独立 NOTICE；仍待选定许可及履行义务，Babel helpers 的 MIT 材料单独计。ECharts 核对根 LICENSE、NOTICE 与 `licenses/LICENSE-d3`；tslib 核对 LICENSE 与 CopyrightNotice；zrender 根许可与源码各有版权行；`@popperjs/core` 安装别名实际为 `@sxzz/popperjs-es@2.11.8`。
- `d1a5735 → d838297` 独立审查证实：后者正常双站构建无源码地图、独立包目录下重复打包不改 dist，两站各两发一退且通知实物哈希一致，两站外发打包均拒绝。但是候选不能升级已有的旧格式游客 `current`，发布用途仅由包自报，归因会带机器路径且忽略嵌套锁定位；测试会重写普通构建目录，输出放到输入下也可能留下副作用。证据 `$PRIVATE_TEMP_ROOT/i4-d838-independent.ZW6wtp/`。`d828c1b` 实施方补了明确禁用 external 的入口，兼容性和随包材料仍需同组返修及独立复验。三笔均未合入，原本机发布/回滚流程照常可用。
- `d828c1b` 的显式外发拒绝已独立通过：双站打包、发布、回滚各返回 2，无外发包、无新增历史版本、无链接切换。发布和回滚探针使用真实旧包的隔离副本，将 `purpose` 设为 `external`；这一检查不验证目标站点的访问控制。证据目录 `$PRIVATE_TEMP_ROOT/i4-d828-gate.PZWm5k/`。另从 `ad30852` 干净归档离线重建并实际部署双站，游客 `current` 为旧 Leaflet 三字段通知，管理为旧空通知；这两站是下一轮独立升级和回滚的起点（`$PRIVATE_TEMP_ROOT/i4-final-independent.O15n1g/`）。
- 放宽静态复跑脚本对包文件树的比较：共同文件必须字节一致，唯一可移除的是构建专用模块清单，唯一可新增的是 `licenses/` 材料。以 `272620b` 历史格式实跑，三轮构建、两站各两发一退及旧 SW 通过，退出 0（`$PRIVATE_TEMP_ROOT/integration-static.qxWbU7/`）。通知本身的完整性须使用独立上游材料比对，不能仅用此测试判断。
- `c7fb9fb`（未合入）独立归档：离线安装后 Python 12 项契约通过，三种构建、双站静态切换和旧 SW 通过；默认及显式展示包分别有游客 39、管理 68 个文件（不计根清单）。实际运行时锁路径、版本、安装别名与审计一致；游客可核对 18 项、管理 34 项上游材料哈希，另核对内嵌 SVG/PNG/GIF 和版权行。两站从实际旧 `current` 升级，两次发布、回滚旧版、回滚新版，HTTP 读回与清单一致。重复打包保持 `dist` 的哈希、模式与 mtime；相交、姐妹站点和符号链接输出拒绝且不改产物；外发打包及带外发标记的发布/回滚均拒绝。DOMPurify MPL 原文有一处尾随空格，必须保留原始字节。独立目录 `$PRIVATE_TEMP_ROOT/integration-static.jqYKyP/`。
- **`c7fb9fb` 的新增阻断**：只删已列材料文件会被拒绝；同时删通知记录、文件及其 `files` 哈希后，游客和管理私有发布均退出 0 并建立 `current`。独立把两站实际构建的模块清单置为 `chunks: []` 后，仍产生 21、33 个文件的私有包，通知记录均为零（`missing-inventory-probe.log`）。须区分受信私有范围内的历史格式与新版，按固定锁和实际双站材料验收新版完整性。静态复跑入口已调整为先离线安装再执行依赖 npm 材料的 Python 契约；首次未安装运行的 5 个报错没有计为通过。
- `d17c9c2` 独立复验通过普通缺项拒绝（单条或全部通知、被删 chunk、空清单、缺依赖），两站实际材料、历史 `current` 升级/回滚、路径隔离、外发拒绝和旧 SW 均通过。但移除新版 `evidence`、`production_dependencies`、`provenance` 和 `license_review_pending` 四个字段及其通知材料后，仍能走历史兼容分支；实测两站退出 0，即使包保留 `purpose: private` 和 `.vite/module-inventory.json`。未合入。证据 `$PRIVATE_TEMP_ROOT/integration-static.oE5NyY/format-discriminator-probe.log`，同目录有完整复跑日志。
- 最终 `4f40323` 通过独立验收，整体合入 `b6f6f87`；上述未通过的中间提交没有单独进入集成。双站实际旧包均可升可退；新版删掉四个证据字段后仍按新版拒绝，畸形 JSON 按预期退出 2，无 tracebacks 或切换。相交和外发均拒绝，测试隔离且正常 `dist` 内容、模式与 mtime 不变；通知原文、锁路径、安装别名、嵌入媒体和旧 SW 均通过。证据 `$PRIVATE_TEMP_ROOT/integration-static.wnW5AT/`。旧格式仅供可信私有切换，新版要求相同锁及通知映射；无外发放行。

### `b6f6f87` 集成复跑

[证据摘要](evidence/showcase-b6f6f87.txt)，退出 0。用集成源码再次离线构建三种模式，并复验实际材料、两站历史 `current` 升级及回滚、缺项与外发拒绝、构建目录只读和真实 Chrome 旧 SW。游客/管理包分别保留 13/27 个运行时依赖，17/29 条通知记录；实际通知目录有 19/36 个文件，另分别与 18/34 项上游材料哈希比对。随后在[真实双站 NGINX](product-gateway-worker-acceptance.md#b6f6f87-同-sha-已发布制品回归)实际使用的 `current` 目录上再次核对独立上游材料。DOMPurify 许可路径仍待确定。

仓库内的静态复跑入口用上文命令，将版本参数替换为 `b6f6f87`。同一验收机可用 `CHECK_FORMAT_DISCRIMINATOR=1 sh "$PRIVATE_TEMP_ROOT/i4-final-independent.O15n1g/run-candidate-checks.sh" b6f6f87` 加跑独立上游比对、真实历史 `current` 和输入输出隔离。该包材料探针依赖同一私有临时根内的 `i4-upstream.rXOmRU` 原始审计和历史制品，版本库只留证据摘要。
