# I8｜知识导入与理解错误独立复验

**当前结论：`d841927 → 783e6a8` 可按顺序合入 I8。** 详见下方[续修复验](#续修-783e6a8独立复验)。初审时 `d841927` 单独不通过：导入 worker 外层仍会记异常原文，启用 OCR 后的四类可操作提示被统一降级，旧 job 的非标准 `stage` 也仍会直出。

## 阻断项（按严重性）

| 级别 | 证据与影响 | 修复建议 |
| --- | --- | --- |
| 高 | [`jobs.py:73–89`](../../backend/app/services/knowledge/jobs.py#L73) 的 `run_import_worker` 外层仍用 `logger.exception`。在真实 worker 领取已排队 job 时，只替换私有测试会话的领取写入，令它抛出带合成标记的异常；候选和基线均将标记与 traceback 写入 worker 日志，job 仍为 `queued`。常规解析失败不走这个分支。若实际持久层或队列异常含 SQL 参数、路径等，可能进入日志；未验证生产日志的采集和访问范围。 | 外层也只记受控阶段、异常类型及已知 job ID，不记原异常、traceback 或异常链；保留退避与取消语义。补真实 worker 循环的领取故障回归，不只测 `run_import()`。 |
| 中 | [`imports.py:40–65,547–570`](../../backend/app/services/knowledge/imports.py#L40) 的固定文案缺少 [`ocr.py:17–59`](../../backend/app/services/knowledge/ocr.py#L17) 发出的 `ocr_unavailable`、`ocr_busy`、`ocr_timeout`、`ocr_failed`。用私有 OCR 替身、锁替身及不存在的可执行路径，在真实导入 runner 分别走配置不可用、繁忙、超时、退出失败四条分支：基线保留相应提示；候选在 job、源版本及管理 API 一律变为 `parse_failed: Document import failed.`，状态仍为 `failed`。管理员无法区分检查配置、稍后重试或人工处理。普通 `needs_ocr` 的人工提取/OCR 提示仍保留。 | 为四个既有码补固定可操作文案；对 API 及 job/batch/source-version 持久化做回归，不回传原异常或 CLI 输出。 |
| 中 | [`knowledge_imports.py:76–89`](../../backend/app/api/knowledge_imports.py#L76) 投影了 `error`，但直接返回 `job.stage`；基线 `imports.py` 的上传 `except AppError` 分支曾把 `error_code` 原样写入 `stage`。旧 job 模拟一条非标准错误码：候选详情、recent、同幂等键 POST 的 job/batch `error` 均已脱敏，但三条响应的 `jobs[].stage` 原样带出标记。现有内置上传错误码为固定值；未发现普通上传可将任意原文写入该字段，也未查真实历史库。 | 在读侧对 stage 用独立状态/错误码白名单，未知旧值按失败等通用阶段投影，不改 ORM 原值；用旧数据夹具同时检查响应所有字段。 |

## 已通过的路径

- **旧数据读侧。** 实际 `main:app` 用正常 `/api/auth/login` 登录并携带返回的令牌；无令牌的创建、详情、recent、retry、理解 POST/GET 返回 401。旧 job 的已知前缀加私有后缀、未知原文前缀，在详情/recent（200）和同键创建（202）的 `error` 均只返回固定文案，batch `error` 由投影后的 job 聚合。单独预置的旧 `ImportBatch.error` 不出站（基线也不直接读取它）；旧理解 GET（200）同样脱敏。读请求不改旧值；已有数据库原文并未由此清理。[服务内部 `get_batch()`](../../backend/app/services/knowledge/imports.py#L574) 仍返回原 ORM job 并聚合原始 `job.error`，这不是已观察到的 HTTP 泄露，不能绕过投影直接序列化。retry（202）将失败 job 回到 `queued` 并清除 job、batch、关联源版本错误；同一批次用真实 JSON 解析再次处理成功。没有源版本的存储失败重试后仍得到 `missing_source_version`。
- **固定码不是原文透传。** [`project_error`](../../backend/app/services/knowledge/imports.py#L69) 只用第一个冒号前的完整字段做精确查表，返回固定码和固定文案；未知前缀（含多余字符、换行）走兜底，恰为已知码的裸值或后接任意文字的值只选择该固定文案。新任务的合成 `AppError` 也验证了未知原始码和已知码后拼接原文两种情况。已知前缀可影响**选择哪条固定提示**，不能借 `error` 输出任意文本；旧 `stage` 是单独的缺口。建议新写入直接对结构化 `error_code` 精确匹配，把字符串前缀解析只留给旧数据兼容。
- **新任务常规失败。** 私有存储替身抛出 `OSError`/`AppError`，实际创建响应及新 job/batch 未写原文。真实导入 worker 执行解析替身抛出的合成 `RuntimeError`、`needs_ocr` 及真实 JSON 形状校验失败：job/batch/source version 的错误字段与详情没有标记，常规 logger 能按 job ID 关联且无标记、无 traceback；失败不产出文档块。基线中存储/解析原文会出现在上述测试路径中。
- **理解、校验与公开性。** 实际理解 POST（202）/GET（200）经私有供应商传输替身验证网络层异常、坏 JSON、引用不存在的证据及合法结果。新失败 run/API 不含原文，仍有对应固定错误码；失败运行创建草稿返回 409。成功 run 的幂等重读、已验证的输出和创建草稿（201）正常。导入与理解均只创建未发布草稿，公开知识查询条件不返回草稿。缺省幂等键 422、错配文档 ID 400、未知批次/无源块 404，以及单文件扩展名/空文件/大小状态未观察到回归。定向用例覆盖过期或被接管的 SQLite 租约不能落草稿或覆写失败状态，另覆盖重导入、源文件下载、可见性和就绪配置。

## 版本、命令和证据

| 被测版本（从 `git archive` 冻结到私有目录） | 定向 pytest | 独立 API / worker 探针 |
| --- | --- | --- |
| 基线 `0a6a6a3` | 80 通过，1 条依赖弃用警告 | 复现原文；四类 OCR 提示仍可区分 |
| 候选 `d841927`（`/Users/yumir/RuanJianBei-i8`） | 82 通过，1 条同样警告 | 验证正常路径已脱敏，复现上述阻断项 |
| 集成 `0006b87` + `git diff 0a6a6a3 d841927`（仅在临时归档应用） | 82 通过，1 条同样警告 | 与候选相同；保留 `0006b87` 的 FAQ/readiness 测试隔离 |

- `git diff --check 0a6a6a3 d841927` 及集成归档的 `git apply --check` 通过。定向命令在三个归档的 `backend` 下运行：

  ```sh
  python -m pytest -q -p no:cacheprovider app/tests/test_knowledge_imports.py \
    app/tests/test_knowledge_ocr.py app/tests/test_knowledge_reimport.py \
    app/tests/test_knowledge_source_download.py app/tests/test_knowledge_visibility.py \
    app/tests/test_knowledge_workspace_e2e.py app/tests/test_knowledge_understanding_preview.py \
    app/tests/test_understanding_acceptance.py app/tests/test_readiness_configuration.py
  ```

- 本机私有证据：`$TMPDIR/opencode/i8-review.YFmgnD/`（此处 `$TMPDIR` 指系统临时根），`/bin/zsh run-regression.sh`、`/bin/zsh run-probe.sh` 及 `probe.py`；输出为 `{baseline,candidate,integration}-isolated-pytest.txt` 和 `*-verify-probe.txt`。探针断言包含“应复现的缺口”，退出码 0 不表示验收放行。
- 隔离：实际应用路由/鉴权与 worker 循环，进程内 ASGI，不启动生产 lifespan；每个版本使用全新合成 SQLite、上传目录和干净环境，供应商、OCR 及异常仅用私有替身，macOS sandbox 禁止网络。未检查真实历史库、PostgreSQL 并发/升级、真实供应商或日志采集链，也未运行全量回归。本记录仅对 I8，不替代[全局异常验收](error-privacy-review.md)。

## 续修 `783e6a8`：独立复验

**三个前次阻断均闭合。** 从真实集成 `ca5211a` 分别构造对照 `ca5211a + d841927` 和返修 `ca5211a + d841927 + 783e6a8`，每笔补丁单独检查、按顺序叠加。上面的九文件定向 pytest 在对照上 **82 通过**、返修上 **89 通过**，各一条相同依赖弃用警告。实际 `main:app`（进程内 ASGI、正常登录）和真实 `run_import_worker()` 的独立探针两组执行完成；对照复现原有失败，返修通过验收断言。

| 前次阻断 | 续修证据 |
| --- | --- |
| worker 日志泄露 | 真实 worker 从队列选取 job 后，私有 SQLite 触发器在真实领取 `UPDATE` 上拒绝写入，产生含合成标记的 `IntegrityError`；另在队列查询边界注入合成 `RuntimeError`。对照两条日志含标记和 traceback。返修各只记一行：`stage=processing job_id=<该任务 ID> exception_type=IntegrityError` 或 `stage=polling job_id=None exception_type=RuntimeError`，无标记、原异常或 traceback。两组调用仍使用 2 秒退避参数，退避中取消均传播；领取中主动取消不记录故障也不退避。失败领取不改 job 或租约，移除故障后同一 job 正常完成，空队列休眠参数仍为 1 秒。见 [`jobs.py:73–93`](../../backend/app/services/knowledge/jobs.py#L73)。 |
| OCR 四种提示回归 | 启用 OCR，用扫描解析替身触发项目实际 OCR 分支：不存在的可执行文件、锁忙、私有子进程超时、退出非零。对照均为 `parse_failed`；返修分别返回 `ocr_unavailable`（检查配置或联系管理员）、`ocr_busy`（稍后重试）、`ocr_timeout`（拆分或重试）、`ocr_failed`（人工处理后重试）。batch/job/source-version 持久值与 API 一致，仍为失败且未带出替身 stderr 或异常原文。普通 `needs_ocr` 保留；未知解析异常仍只给 `parse_failed`，新任务 `AppError` 码即使带已知码和冒号后缀也走兜底。见 [`imports.py:61–89`](../../backend/app/services/knowledge/imports.py#L61)。 |
| 旧 job `stage` 透传 | 用同一旧批次混合成功、处理中和失败 job。详情及 recent（200）、同幂等键创建（202）保留 `drafts_created`、`saving`、`needs_ocr`、`empty_file`、`ocr_timeout`，两种未知值（任意旧码、已知码接冒号和原文）投影为 `failed`，整个响应无标记。逐次快照确认不改 job 的状态、stage、error 或租约。retry（202）只重新排队失败 job、清空其错误；已成功任务和进行中的有效租约不动，新排队任务完成。定向测试也验证旧 owner 不能覆盖已被接管或过期的租约。见 [`knowledge_imports.py:29–38,86–100`](../../backend/app/api/knowledge_imports.py#L29)。 |

正常路径复查：401、404、400、422 与上传校验码仍正常，真实 JSON 导入成功且只形成未发布草稿；理解 POST/GET 成功、拒绝无效证据、传输异常与旧错误脱敏均保持。未检查生产数据、真实供应商、PostgreSQL 锁竞态及部署日志链。环境隔离同初审；本轮新加的是 SQLite 真实写入故障和两处取消时序，不等同于目标部署验收。

**合入顺序：** 从已测集成 `ca5211a` 先应用 `d841927ba5ea77f5ebafdf2b36cc5896ae107849`，再应用 `783e6a8b6893476cb52462eb47b7765cfee7909c`，不能只应用一笔。复验时集成后来推进到 `d15a043`，相对 `ca5211a` 的 `backend/`、`data/` 未变。I6 截至 `c155425` 的序列 `b3dc57a → da708f6 → 493aaa0 → 3219bab → c155425` 只在 `jobs.py` 修改发布恢复/发布 worker，I8 则改导入 worker；临时归档上依次验证 I8→I6 与 I6→I8 各补丁均干净应用，最终 `backend/` 逐文件一致。这只是叠加检查，**不放行 I6**。

精简命令与对照输出见 [I8 续修证据](evidence/i8-783e6a8-retest.txt)。完整本机私有证据保留于系统临时根 `opencode/i8-783e-retest.GXJAPX/`，包括 `run-probe.sh`、`probe.py`、`run-regression.sh`、`{control,fixed}-verify-probe.txt` 和 `*-isolated-pytest.txt`。仅写验收文档和证据；未更改产品、提交或推送。
