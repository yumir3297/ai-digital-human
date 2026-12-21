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

复跑次序：在无网络 profile 的私有归档中执行 `npm ci --offline --no-audit --no-fund`；按未设置、`licensed`、`internal` 三种构建模式运行 `npm run build`，按[运行指南](../deployment/RUNTIME.md)以候选 SHA 打包前两种到 `packs/{app}-v6-{default,explicit}`，保留默认 `dist` 副本 `dist-default` 及最后一次 internal `dist`。归档父目录保存 `sha` 和 `src/`，以归档父目录为参数运行 [发布脚本](evidence/showcase-v6-release.py)，仅使用临时目录。将[浏览器脚本](evidence/showcase-v6-browser.mjs)与 [SW 脚本](evidence/showcase-v6-sw.mjs)复制到归档 `src/frontend/`，沿用该目录依赖，以同一父目录为参数执行（回环网络 sandbox）。
