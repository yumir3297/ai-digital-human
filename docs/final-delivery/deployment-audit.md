# 工程部署与交付审计

基线 `392c853da84e58e65a85782588ab7c9a88c6e116`；审计机器 macOS arm64，非生产目标。结论是**尚不可对外发布**，不等同于对所有源码、依赖或历史内容完成安全审计。

## 阻断项与归属

| 优先级 | 问题、证据与处理归属 | 独立验收条件 |
|---|---|---|
| P0 | 历史中保留 `coze.txt` 与 `backend/.coze_debug/` 下 12 个响应转储路径；仅检查路径，未读内容，不能断言包含有效密钥。安全负责人按可能泄露处理：私下盘点、撤销/轮换相关凭据、调查访问；由仓库管理员决定受控历史清理及协作者重新克隆，勿在工单记录秘密。`.gitignore` 不能清除已有历史。 | 凭据所有者确认轮换和影响评估完成；历史清理及镜像、备份、克隆处置由管理员验证；敏感扫描仅报告状态不打印值。 |
| P0 | `frontend/public/motions/CREDITS.md:131-133` 记载角色模型不允许再分发，`docs/experiments/minimax-scene/ASSET_LICENSES.md:15` 记载宁灵使用及修改限制；仓库包含多个 VRM，不能推断已获授权。素材负责人逐项核实版权并取得书面许可，或由前端负责人替换/移除模型及关联衍生动作。 | 外发包每一资源都有可核验授权与署名；未经授权的模型及衍生物不出现在构建包；逐文件审核并复测人物展示。 |
| P1 | `scripts/render_api_policy.py:14` 引用未跟踪、基线不存在的 `scripts/check_repo_map.py`；干净归档执行 `python3 scripts/render_api_policy.py --check` 报 `ModuleNotFoundError`，因此文档中的网关配置生成流程不可复现。部署/后端负责人修复依赖并覆盖干净检出。 | 干净检出中 `--check` 和 `--render-nginx` 成功，生成文件一致，并在目标环境验证 NGINX 配置和路由边界。 |
| P1 | 发布候选未形成生产供应链锁：`backend/requirements.txt` 仅固定直接依赖、不锁传递依赖和哈希；`deploy/backend.Dockerfile` 基础镜像及系统包未锁 digest；Compose 的 nginx/Postgres 也是标签。部署负责人在确定平台后生成完整锁、镜像 digest 和 SBOM，构建与漏洞复核。 | 干净目标平台重建得到可核验清单；依赖漏洞按公告、可利用条件与生产/开发范围分级处理并留存例外审批。 |
| P1 | 无跟踪的 `.github/workflows`、`.gitlab-ci.yml`、`Jenkinsfile`；不排除外部 CI。工程负责人补充仓库内或外部流水线证据。 | 干净环境自动运行构建、测试、依赖扫描、配置校验，保存基线 SHA 和结果；密钥不进入日志。 |
| P1 | Linux 容器构建、PostgreSQL 实迁移/恢复、健康与就绪、正式网关/TLS、worker 和业务全链路均未通过本次验收。部署负责人在隔离目标环境执行 `docs/deployment/RUNTIME.md` 的维护窗口流程。 | 记录平台与镜像 digest、迁移前备份及恢复演练、schema head、契约与权限、API/worker、HTTPS 和回滚证据；不能以 `/health` 代替 `/ready` 或业务验证。 |

## 素材和来源

`docs/competition/SOURCE_REVIEW.md` 列出三个景区事实来源，只能证明已有来源链接，不能证明文本、图像和商业分发均已授权；动态信息以景区公告为准。庭院素材出处及 CC0 声明见 `docs/experiments/minimax-scene/ASSET_LICENSES.md`；动作文件中 TK256 标为 MIT、Quaternius 标为 CC0，保留 `frontend/public/motions/CREDITS.md` 及对应许可原文。以上均为仓库自述，尚未逐项核验上游条款、全部图片/音频/模型、衍生作品和发布包。许可证结论不是法律意见。

## 可复现隔离检查

以下为本次执行与后续运行条件；不使用现有数据库、索引、node_modules 或线上账户。临时目录为私有，勿放生产数据；`git archive` 不包括未跟踪文件及 Git 元数据。

```sh
cd /Users/yumir/RuanJianBei-final-delivery
git rev-parse HEAD
git status --short
git log -8 --format='%h %s'
git log --all --format= --name-only | sort -u | grep -Ei '(^|/)(\.env($|\.)|.*(secret|credential|private.?key|\.pem$|\.key$))'
git log --all --format= --name-only | sort -u | grep -E '(^coze\.txt$|^backend/\.coze_debug/)'
command -v docker; docker version
command -v node; node --version; npm --version
command -v python3.13; command -v initdb; command -v pg_ctl
T=$(mktemp -d "${TMPDIR%/}/deploy-audit.XXXXXX")
git archive 392c853 | tar -x -C "$T"
cd "$T"
python3 scripts/render_api_policy.py --check
```

本机 Docker 不存在（`command not found`），无法执行 Compose 配置、镜像构建或 NGINX 容器验证。Python 3.13、Node 24.11.0、npm 11.6.1、PostgreSQL 原生工具可用。本机 `initdb -D pgdata --auth=trust --no-locale`、`pg_ctl -D pgdata -l pg.log -o '-k <临时目录> -c listen_addresses= -p 56481' start` 和 `pg_ctl -D pgdata stop -m fast` 均成功；仅测试了私有 Unix socket 实例启动停止，**未验证数据库迁移**。`trust` 仅用于私有临时实验，不适用于部署。

前后端隔离安装、构建与依赖审计结果见下方运行记录；安装会访问包仓库并执行依赖安装脚本，审计可能向 npm registry 发送依赖清单。未拉取模型、未连接线上业务账户。

```sh
cd "$T/frontend"
npm ci --no-audit --no-fund
npm run build
npm audit --json > "$T/npm-audit.json"
cd "$T/backend"
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

不要将这份候选记录当成目标机运行报告；迁移需隔离库和新端口、显式 `DATABASE_URL`，按 `docs/deployment/RUNTIME.md` 先备份，再使用一致的源版本与目标依赖验证；不得对现有共享库试跑。

## 本次运行结果

- 干净归档前端 `npm ci --no-audit --no-fund` 成功，安装 372 包；`npm run build` 成功构建游客与管理端（Vite 7.3.3），两端均有大于 500 kB 的 chunk 警告。构建通过不证明浏览器交互或业务正确。
- `npm audit --json` 返回 17 个条目：2 critical、9 high、5 moderate、1 low。涉及直接依赖 vite、axios、dompurify、vue、@gltf-transform/cli 等，也含传递依赖；严重度为工具报告，尚未逐条核对公告、实际锁版本、生产暴露和可利用性，不能直接视为 17 个可利用漏洞。修复需要前端负责人逐项比对公告和升级兼容性，重跑构建与回归；不建议盲目 `npm audit fix --force`。审计请求向 registry 发送依赖信息。
- 后端隔离 Python 3.13 环境执行 `.venv/bin/pip install -r requirements.txt` 在依赖解析期间达到 120 秒超时并被终止（退出码 143）；日志包含 PyTorch CPU 索引读取超时重试和依赖版本回溯。不能据此断定依赖无法安装，也不能宣称后端安装或迁移通过。

## D2：游客包素材逐项边界

范围为基线干净归档的游客构建，实际 110 文件及 SHA-256 见 [deploy-tourist-dist-sha256.txt](evidence/deploy-tourist-dist-sha256.txt)。`frontend/scripts/prepare-public.mjs:16-18` 无条件复制 `public/assets`、`models`、`motions`、favicon 到两个应用的 public staging，不以运行时是否使用作为过滤条件；Vite 还打包源码直接引用的文件。下述「进入 dist」不等于浏览器自动请求或自动播放；配置、页面和用户交互会改变实际请求。

| 资产 | 来源及当前许可证据 | 默认行为与实际 dist | 决策 |
|---|---|---|---|
| `models/林二女.vrm` | 本次直接解析 VRM 1.0 meta：作者 lyn、`avatarPermission=onlyAuthor`、`commercialUsage=personalNonProfit`、`creditNotation=required`、`modification=prohibited`、`allowRedistribution=false`；来源由旧分支提供，不代表拥有授权。 | `avatar-presets/index.js:5-30` 默认 monk；`useVisitorConfig.js:5` 同样默认 monk，后台配置可覆盖；在游客 dist。 | 未获权前不外发、不假设能作商业使用。 |
| `models/hanfu-small-sleeves.vrm`、`hanfu.vrm` | 两个文件 metadata 均为 lixun，权限字段同上；是否为经过禁止修改的衍生物需权利人复核。 | 均进入 dist；前者是 hanfu 预设，后者即使未使用也复制。 | 两者均不可外发，待书面授权或替换。 |
| `models/male-guide.vrm` | metadata 作者 `pixiv VRoid Project`，其余同上；作者字段不是授权文件。 | modern 预设，进入 dist。 | 未获权前不外发。 |
| 欢迎页动作 `motions/双手挥手欢迎.glb` | 未找到逐项来源或许可。 | `HomePage.vue:105-109` 请求动作名 `two_hand_wave`；但 `avatar-actions.js:564-594` 活动白名单不含此名，`ThreeAvatar.vue:961-966` 会拒绝，故不应声称实际自动播放或自动请求；文件仍进入 dist。 | 未核权不外发；修复欢迎动作时使用经授权动作或代码生成动作。 |
| 导览意图：`ningling_cupped_greeting.vrma`、`ningling_exhibit_draft.vrma`、`ningling_farewell_wave_candidate.vrma`、`ningling_remind_draft.vrma`；思考 `思考.glb` | `avatar-actions.js:730-743` 为 monk 意图映射；`motions/CREDITS.md:15-45,56-72` 记载部分 TK256 MIT 姿态参考、模型绑定与草稿未经分发许可；`思考.glb` 无逐项许可。 | 这五项均在 dist；意图被触发才可能请求，不代表首屏全部播放。 | 模型绑定草稿先全部排除；`思考.glb` 待确权。 |
| 其余 `motions/*` | `CREDITS.md` 明列部分 `open_*`/`applaud_*` 源于 TK256 MIT，`cc0_idle`、`cc0_talking` 为 Quaternius CC0；其他 GLB/VRMA 及模型特定草稿不可从目录整体推断已授权。 | 全部复制，包括手动预览、未注册和未使用文件，许可证与 credits 也在 dist。 | 逐文件允许清单；保留可验证的 MIT/CC0 原文、署名及衍生链，不能因源动作 MIT 就推定绑定受限角色的衍生物可外发。 |
| `assets/garden-wide-*.webp`、`garden-portrait-*.webp` | `docs/experiments/minimax-scene/ASSET_LICENSES.md:3-7` 记载 Poly Haven Chinese Garden，Andreas Mischok，CC0，含处理过程；本次未访问上游。 | 两张均进入 dist；`guide-page.css` 按布局引用；管理员背景等可改变显示。 | 复核原始许可及处理记录后纳入允许清单。 |
| `assets/garden-ambience-*.mp3` | `GARDEN_ATMOSPHERE_REVIEW.md:5-9` 记载本地合成、无外部采样；作者及项目对外授权仍需确认。 | `GardenAtmosphere.vue:37,43,65-93` 静态构建进 dist；默认 `optedIn=false`、点击后才加载播放。 | 确认创作与分发授权，否则构建期移除并隐藏入口。 |
| `assets/bg-scenic.png` | `ASSET_LICENSES.md:15` 仅称旧分支提供，无图片授权。 | `HomePage.vue:3` 和 `useScenicBackground.js:5` 默认使用，`LandingPage.vue:76` 也引用；进入 dist，管理员配置可覆盖。 | 不外发，换为确权图片或代码绘制背景。 |
| `assets/slides/*.png` 共 22 张 | `touristCatalog.js:4-25` 为景点图引用；`SOURCE_REVIEW.md` 为事实来源，不是图像授权，未发现逐图权属证据。 | 每张均自动复制进 dist，按界面使用才请求。所有文件名及 hash 见证据清单。 | 每张单独确权，否则替换为项目原创占位图或不引用；不能仅隐藏 UI。 |
| `favicon.svg`、`offline/map/placeholder-scenic-map.svg`、`assets/guide-name-serif-*.ttf`、`assets/licenses/NotoSerifSC-OFL.txt` | 前两项是否原创需权利人确认；字体附 OFL 原文，但仍应核对字体来源、改造及署名。 | 均在游客 dist，离线资源由 staging 包含。 | 全文件建立来源与许可台账，连同字体许可一起检查。 |

**可工作的无受限素材交付方案（待开发，不是现有包）**：默认改为项目自有/已明确授权的人物或页面 SVG 形象；无人物模型也能进入导览、问答和文字交互，不可依赖下载受限模型来补齐。对动作使用经确权的通用程序化动作或安全静态姿态，不复制任何角色绑定草稿；全部 public 资源改为按用途、许可证和目标站点的构建白名单，默认拒绝未知资源；替换未知背景/景点图为原创或已获授权的替代，移除未获权音频且同步隐藏开关。**不要仅在构建后删除文件**：代码引用、管理员预设、离线缓存、旧 release 和浏览器 service worker 缓存均可能继续请求或提供旧资源，需同步处理并验证；对已外发包的处置另由权利人和发布负责人决定。

建议归属与验收：前端负责人修改 `frontend/scripts/prepare-public.mjs`、`frontend/src/components/avatar-presets/index.js`、`frontend/src/utils/avatarConfig.js`、`frontend/src/components/avatar-actions.js`、`frontend/src/views/HomePage.vue`、`frontend/src/components/guide/GardenAtmosphere.vue`、`frontend/src/composables/useScenicBackground.js`、`frontend/src/constants/touristCatalog.js` 及相关模板；同时审查管理端预设、后端返回模型配置、离线 SW 和发布脚本。素材负责人维护逐文件证据/授权、可分发清单及衍生链；测试负责人在干净构建对两个 dist 全量哈希/路径白名单校验，检查源码引入和哈希重命名资源、压缩包、静态发布目录、旧版本保留策略及 SW 缓存；浏览器断网和在线分别走欢迎页、导览、背景、动作、声音、管理端切换，验证无 404、无受限资产请求且核心交互可用；对下载型外部静态资源同样审计。授权未决时不得以测试通过替代权利证明。

## D2：后端解析诊断

最初 120 秒尝试可确证发生过 `download.pytorch.org/whl/cpu/rpds-py/` 的 15 秒 read timeout 后重试；随后从 PyPI 获得 `rpds-py` metadata，并出现 kubernetes 版本回溯（37.0.3 至 36.0.3）。因此这是**可观察的延迟因素**，不是已经证明的唯一阻断；未出现明确无解或不可用包错误。按本次测试时间，直接 curl：PyPI 的 `rpds-py`、`kubernetes` simple 页面 HTTP 200，PyTorch CPU index 对两者 HTTP 403；不同请求、缓存与环境会变化。全量 requirements 的 extra index 会被解析器查询，不能据此推断 PyTorch 官方对任意包提供索引或 403 一定导致失败。

独立 venv 中使用单一官方 PyPI 且 `--no-deps` 成功下载 `rpds-py 2026.9.1` 与 `kubernetes 36.0.3` wheel，证明这两个具体 wheel 在本机 Python 3.13/macOS arm64、当时 PyPI 路径可取；不证明依赖闭包可解。原始短探针命令和精确输出见 [deploy-resolver-probe.txt](evidence/deploy-resolver-probe.txt)。另一次干净 venv 全量安装使用独立 pip cache、超时 15 秒和一次重试，最终退出 1：`Connection broken: IncompleteRead(16384 bytes read, 1260001 more expected)`；[完整日志](evidence/deploy-pip-retry.log)未给出出错 URL/文件名，不能归因给最后打印 metadata 的 `importlib-resources` 或具体索引。该次确认传输中断阻止安装，尚不能判定是否存在其他阻断；不把探针成功等同完整安装。平台锁方案应针对目标 Linux 分开锁定 PyPI 与 Torch 来源、生成完整依赖与 hashes，再以干净环境离线或指定源验证；具体锁文件和工具选择需工程负责人按目标平台设计，不能直接把 macOS 解算结果当 Linux 锁。

## D3：隔离安装及数据库证据边界

总控在 [postgres-acceptance.md](postgres-acceptance.md) 记录空库及两个历史迁移点升级、PostgreSQL 专项 53 passed，另在隔离库与真实本地 Chroma 上 34 passed；前者使用已有依赖环境，后者使用私有 overlay，均不是干净依赖安装证据，也不覆盖真实运营旧库、生产容器或多机恢复。

首次只用 PyPI 的 pip 安装仍因 `IncompleteRead` 退出 1。最后打印 `kernels` metadata，但报错没有 URL，不能归因于特定包。失败日志保留：[pip 尝试](evidence/deploy-d3-pypi-install.log)。

复现（从仓库根执行；`T` 为私有临时目录）：

```sh
T=$(mktemp -d "${TMPDIR%/}/deploy-d3.XXXXXX")
git show 392c853:backend/requirements.txt | grep -v '^--extra-index-url ' > "$T/requirements-macos.txt"
cd "$T"
python3.13 -m venv .venv
PIP_CONFIG_FILE=/dev/null PIP_INDEX_URL=https://pypi.org/simple PIP_EXTRA_INDEX_URL= PIP_CACHE_DIR="$PWD/pip-cache" \
  .venv/bin/python -m pip install --timeout 30 --retries 3 -r requirements-macos.txt > install.log 2>&1
```

临时副本仅去掉 `--extra-index-url` 行、保留所有直接依赖和平台标记；此举只适用于本次 macOS 测试，不能说明 Linux `torch==2.12.0+cpu` 在 PyPI 可安装，也未修改仓库。后续独立平台锁的前置条件：确定 Linux CPU 架构、Python patch 与基础镜像 digest；分别确认 Torch CPU wheel 和普通依赖的可信来源及适用平台；在可靠网络下完整解算并固定**全部**传递依赖、工件与哈希，留存来源清单；随后从隔离环境按锁重装、`pip check`、离线最小导入及功能回归，避免把本机 macOS 候选或 Q3 overlay 当作目标锁。锁定工具、包仓策略和可重复构建流程仍须目标平台实际验证。

### D3 复验：macOS 后端干净安装成功

在独立 macOS arm64 Python 3.13.16 venv 中，以同一个仅移除 CPU extra-index 的 requirements 副本、官方 PyPI 和 uv 0.13.7 重试，成功解析并安装 **123 个包**。`pip check` 退出 0；Alembic、Chroma、FastAPI、Torch 和 SentenceTransformers 最小导入在系统沙箱禁止出站时通过。见[检查输出](evidence/deploy-macos-runtime.txt)。

在仓库根用同一版本解释器和 uv 复跑：

```sh
umask 077
T=$(mktemp -d "${TMPDIR%/}/deploy-d3-uv.XXXXXX")
mkdir "$T/home"
git show 392c853:backend/requirements.txt | grep -v '^--extra-index-url ' > "$T/requirements-macos.txt"
python3.13 -m venv "$T/venv"
UV=$(command -v uv)
env -i HOME="$T/home" PATH=/usr/bin:/bin UV_CACHE_DIR="$T/cache" \
  "$UV" --no-config pip install --python "$T/venv/bin/python" \
  --default-index https://pypi.org/simple -r "$T/requirements-macos.txt"
"$T/venv/bin/python" -m pip check
```

这一环境也从固定 BGE 模型目录离线得到两条 512 维有限数值向量，支持本机真实模型推理；对照及检索生命周期另见 [研究实测](research-method-and-evidence.md)。该安装结果不能替代目标 Linux Compose、镜像 digest 和平台传递依赖哈希锁。

## 备份与恢复的本机演练

从 `0006b877bfca3cd416af9170ab936b460f0bd43b` 干净归档，在隔离的 PostgreSQL 17.11 集群迁移 `guide_test_backup`，写一条合成探针，停止写入后再执行 `dump_postgres.py` 和 `backup-state.sh --quiesced`。状态目录只有一个合成文件。`restore-state.sh` 解包到新的 `restore-checked`，再次指定同目录按预期拒绝；展开的状态文件与 dump 均逐字节一致。随后执行 `pg_restore --exit-on-error --no-owner --no-privileges` 到同一隔离集群内另一个空库 `guide_test_restore`，比对两库的 Alembic head `f8a1b2c3d4e5`、默认检索策略种子和探针，均一致。受限目录与 `umask 077` 下的归档权限为 `0600`；集群已停止。

首次恢复使用系统 `python3`（3.9.6），因不识别解包的 `filter` 选项失败；把 Python 3.13.16 放到本机 `PATH` 首位后复跑成功。此轮确认脚本和真实本机数据库的分步恢复；未运行 Compose 停机/恢复编排、真实索引卷恢复、异常时序、目标角色权限或生产数据。
