# 参赛候选实验复跑

历史检索与工作流实验使用 `db06e2b8978c73d990ed2dc1057e1b043cd4051e`，运行器和数据分别计算 SHA-256。实验设计、结果和适用边界见[历史报告](../../docs/acceptance-audit/final-experiment-report.md)与[主线复跑对照](../../docs/acceptance-audit/mainline.md)。

## 准备同源工作树

在交付仓库根目录执行。`RUN` 用于保存临时状态和原始结果；事先把 `PRIVATE_TEMP_ROOT` 设为权限受限的目录。`PY` 指向可运行候选后端及测试的解释器，`BGE_PY` 指向另有本地模型依赖的解释器。`PYDEPS` 可为附加依赖路径；模型目录需事先离线可用。命令示例用 macOS 沙箱禁止网络出站，Linux 复跑需提供等效离线隔离。

```sh
SOURCE=db06e2b8978c73d990ed2dc1057e1b043cd4051e
TOOLS="$PWD/eval/competition_rc"
RUN=$(mktemp -d "$PRIVATE_TEMP_ROOT/competition-rc.XXXXXX")
mkdir "$RUN/home" "$RUN/tmp" "$RUN/data"
git worktree add --detach "$RUN/src" "$SOURCE"
mkdir "$RUN/src/eval/competition_rc"
cp "$TOOLS"/*.py "$TOOLS/retrieval-fixture.json" "$TOOLS/replay-historical.sh" \
  "$RUN/src/eval/competition_rc/"
cd "$RUN/src"
git status --short --untracked-files=no
```

最后一条命令应无输出。`PYDEPS` 可以是以冒号分隔的 overlay 列表；工作流参数 `--python-overlay` 只接受一个目录。

## 情境、GuideMatch 与 DynEvo

```sh
BACKEND_DEPS="$PWD/backend${PYDEPS:+:$PYDEPS}"
for name in context guidematch_route evolution; do
  sandbox-exec -p '(version 1)(allow default)(deny network*)' \
    env -i HOME="$RUN/home" LC_ALL=C PATH=/usr/bin:/bin PYTHONPATH="$BACKEND_DEPS" \
    DATABASE_URL=sqlite+aiosqlite:///:memory: \
    "$PY" -B "eval/competition_rc/$name.py" > "$RUN/data/$name.json"
  printf '%s %s\n' "$name" "$?"
done
```

三个 runner 分别从请求路由函数、FAQ 快路解析器和演化服务读回结果。夹具内嵌于各自已哈希的脚本。

## 检索与运行策略对照

```sh
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env -i HOME="$RUN/home" TMPDIR="$RUN/tmp" LC_ALL=C PATH=/usr/bin:/bin \
  PYTHONPATH="$PWD/backend" OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  TOKENIZERS_PARALLELISM=false "$BGE_PY" -B eval/competition_rc/retrieval.py \
  --model-dir "$BGE_MODEL_DIRECTORY" > "$RUN/data/retrieval.json" 2> "$RUN/data/retrieval.stderr.txt"
```

实际加载本地 `BAAI/bge-small-zh-v1.5`；核对输出的权重 SHA-256 为 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`。机器、缓存及进程负载会影响时延。运行会创建隔离 SQLite 和 Chroma；资料发布、索引重建和四臂标签评估成功后生成 JSON。

## 知识发布、视觉确认和 GuideLoop

指定 `PG_BIN`（PostgreSQL 17 工具目录）和 `WORKFLOW_OVERLAY`（包含 Chroma 测试依赖的绝对路径）。工作流在 ASGI 进程内调用生产 API，PostgreSQL 只监听私有 Unix socket；macOS 的 socket 路径长度有限，使用短的独立临时目录。以下隔离禁止 IP 网络，允许本机 Unix socket。

```sh
WF_TMP=$(mktemp -d /private/tmp/rc-workflow.XXXXXX)
sandbox-exec -p '(version 1)(allow default)(deny network-inbound (local ip "*:*"))(deny network-outbound (remote ip "*:*"))(deny network-bind (local ip "*:*"))' \
  env -i HOME="$RUN/home" LC_ALL=C PATH=/opt/homebrew/bin:/usr/bin:/bin \
  "$PY" -B eval/competition_rc/workflow.py --pg-bin "$PG_BIN" --temp-root "$WF_TMP" \
  --python-overlay "$WORKFLOW_OVERLAY" --output "$RUN/data/workflow.json"
rmdir "$WF_TMP"
```

完成后核对 JSON 中 `head` 为生产源码 SHA、`status` 为 `passed`、`failures` 为空。本轮 137 项断言、51 次请求、14 条 SSE 流和 94 项附带回归通过；JSON 详细列出每个阶段。图片识别和人工审核使用固定合成输入。

## 历史机制回归

确保本地 Git 包含 `8cb9944e76a4145926e639a8beeb1c38c708640a`；工具只从该提交提取两个 runner，不读取历史生成数据。两个 runner 的单独退出码见 `historical/exit-status.txt`。原视觉预期与新候选“显式文字主体优先”冲突，因此整组已知返回 `2`，原始失败和两端输出仍保留。

```sh
sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  env -i HOME="$RUN/home" LC_ALL=C PATH=/usr/bin:/bin PYTHON="$PY" \
  PYTHONPATH="${PYDEPS:-}" DATABASE_URL=sqlite+aiosqlite:///:memory: \
  sh eval/competition_rc/replay-historical.sh "$RUN/data/historical"
```
