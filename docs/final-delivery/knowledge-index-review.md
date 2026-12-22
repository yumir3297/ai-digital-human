# V9 受管索引独立复验

**通过本机索引生命周期验收。** 工厂统一由独立代码审查确认，`94fddd3` 在全新 PostgreSQL 跨越草稿、发布、重建、增量更新、撤回和空索引重建，使用真实 BGE 与本地 Chroma；已合入 `4774cb6`、`e713283`。最终集成提交仍须复验。

## 代码与运维边界

- chat、发布 worker 和 managed rebuild 使用相同的模型名、缓存路径和工厂。只有显式 `simple-dev-embedder` 走合成模型。缺少真实本地模型时，重建在动数据库、取写锁或切换 active/pending 前失败；构造 Chroma 对象可能已有磁盘操作。聊天仍有仓库回退，worker 保留重试。
- writer guard、代际 CAS、待发布标记、提交后检查、租约接管、可见性及缓存未改变。V9 源码与合成桩审查通过这一结构；它没有重新遍历真实并发、故障及多进程场景。
- V9 复现了 `last_mode=vector` 在仓库补充时也可能出现，且同键模型工厂会保留已有实例。`94fddd3` 将本地类型改为 `BaseEmbedder`，并补充维护窗口、全新进程重建和比对真实 Chroma 候选的[操作说明](../knowledge-workspace-operations.md#index-rebuild-behavior)。

## 独立实测

macOS arm64 / PostgreSQL 17.11 / Chroma 1.5.9 / Python 3.13.16；独立 UTF-8 数据库，从干净归档迁移至 `f8a1b2c3d4e5`，初始无知识和索引。固定 `BAAI/bge-small-zh-v1.5@7999e1d3359715c523056ef9478215996d62a620`（safetensors SHA-256 `354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`），在独立环境加载；测试进程屏蔽 IP 网络出站，允许私有 PostgreSQL Unix socket。用真实 `main:app` 路由、认证、知识发布 worker 和聊天工厂，无浏览器，未使用真实外部供应商。查询直接进入生产检索组件，绕过 FAQ 和答案缓存；真实 Chroma `chunk_id`、`revision_id` 同终态证据单独比较。

| 阶段 | 代际 / epoch | 观察 |
| --- | --- | --- |
| 未发布草稿 | `1/0`，epoch 1 | 仓库检索为空。 |
| 首次发布 | `1/0`，epoch 2 | 发布成功；仓库检索返回发布版本，索引仍未就绪。 |
| 显式 managed rebuild | `1/1`，epoch 2 | 原始 Chroma 候选和最终证据的 chunk、revision 相同。 |
| 新草稿保存 | `1/1`，epoch 2 | 仍返回已发布版本。 |
| 增量发布 | `1/1`，epoch 3 | 新旧向量均可能在 Chroma 候选中，最终只返回新版本。 |
| 撤回 | `1/1`，epoch 4 | Chroma 仍保留两条原始候选，权威可见性过滤后为空。 |
| 撤回后重建 | `1/1`，epoch 4 | 索引为已就绪的空集合，产品检索为空。 |

过程中的预检分别纠正了脚本导入路径、显式 stub 配置和关键词预期；早期断言误要求增量删除旧物理向量并推进全量代际，后按现有契约分别核对 Chroma 原始候选、可见性和 epoch 后全程通过。此场景的一条合成记录和精确标题只能验证机制，不能作为语义检索质量、并发或用户收益证据。

[逐阶段记录](evidence/managed-index-bge-smoke.log) · [测试逻辑](evidence/managed-index-bge-smoke.py)。从仓库根复跑（四个路径均为绝对路径）：

```sh
sh docs/final-delivery/evidence/run-managed-index-bge-smoke.sh \
  94fddd3 "$RUNTIME_PYTHON" "$BGE_MODEL_DIR" "$POSTGRES_BIN_DIR" "$PRIVATE_TEMP_ROOT"
```

### 集成快照 `0006b87` 复跑

[运行记录](evidence/managed-index-bge-0006b87.txt)通过全部七个阶段；入口先核对权重 SHA-256，向量阶段记录实际 active collection 并断言与受管代际一致、没有 pending。还在实际聊天 pipeline 上核对干净库的运行规则：历史迁移 `e7d4a8b1c2f3` 会写入默认 v1、`rules_json={}`、无候选关联的种子；运行时规范化后为 `top_k=5`、`candidate_k=20`、`chunk_profile=current`，没有候选改写。最初误判新库应无行，已按真实迁移契约修正断言。另一轮遇主机在运行期间休眠、被执行器超时结束；使用 `caffeinate` 延长唤醒后重跑通过。当前阶段本次验证及先前两次遗留的私有 PostgreSQL 集群均已确认停止。

### `6f62409` 迁移与索引同 SHA 复跑

[运行摘要](evidence/managed-index-bge-6f62409.txt)，退出 0。迁移后以只读 SQL 核对唯一中性策略种子、样本/候选/评测/release 均为零、知识条目及修订均为空；`KnowledgeState` 为 `epoch=1`、演化代际 `1`、`current` profile，受管索引为 `1/0`。实际聊天工厂确认默认规则及 `1/1` 知识快照，然后以实际 BGE/Chroma 重跑全部七阶段，核对命中的 `chunk_id` 和 `revision_id`、active collection、撤回与空索引状态。使用新库和新索引目录，数据库已停止。复跑命令同上，替换第一个参数；这是冻结前的合成数据验收。

### `f30bb66` 迁移与索引同 SHA 复跑

[运行摘要](evidence/managed-index-bge-f30bb66.txt)，退出 0。发布和流式错误修复合入后，在新 PostgreSQL 和 Chroma 目录复跑，仍得到默认中性规则、首次发布 `1/0` 回退、重建 `1/1` 向量命中；增量发布只返回新 revision，撤回后旧 Chroma 记录虽仍物理存在，实际召回不返回。空库重建换了 active collection 且无原始记录。数据库已停止；CrossEncoder 未启用，本轮不验证重排质量。

### `4a12b83` 迁移与索引同 SHA 复跑

[运行摘要](evidence/managed-index-bge-4a12b83.txt)，退出 0。使用同一固定模型、新库和新索引目录，默认规则、七阶段检索状态及实际 Chroma 命中记录通过；数据库已停止。

### `b6f6f87` 迁移与索引同 SHA 复跑

[运行摘要](evidence/managed-index-bge-b6f6f87.txt)，退出 0。双站通知合入后，用同一固定模型、新 PostgreSQL 和 Chroma 全量复跑。确认新库默认规则、发布前和首次发布回退、重建后应用检索和直接 Chroma 命中相同 chunk、增量只引用新版本、撤回隐藏和空索引回退。数据库已停止。
