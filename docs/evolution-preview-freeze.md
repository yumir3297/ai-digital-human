# 检索演化预览与冻结核验

## 边界

管理页的样本区是**已有观测汇总**，不是候选策略执行或新对照。评测记录即使显示旧状态/分数，也不代表候选效果。候选 `base_*`、版本及 proposal 是候选记录元数据；不能代替当前实际运行规则或索引状态。实际策略读取仍兼容存量部署已有的 `default` 规则。

空样本调用候选生成不会创建或提交默认策略；有样本时仅写新候选，不写策略或知识状态。查看 overview 只返回已有策略行；无策略行时返回默认策略形状供展示，但不写数据库。正常干净迁移会由 `e7d4a8b1c2f3_add_dynamic_evolution_rag.py` 种入 `default` v1、`rules_json='{}'`、`candidate_id=NULL`；无策略行属于兼容极端情形（例如显式删种子后的测试），不是普通干净库预期。

Overview 分开返回 `policy`（存储行/展示快照）和 `runtime_policy`（`EvolutionPolicyService.get_runtime_policy('default')` 的规范化实际规则与知识 epoch/generation）。策略行 snapshot epoch/generation 不能代表当前值；候选 `base_*` 是候选创建元数据，知识 generation 也不是受管索引代际。不要将这些值混作冻结基线。

## 冻结交付核验

优先用目标版本迁移创建的**干净隔离库**核验，不复用旧 dump、数据库卷或历史业务库。预期存在可信迁移种子的 `policy_key='default'`：确认版本为 v1、`rules_json='{}'`、`candidate_id=NULL`，并记录实际 runtime normalize 后规则（包括 `top_k`、`candidate_k` 和 `chunk_profile`）。空规则 JSON 不等同于空策略表，也不能仅凭 release 表为空判定实际策略；若版本、内容或关联不符合可信迁移种子，按存量/异常策略处理并调查，不要删除行或改迁移来迎合检查。

候选的 `published`/`withdrawn` 状态、`published_at`、`published_epoch`、`withdrawn_at`、任一 release 关联，或被实际 `default` 策略的 `candidate_id` 引用，都视为历史终态，即使状态字段与关联记录不一致，也不能再评测或审核修改。保留它们仅作历史报表。

在私有 DB 上记录核验 SQL 结果、目标代码 SHA、迁移版本、策略行数及实际 runtime 规则；另核实 `KnowledgeState`、独立受管索引 generation/active collection 和知识快照。正常迁移的可信种子可存在；还须确认无非默认策略、无意外 candidate 关联及无旧候选/评测/release。不能用候选快照字段或历史观测替代这些事实。冻结后再执行合成聊天探针；不修改 epoch、generation 或历史记录来制造干净状态。

## 本地定向测试

在本机已有 backend venv 中执行，使用私有 SQLite，不访问外网：

```sh
cd backend
DATABASE_URL=sqlite+aiosqlite:////private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/evolution-preview-test.sqlite \
  PYTHONPATH="$PWD" /path/to/existing/backend-venv/bin/pytest -q -p no:cacheprovider app/tests/test_dynamic_evolution.py
```

不要将本地测试数据库或旧 dump 纳入冻结交付。
