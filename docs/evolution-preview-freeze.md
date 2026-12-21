# 检索演化预览与冻结核验

## 边界

管理页的样本区是**已有观测汇总**，不是候选策略执行或新对照。评测记录即使显示旧状态/分数，也不代表候选效果。候选 `base_*`、版本及 proposal 是候选记录元数据；不能代替当前实际运行规则或索引状态。实际策略读取仍兼容存量部署已有的 `default` 规则。

空样本调用候选生成不会创建或提交默认策略。查看 overview 只返回已有策略行；无策略行时返回默认策略形状供展示，但不写数据库。不要把首次查看产生的数据当冻结基线。

## 冻结交付核验

优先用目标版本迁移创建的**干净隔离库**核验，不复用旧 dump、数据库卷或历史业务库。检查策略表中没有 `policy_key='default'`，并确认无实际生效演化规则；只检查 release 表为空不够。若交付明确批准带默认策略，则须逐项核对 `rules_json`、candidate 关联以及运行时规范化结果，并单独记录例外。

候选的 `published`/`withdrawn` 状态、`published_at`、`published_epoch`、`withdrawn_at` 或任一 release 关联都视为历史终态，即使状态字段与时间戳不一致，也不能再评测或审核修改。保留它们仅作历史报表。

在私有 DB 上记录核验 SQL 结果、目标代码 SHA、迁移版本、策略行数及实际 runtime 规则；另核实 `KnowledgeState`、独立受管索引 generation/active collection 和知识快照。不能用候选快照字段或历史观测替代这些事实。冻结后再执行合成聊天探针；不修改 epoch、generation 或历史记录来制造干净状态。

## 本地定向测试

在本机已有 backend venv 中执行，使用私有 SQLite，不访问外网：

```sh
cd backend
DATABASE_URL=sqlite+aiosqlite:////private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/evolution-preview-test.sqlite \
  PYTHONPATH="$PWD" /path/to/existing/backend-venv/bin/pytest -q -p no:cacheprovider app/tests/test_dynamic_evolution.py
```

不要将本地测试数据库或旧 dump 纳入冻结交付。
