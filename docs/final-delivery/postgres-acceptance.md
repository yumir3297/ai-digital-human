# 隔离 PostgreSQL 迁移与并发验收

在 macOS arm64、PostgreSQL 17.11、Python 3.13.16 和交付基线 `392c853` 上运行。复用已有 Python 虚拟环境作为只读解释器；没有用此结果证明干净环境完整依赖安装。每次用 `initdb` 创建私有集群，仅监听专用 Unix socket，不连接已有数据库，结束后已停止实例。

## 实测结果

| 起始状态 | 迁移与初始化结果 |
| --- | --- |
| 新建空数据库 | `migrate` 成功；`check-schema` 和数据库的 `alembic_version` 均为 `f8a1b2c3d4e5`；连续执行两次 `initialize` 均正常退出。 |
| 从空库通过迁移构造的 `c2a8e17f5b40` | 升级后同为 `f8a1b2c3d4e5`；连续初始化成功。 |
| 从空库通过迁移构造的 `f3e9a712bd40` | 升级后同为 `f8a1b2c3d4e5`；连续初始化成功。 |

独立新库 `guide_test_acceptance` 在迁移至同一 schema head 后，PostgreSQL 专项 **53 passed，1 warning，6.87 s**。覆盖正常授权的发布确认、行程、工具任务、知识理解、目录锁和分页恢复检查。

另用一个新库 `guide_test_chroma` 和 [Q3 准备的私有依赖环境](evidence/quality-q3-preparation.md)（`chromadb==1.5.9`）运行 PostgreSQL + 本地真实 Chroma 发布恢复、存储持久化和初始化竞争专项：**34 passed，1 warning，21.66 s**。向量是合成测试输入，进程异常和故障在测试条件下触发；这不验证真实嵌入效果、生产事故恢复或多机部署。

未覆盖含真实运营数据的旧库、生产账号权限、容器或线上回滚。W02 对照后来单独复跑如下。

### 集成快照 `e713283` 专项复跑

首次组合运行在第一组输出 28 个进度点后被调用方以 SIGTERM 结束（退出 143），没有完成第一组，也未开始 Chroma 组。日志未记录具体用例名称，数据库只显示客户端连接中断，不能确定卡在哪个用例或超时原因。已按数据目录和 PID 核实并停止遗留的本次私有集群。

在两个独立的私有新集群中，从同一个干净 `git archive e713283` 重新迁移至 `f8a1b2c3d4e5`，沿用下方测试文件清单和 Q3 依赖，增加 `-vv -o faulthandler_timeout=25`，对 IP 网络出站使用系统沙箱限制。PostgreSQL 专项 [53 passed，1 warning，8.36 s](evidence/quality-postgres-e713283-retry.txt)；Chroma/恢复专项 [34 passed，1 warning，17.50 s](evidence/quality-chroma-e713283-retry.txt)。两组均退出 0、实例均停止；重跑未复现超时。此结果仅覆盖 `e713283`。

### W02 历史对照复验

在 `80513cf` 上重建两个空数据库，scratch 通过测试读取原始固定 blob `9fa9e78f05c452c9a35238bec347017f3550d499`，reference 使用**集成代码**迁移至 `f1b4c9d76e20`。四项通过（0.58 s），覆盖合成业务记录保留、回滚重试和 schema 对照。临时 PostgreSQL 已关闭。

此前试用早期 `a8c86d5` 归档作为 reference：其迁移图先因缺少 `f324abc9d012` 无法解析；在隔离副本移开悬挂迁移后虽能到同名 `f1b4c9d76e20`，但作为参考时三项通过、结构对照失败，缺知识工作区、行程进度和语音元数据等结构。早期和集成迁移同名，内容不同。此次验证的是恢复实验，不代表这类历史库可直接迁移，也不覆盖 `505e15c` 的运营快照。

## 复跑

按 [PostgreSQL 17 pg_ctl 文档](https://www.postgresql.org/docs/17/app-pg-ctl.html) 用 `initdb` 和 `pg_ctl` 建立一次性本地集群，设 `listen_addresses=''`，Unix socket 目录仅当前用户可读写。现有专项要求数据库名以 `guide_test_` 开头，且在 macOS 下 socket 路径以 `/private/tmp/` 开头；临时连接不得指向现用库。为每种起始状态另建空库。在 `backend/` 执行（`$PY` 是已经安装项目与测试依赖的解释器）：

```sh
export DATABASE_URL="postgresql+asyncpg:///guide_test_acceptance?host=$SOCKET_DIR&port=$PORT"
# 旧阶段演练时，先执行其中一个：
# "$PY" -m alembic upgrade c2a8e17f5b40
# "$PY" -m alembic upgrade f3e9a712bd40
"$PY" -m app.cli.deployment migrate
"$PY" -m app.cli.deployment check-schema
"$PY" -m app.cli.deployment initialize
"$PY" -m app.cli.deployment initialize

# 专项只在新建并迁移的一次性测试库执行。
export GUIDE_TEST_POSTGRES_URL="$DATABASE_URL"
"$PY" -m pytest \
  app/tests/test_catalog_postgres_lock_experiment.py \
  app/tests/test_publication_api_postgres.py \
  app/tests/test_itinerary_cancel_postgres.py \
  app/tests/test_understanding_import_postgres.py \
  app/tests/test_publication_postgres_lock.py \
  app/tests/test_tool_execution_postgres.py \
  app/tests/test_recovery_pagination_postgres.py \
  app/tests/test_itinerary_catalog_postgres.py -q -rs -p no:cacheprovider

# Chroma 组合检查另建新库、迁移后执行，设置相同的两个数据库环境变量。
ANONYMIZED_TELEMETRY=False "$PY" -m pytest \
  app/tests/test_vector_recovery_postgres_chroma.py \
  app/tests/test_chroma_persistence_integration.py \
  app/tests/test_vector_store_p0_regressions.py -q -rs -p no:cacheprovider

# W02 单独使用两个空的一次性库；需要可只读访问固定历史 blob 的 Git 仓库。
export GUIDE_TEST_POSTGRES_URL="postgresql+asyncpg:///guide_test_w02_scratch?host=$SOCKET_DIR&port=$PORT"
export GUIDE_TEST_POSTGRES_FRESH_URL="postgresql+asyncpg:///guide_test_w02_reference?host=$SOCKET_DIR&port=$PORT"
export GUIDE_TEST_W02_REPO="$(git rev-parse --show-toplevel)"
DATABASE_URL="$GUIDE_TEST_POSTGRES_FRESH_URL" "$PY" -m alembic upgrade f1b4c9d76e20
DATABASE_URL="$GUIDE_TEST_POSTGRES_URL" "$PY" -m pytest \
  app/tests/test_w02_postgres_recovery_experiment.py -q -rs -p no:cacheprovider
```

本轮 Context7 因配额不可用，数据库进程命令按 PostgreSQL 官方文档核对。迁移演练未修改任何其他工作区或数据库。
