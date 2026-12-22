# Linux 运行封装（候选）

本文件提供可复现的运行结构，服务器 OS/CPU、内存/磁盘、Docker、数据库、域名/TLS 仍由用户确认后才能冻结为生产配置。当前 Dockerfile 的 Python patch tag 和系统包安装方式是构建候选，**不是**平台 digest 锁或生产供应链证明；平台专用完整 wheel/hash 锁应在目标架构确认后生成。

## 进程职责

| 单元 | 职责 | 启动行为 |
|---|---|---|
| `gateway` | NGINX 静态服务与 `/api`、`/ui-assets` 代理 | 唯一发布宿主机 HTTP 端口；TLS/正式域名待目标拓扑 |
| `api` | FastAPI、知识导入/发布 K01 worker、聊天/ASR/TTS 请求 | `AUTO_MIGRATE_ON_STARTUP=false`、`BOOTSTRAP_ON_STARTUP=false`、`SERVE_FRONTEND=false` |
| `tool-worker` | W02 持久化工具任务 worker | 与 API 同镜像、同配置和持久数据卷 |
| `migrate` | 单次 Alembic upgrade | 仅 `docker compose run --rm migrate` 显式运行 |
| `initialize` | 补齐幂等 quick topics/avatar 基础行 | 仅显式运行；默认不写演示内容 |
| `postgres`（可选 override） | 隔离测试或单机试跑数据库 | 只由 `compose.postgres.yaml` 加入；已有数据库用外部 `DATABASE_URL` |

API 和 worker 共用 `APP_STATE_ROOT`（宿主机目录挂载）与 `model-cache` 持久卷，容器 UID/GID 为 `10001:10001`。`APP_STATE_ROOT` 下包含 Chroma、上传文件和公开展示资源/manifest；模型缓存可按容量策略重建，不打进状态备份。游客端与管理端静态站点分别从 `TOURIST_WEB_ROOT`、`ADMIN_WEB_ROOT` 只读挂载；每个根目录用 `releases/<release-id>` 保存不可变版本，`current` symlink 原子指向当前版本，`previous` 记录上一个版本。使用 `deploy/scripts/publish-static.sh`、`rollback-static.sh` 独立切换站点，不重启 API/worker，也不运行迁移；静态切换与后端发布/回滚由共同的绝对 `DEPLOY_LOCK_FILE` 互斥。`deploy-backend.sh` 在停止网关/API/W02 后生成 PostgreSQL 快照和状态归档，再运行同镜像迁移/初始化并启动；备份恢复脚本只恢复到新的 `restore-*` 暂存目录，不直接改数据库或覆盖线上目录。Compose 不会在 `up` 时自动迁移或初始化。

CASS 情境导览通过 `CASS_ENABLED` 控制，运行模板默认关闭；开启后新增游客端 `GET /api/guide/bootstrap` 与 `POST /api/guide/decision`，不写行程、不替代 V01 用户确认。`CASS_DEMO_ENABLED` 仅在本地/比赛演示需要模拟场景时开启，生产默认必须保持关闭。游客 release manifest 声明 `guide-context-v1` 后端能力要求。

## 本机静态配置检查

部署宿主机的 `PATH` 应优先使用经核验的 Python 3.13 解释器（先执行 `python3 --version`）；`backup-state.sh`、`restore-state.sh` 和后端发布脚本都使用宿主机 `python3`，与容器内的 Python 分开。恢复前用同一解释器在隔离环境演练；较旧的系统 Python 可能在读取备份时缺少安全解包参数。

```sh
(umask 077; cp -n deploy/runtime.env.example deploy/runtime.env)
# 编辑 deploy/runtime.env：填强随机管理员密码/token secret、数据库 URL 和供应商凭据。
mkdir -p var/nginx/generated var/www/tourist var/www/admin var/lib/scenic-guide
python scripts/render_api_policy.py --check
python scripts/render_api_policy.py --render-nginx var/nginx/generated \
  --tourist-host guide.example.org --admin-host admin.example.org \
  --max-files 1 --max-file-bytes 52428800
# runtime.env 中 NGINX_CONFIG_ROOT 应为 ../var/nginx/generated。
docker compose --env-file deploy/runtime.env -f deploy/compose.yaml config --quiet
```

`deploy/runtime.env` 需要仅部署账号能读取，已有文件请核对权限。此文件已从 Git 和 Docker 构建上下文排除；交付包只包含 `deploy/runtime.env.example`。正式环境应由秘密管理服务保管运行值。

真实服务器要把 `APP_STATE_ROOT`、`TOURIST_WEB_ROOT`、`ADMIN_WEB_ROOT`、`NGINX_CONFIG_ROOT` 改成该机独立绝对路径；由部署账户创建并设置目录所有权。API 容器以 UID/GID `10001:10001` 访问 app state，静态发布账户需要写各站点 `releases/` 目录。不要把生产状态路径放到仓库 checkout 或临时目录。

PostgreSQL 可选 override：

```sh
docker compose --env-file deploy/runtime.env \
  -f deploy/compose.yaml -f deploy/compose.postgres.yaml config --quiet
```

单独检查候选镜像时，可从仓库根目录用提交归档构建：

```sh
: "${SOURCE_SHA:?Set the full, accepted runtime source SHA}"
git archive "$SOURCE_SHA" .dockerignore deploy/backend.Dockerfile backend data/processed \
  | docker build --build-arg SOURCE_SHA="$SOURCE_SHA" \
    -f deploy/backend.Dockerfile -t scenic-guide-backend:candidate -
```

`git archive` 只取该提交中的构建输入。正式 Compose 发布时，先把同一提交完整展开到全新目录，按上文单独提供运行配置和状态，在 `deploy/runtime.env` 中设置对应 `SOURCE_SHA`。从该目录用发布时同一组 Compose 文件、环境和平台执行 `docker compose --env-file deploy/runtime.env -f deploy/compose.yaml build api`，据此生成候选清单。发布脚本必定再次执行 `build api` 并比对镜像 ID；独立 `docker build` 的镜像不能用来生成这份清单。若 ID 不一致，先核对构建输入与依赖锁，再重新验收候选镜像。

部署前须确认镜像平台和最终 digest；`requirements.txt` 含 Torch CPU index 且部分传递依赖没有版本/hash，当前 Dockerfile 不使用 `--require-hashes`。目标机确认后生成完整平台锁，验证安装清单后再替换候选安装层。

后端部署候选清单由 `scripts/package_backend_release.py` 写入新文件；传入 `--source-sha "$SOURCE_SHA"`（与 `deploy/runtime.env` 中同一个完整 SHA，提交归档没有 `.git`）、Docker 读取的 `--image-id` 以及同一源码核实的 `--schema-head`。构建会把此 SHA 写入 OCI `org.opencontainers.image.revision` 标签。能力列表逐项对应接口契约，游客当前要求包括 `visitor-config-v1`、`chat-sse-v1`、`tourist-feedback-v1`、`guide-context-v1`，不可从健康状态推断。`deploy-backend.sh` 使用 Docker Compose v2 `config --format json` 从命名的 `api` service 读取镜像，不能依赖 `config --images` 输出顺序；停机前再次比对真实构建 image ID 和标签 SHA，并在迁移后比对实时 schema head 和接口响应；完成后原子提升 current 元数据。

## 一次性数据库动作

先阻止新写入，停止旧 API/K01/W02 并确认进程退出，完成数据库和文件状态备份，再执行：

```sh
docker compose --env-file deploy/runtime.env -f deploy/compose.yaml run --rm migrate
docker compose --env-file deploy/runtime.env -f deploy/compose.yaml run --rm initialize
```

Compose 文件不会代替维护窗口、旧进程排空、数据库备份或恢复验证。`migrate` 与 `initialize` 都使用同一候选 API 镜像和环境；重复初始化只补缺失基础数据，不覆盖运营行。

备份操作须使用受限的备份目录和 `umask 077`。在隔离恢复演练中，用 `restore-state.sh --archive "$STATE_ARCHIVE" --target "$NEW_RESTORE_STAGE"` 验证并展开备份，其中目标是尚不存在的 `restore-*` 目录。脚本只恢复到暂存目录；其 `database.snapshot` 需要单独还原到空白的隔离 PostgreSQL 数据库并核对 schema 与业务样本。执行前应明确核对主机、目标库和路径，并验证文件卷与数据库来自同一停写窗口。[本机演练](../final-delivery/rc-acceptance.md#同一源码的实测结果)未覆盖正式 Compose 或生产数据。

启动前需在仓库根目录执行两个独立构建。在干净的源码提交上分别打包；清单记录源码 SHA、锁定的 Vite 版本、后端能力需求和全部静态文件 SHA256。

```sh
: "${SOURCE_SHA:?Set the full, accepted runtime source SHA}"
npm --prefix frontend run build:tourist
npm --prefix frontend run build:admin
python scripts/package_frontend_release.py --app tourist --source-sha "$SOURCE_SHA" --release-id tourist-20261108a --dist frontend/dist/tourist --output var/releases/tourist/tourist-20261108a
python scripts/package_frontend_release.py --app admin --source-sha "$SOURCE_SHA" --release-id admin-20261108a --dist frontend/dist/admin --output var/releases/admin/admin-20261108a
deploy/scripts/publish-static.sh --app tourist --web-root "$TOURIST_WEB_ROOT" --backend-release var/backend-release.json --release-dir var/releases/tourist/tourist-20261108a --lock-file "$DEPLOY_LOCK_FILE"
deploy/scripts/publish-static.sh --app admin --web-root "$ADMIN_WEB_ROOT" --backend-release var/backend-release.json --release-dir var/releases/admin/admin-20261108a --lock-file "$DEPLOY_LOCK_FILE"
```

上述命令只用于受控的私有站点。打包器拒绝 `--purpose external`，不生成制品；发布和回滚拒绝清单标记 `purpose: external` 的包，不生成新 release 或切换 `current`。`licensed-showcase` 表示通过约定的构建内容检查；公开分发仍须满足[权属和放行条件](../final-delivery/release-acceptance.md#放行条件)。

打包器要求默认展示模式的 Vite 清单和完整构建模块清单，拒绝内部资产、旧素材路径、未授权在线瓦片端点及源码地图。输入 `dist` 只读，输出须在 `frontend/dist` 之外且不得与输入相交。新版包按固定锁和 `scripts/third_party_notice_sources.json` 收录双站实际通知，并记录运行时依赖、安装别名、生成及内嵌代码的来源。DOMPurify 的 Apache-2.0 或 MPL-2.0 选择仍在 `license_review_pending`。发布和回滚核对通知覆盖及文件哈希；新版包须与操作者使用的锁文件和通知映射一致，变更这两份文件前应在隔离站点确认现有 `current` 和回滚目标的兼容性。

启用前先确认 Web 根目录不存在普通目录或文件形式的 `current`。若已有旧式 `current` 目录，工具会拒绝操作；先在站点根目录之外备份/隔离该目录，再确认旧域名根切换计划。`current` 已是指向本站 `releases/` 下的展示包时可继续发布，历史私有游客包要求历史路径和固定哈希的 Leaflet 三字段通知，旧管理包通知为空。回滚只指向同站点的已验展示包；切换不合并历史文件。目标服务器根目录、域名、HTTPS、CSRF trusted origin 仍须按实际拓扑确认。

静态 `current` 切换只改变服务器端符号链接，不会删除历史 release，也不能收回旧 SW、旧标签页或已分发包。上线展示包前，维护人员须单独规划既有站点的迁移/隔离、SW 更新窗口及 CDN/HTTP immutable 缓存失效；先验证新 SW 可安装且旧缓存回收条件，再切流量并观察。长期打开/离线客户端、预缓存失败客户端、浏览器其他缓存空间、旧域名/CDN 和外发文件不保证随切换更新或清除。不要删除历史部署来“强制更新”；如须撤回已分发素材，应另行处理外部分发和缓存责任。

示例命令中的站点根、后端清单、lock 和 release 目录须从已确认的服务器清单配置到当前 shell；Compose `--env-file` 不会自动导出 shell 变量。

后端发布仅允许维护窗口操作；先确认 W02 队列已经排空，且 API/K01/W02 写服务可停。`deploy-backend.sh` 要求操作者显式传 `--confirm-maintenance-window --w02-drained`，停止容器后检查旧进程、生成 PostgreSQL dump 和 app-state 归档、再迁移/初始化；在 API/W02 启动前会用一次性CLI核对数据库schema head，启动后再核对一次并做公开/受保护接口契约检查，然后启动gateway并运行容器内 `nginx -t`。全部通过后才原子更新 `current/backend-release.json`。执行shell的环境必须由秘密管理器提供 `DATABASE_URL`（脚本不会从Compose env file取密码，也不会把密码作为pg_dump argv参数），不要通过命令行裸写密码。部署失败会停止gateway/API/W02，等待复核备份和迁移结果；不会自动对生产库restore。

```sh
deploy/scripts/deploy-backend.sh --confirm-maintenance-window --w02-drained \
  --compose-file deploy/compose.yaml --env-file deploy/runtime.env \
  --candidate-release /srv/scenic-guide/releases/backend-candidate.json \
  --current-backend-release /srv/scenic-guide/releases/current/backend-release.json \
  --frontend-release /srv/scenic-guide/web/tourist/current/release.json \
  --frontend-release /srv/scenic-guide/web/admin/current/release.json \
  --state-root /srv/scenic-guide/state --backup-dir /srv/scenic-guide/backups \
  --lock-file /srv/scenic-guide/run/deploy.lock
```

生产模板按 `KNOWLEDGE_IMPORT_MAX_FILES` 和 `KNOWLEDGE_IMPORT_MAX_FILE_BYTES` 计算 multipart 总预算。当前 runtime 示例为 1×50 MiB，网关预算为 55 MiB；开发默认 20×50 MiB 会渲染为 1009 MiB。修改服务端限额后，须用相同参数重新生成 NGINX 站点配置，不得只改 API 环境值：

```sh
python scripts/render_api_policy.py --check
python scripts/render_api_policy.py --render-nginx var/nginx/generated \
  --tourist-host guide.example.org --admin-host admin.example.org \
  --max-files 1 --max-file-bytes 52428800
```

## 状态端点

- `/health` 是进程活性检查；它不证明数据库 schema、知识内容或模型已可用。
- `/ready` 检查数据库与检索/供应商可用状态，可在空库或模型缺失时返回 503；不能把它当作进程重启策略。
- `ASR_PROVIDER=bailian` 时，`/ready` 检查四项内部 ASR 配置及 `ASR_PUBLIC_AUDIO_BASE_URL` 非空；地址缺失时报告 `bailian_asr_public_audio_base_url_missing`。该检查不探测公网可达性，也不提供录音访问控制。公开录音未获授权的环境继续使用 `ASR_PROVIDER=stub` 或保持公网地址为空；百炼模式下地址为空时，浏览器上传会降级为不可用。
- API 的 schema head 检查通过 CLI `python -m app.cli.deployment` 显式执行；API 启动不会自动修复 schema。

最终生产验收仍需目标 OS/架构、真实数据库副本、镜像 digest、容量峰值和真实 HTTPS 域名；此文件不代表已部署。
