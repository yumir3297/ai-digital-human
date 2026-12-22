# 本机竞赛验收复核

运行源码固定为 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`。基础回归、两站私有制品、知识版本、检索与恢复详见[同源验收报告](rc-acceptance.md)。本轮补验原来因夹具或数据库条件跳过的测试；现场使用隔离的本机双站、合成资料和模拟行程提供方。

## 现场操作卡

| 入口 | 地址或文件 |
| --- | --- |
| 管理台 | [http://admin.localhost:19244/](http://admin.localhost:19244/)，本机合成密码 `synthetic` |
| 游客站 | [http://guide.localhost:16244/](http://guide.localhost:16244/) |
| 上传夹具 | `eval/results/competition-rc-db06e2b-handoff/private-evidence/inputs/` 中的 `synthetic.docx`、`synthetic-scan.pdf` |

用本机 Chrome 打开两站。每次启动使用全新临时库；重启需重新上传资料和创建行程。同一运行中的页面刷新会保留已保存的后端状态。

| 角色 | 实际操作 | 要看到的结果 |
| --- | --- | --- |
| 管理员 | 登录 → 知识管理 → 上传 `synthetic.docx` → 上传并解析。编辑「合成导入景点」，将分类选为「景点信息」，填写景点编号 `synthetic-docx-demo`，提交后再点「发布」。 | 发布前是草稿；发布任务完成后版本变为已发布。启用本机 OCR 时，可用 `synthetic-scan.pdf` 展示只读原件与草稿。 |
| 游客 | 打开游客端 → 键盘输入「合成导入景点是什么？」 → 文字记录 → 查看本条参考资料 → 点行内编号。 | 回答有出处，引用指向 `synthetic.docx`，编号高亮对应资料。地图为示意；低分辨率下可展开查看。 |
| 游客与评委 | 游客打开「智能路线」→ 新建空白游览 → 升级为 V2 行程。收起导览工具后通过键盘发送「演示：行程增加十分钟休息」；等提案出现后「确认并保存新版本」，刷新查看。 | 界面标明提案来自本地模拟；只有确认后才出现「演示休息」。评委可检查原行程、提案和保存后版本的区别。 |
| 评委 | 查看原创二维导游、情境导览和示意地图；用[创新证据](rc-research-evidence.md)查看多模态确认、GuideLoop、GuideMatch、DynEvo 的逐例结果。 | 区分运行中的演示与实验图；默认不开放合成预警按钮。模型不可用、门禁拒绝和不提升的实验结果都有记录。 |

演示涉及修改或撤回知识时，先完成一次引用展示。保存新版草稿后重新提问仍应引用旧发布版；新版发布后在新对话里重新提问应引用新版；撤回后旧版不再作为新问答证据。原记录与旧消息不应被当作当前版本证明。

### 启动与停止

演示已在运行时直接打开上面的地址。需要开一场新的演示时，从交付仓库根运行以下命令。这段使用验收机上已准备好的依赖；入口用现存原始私有双站包，不重新构建前端。若只有归档，先在交付目录运行 `shasum -a 256 -c SHA256SUMS`，解出 `private-web.tar.gz`，可用 `PRIVATE_WEB` 指向解出的 `private-web/` 绝对路径。

```bash
P=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode
NGINX_HOME="$P/nginx-candidate.sBqo0F/nginx-1.28.3"
TMPDIR="$P" PY=/Users/yumir/RuanJianBei/backend/.venv/bin/python \
PYDEPS="$P/q2-overlay-v2:$P/deploy-uv.3L107z/venv/lib/python3.13/site-packages" \
NGINX="$NGINX_HOME/objs/nginx" MIME_TYPES="$NGINX_HOME/conf/mime.types" \
PG_BIN=/opt/homebrew/opt/postgresql@17/bin \
KNOWLEDGE_OCR_EXECUTABLE=/opt/homebrew/bin/ocrmypdf \
./docs/final-delivery/rc-browser-probe/serve-demo.sh
```

- 看到 `Demo running` 后即可操作。API `http://127.0.0.1:19204/health` 应为 `200`；空库在首次发布知识前，`/ready` 返回 `503 knowledge_chunks_empty` 是预期状态。启动时核对迁移版本 `f8a1b2c3d4e5`，并比对网关实际返回的双站首页和 `release.json`。
- 前台用 `Ctrl-C` 停止；后台用 `kill -TERM <启动时输出的 PID>`。`PRIVATE_RUN` 下的 `logs/` 保留本次日志。启动器拒绝占用的回环端口，不接管正在运行的实例。

### 交付入口实测

用此入口和随包原始静态制品做了一次独立 Chrome 角色彩排：管理界面上传、发布 DOCX，游客浏览器收到的问答 SSE 引用与发布 revision 一致；扫描 PDF 识别后保留为草稿，下载原件字节一致。该轮未额外启动一次性 worker；由常驻 worker 生成提案，首次确认请求被浏览器中止时仍能重开第 2 版，同一提案重试后刷新读回第 3 版。两段浏览器探针均退出 `0`；重复启动退出 `1`，向原实例发送 TERM 后退出 `143`，五个端口全部释放。随后另起全新库供现场验收。实测命令、探针和原始日志见证据包 `acceptance/offline-verification/demo-launcher/`。

知识发布、改版和撤回，以及视觉确认和 GuideLoop 的关联工作流另用禁 IP 网络的 PostgreSQL/ASGI 在同一源码复跑：**137/137 项断言、51 次请求、14 条 SSE 流，附带回归 94 项通过**。此证据验证真实 API 和状态；视觉提示与人工复核为合成夹具。证据包 `acceptance/offline-verification/workflow.json` 保存逐例记录。

## 独立角色彩排

智能体扮演管理员、游客和评委，通过真实 Chrome 操作从固定 SHA 重建的私有双站。主跑 **7/7 判据**，全新 PostgreSQL、实际 NGINX、独立行程 worker；浏览器、API、数据库分别留证。彩排重建的游客包与交付原包只有预缓存的生成时间引起的清单差异；同一 `buildId`，管理包摘要一致。此处角色计分仅用于本机验收。

| 范围 | 彩排证据 |
| --- | --- |
| 发布与引用 | 管理员上传、编辑并发布 DOCX；游客实际输入问题、点击行内编号高亮相应引用。扫描 PDF 经本机 OCR 后仍为草稿，管理员下载与原文件字节一致，游客看不到原件。 |
| 改版与下架 | 通过管理界面保存 v2 草稿、发布并下架；分三次用新游客会话提问，依次看到 v1、v2、无来源且提示资料不足。目录和 SSE 版本同时核对。 |
| 显式确认与刷新 | worker 生成提案后仍是 v2、无停留点；用户确认后真实刷新文档，再用「智能路线」打开同一行程，读回 v3，只增加一个 10 分钟「演示休息」并标注模拟。 |
| 确认请求断开 | 用新库让浏览器仅中止一次确认请求，网关未收到 POST。页面提示失败且未声称保存，重新打开的 v2、revision 和快照均不变；同一提案恢复确认后只写入一次 v3，真实刷新仍可读。当前提示把网络未送达显示为「提案已失效」，但服务器读回提案仍可确认。此项没有模拟服务器已经提交而响应丢失。 |
| 服务端失败保留 | 已通过的后端测试覆盖过期提案拒绝且版本、快照和进度不改；PostgreSQL 确认锁超时未新增修订，释放锁后用同一幂等键重试成功。worker 外部结果未知时等待用户处理。详见 `acceptance/regression/{backend,postgres-tests}.log`。 |
| 评委与离线 | 原创 2D 导游和 390×844 示意地图可见；真实本机情境评估在 45 分钟给出「常规讲解」、改 20 分钟给出「简短讲解」并提示情境数据不完整；「检索研究预览」清楚说明未执行候选策略。等 SW 接管并缓存后模拟断网，刷新由 SW 返回离线页。 |

证据包 `acceptance/offline-verification/role-browser/ROLE-SCORECARD.md` 索引真实请求、重载记录、SHA-256、退出码和角色脚本。联合补跑因过早断网整组退出 1，保留其中三个通过判据和原始失败；单独等待离线就绪后复跑退出 0。截图仅存于验收机。

## 竞赛静态包与离线交互

用随包双站独立启动随机回环地址，逐文件复核游客端 **39/39**、管理端 **68/68**。原 `offline.e2e.mjs` 预期实景地图和可复制联系电话，在无这两项素材的竞赛包上为 **13/16、退出 1**；电话断言失败后未关闭弹层，导致跑酷点击连带超时。针对竞赛包的临时测试副本更新这两组素材断言后，原有缓存、断网、探测恢复、游戏和三视口等一并通过；交付版入口使用 Node 26.7.0 和原始归档复跑为 **16/16、退出 0**（`static-browser/entry-node26.log`、`final-node26.log`）。SW 正常升级与不完整更新均另测通过。

从仓库根执行 `sh docs/final-delivery/evidence/run-private-offline-e2e.sh "$HANDOFF_DIR" "$NODE" "$PLAYWRIGHT_NODE_MODULES" "$CHROME" "$PRIVATE_TEMP_ROOT"` 可从原始 `private-web.tar.gz` 复跑。脚本校验归档、解包和双站清单；只对临时测试副本应用竞赛素材断言。`PLAYWRIGHT_NODE_MODULES` 指包含 `playwright-core` 的本机依赖目录；所有参数用绝对路径。

合成接口或浏览器环境验证了管理工作台三个宽度、原创导游与文案、过期定位回调隔离、模拟与手工停留点标记，以及暂停状态跨刷新保留。旧预警脚本要求点击暂停期间已禁用的地图入口，保留其退出 1；按当前界面补验时核对了入口禁用和警报详情不跨刷新。真实预警和定位不在该组结论内。原始日志、退出状态和临时调整保存在证据包 `acceptance/offline-verification/static-browser/`。

## 四阶段自动复跑

从交付仓库根目录执行，参数均为已有的本机绝对路径，`PYDEPS` 可由多个目录以冒号连接：

```sh
sh docs/final-delivery/evidence/run-rc-local-acceptance.sh \
  "$PY" "$PYDEPS" "$BGE_PY" "$BGE_MODEL_DIR" \
  "$OFFLINE_NPM_CACHE" "$PG_BIN" "$PRIVATE_TEMP_ROOT"
```

四阶段依次为完整回归、真实本地 BGE、备份恢复、静态双站；每项各有日志与退出码，任一失败即停止。独立角色、W02 和 SenseVoice 各用自己的隔离入口。旧缓存试跑缺少 `zrender-6.1.0.tgz`。另一次并行复跑触发了 `--once` 退出超过 5 秒的断言：任务已处理，整个阶段仍按失败记录。同源单例随后连续 **10/10** 通过（0.50–1.03 秒），未能重现或确定根因。交付版脚本用已准备的缓存再次串行复跑，**四阶段均退出 0**；证据包 `acceptance/offline-verification/four-stage/final/` 及 `worker-timing/` 保留最终日志、两类失败和单例复验。

## 后端跳过项逐项补验

| 原因 | 原全量跳过数 | 补验结果 |
| --- | ---: | --- |
| SQLite 全量缺 PostgreSQL／Chroma 条件 | 66 | 按 pytest node ID（含参数）核对，66 个均在 PostgreSQL 或 Chroma 专项有 `PASSED`。两组总数 53 和 34 另含原全量已通过用例。 |
| W02 需要固定历史迁移和两个空库 | 4 | 同源归档；迁移 reference 到 `f1b4c9d76e20` 后，4 项通过，包含三组回滚/重试与同空库的结构对照。数据库仅由 Unix socket 访问，进程已停止。 |
| 本地 SenseVoice 模型和公开样音缺失 | 1 | 同源归档、固定 INT8 权重和公开 `test_wavs/zh.wav`；原测试文件三项通过，补齐其中一项。转写断言命中“开放时间”，识别结果含语音事件和中性情绪字段；覆盖范围为该条样音。 |

**71/71 个原先跳过的测试 ID 都在独立专项找到通过记录。** 原 SQLite 全量报告继续显示 71 跳过；证据包 `acceptance/offline-verification/backend-skip-coverage.csv` 保留逐项环境与日志的对应关系。

指定本机已验证的 `PRIVATE_TEMP_ROOT`、`PG_BIN`、`PY` 和 `PYDEPS` 后，从仓库根运行 `sh docs/final-delivery/evidence/run-rc-w02.sh`。使用本地固定 W02 历史 blob，只对私有 Unix socket 上的两个临时库执行。输出末尾是 `W02_PYTEST_EXIT` 和私有日志路径。

### SenseVoice 复跑

取 [sherpa-onnx 固定发布资产](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2)，核对归档 SHA-256 为 `7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e`，在装有项目测试依赖及 `sherpa-onnx` 的 Python 环境离线执行。示例中的 `MODEL_TAR`、`PY`、`PRIVATE_TEMP_ROOT` 为绝对路径，`PYDEPS` 为附加依赖目录列表。原测试将模型写成 `D:/A5ScenicGuideModels/...` 相对路径，在隔离目录中建立对应布局，保持测试源码不变。

```sh
SOURCE=db06e2b8978c73d990ed2dc1057e1b043cd4051e
WORK=$(mktemp -d "$PRIVATE_TEMP_ROOT/rc-sensevoice.XXXXXX")
mkdir -p "$WORK/src" "$WORK/home" "$WORK/input/D:/A5ScenicGuideModels"
git archive "$SOURCE" backend > "$WORK/backend.tar"
tar -xf "$WORK/backend.tar" -C "$WORK/src"
tar -xf "$MODEL_TAR" -C "$WORK/input/D:/A5ScenicGuideModels"
cd "$WORK/input"
env -i LC_ALL=C HOME="$WORK/home" PATH=/usr/bin:/bin \
  PYTHONPATH="$WORK/src/backend${PYDEPS:+:$PYDEPS}" PYTHONDONTWRITEBYTECODE=1 \
  DATABASE_URL=sqlite+aiosqlite:///:memory: \
  sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  "$PY" -m pytest -vv -rs -p no:cacheprovider \
  "$WORK/src/backend/app/tests/test_asr_local_sensevoice.py"
```

本机通过日志：`rc-sensevoice.dsUgvF/pytest-final.log`。模型和公开样音仅作本机检查，不随交付制品再分发。固定资产及测试输入使用上游发布资料和本机缓存，由于文档查询配额不足未使用 Context7 核对。
