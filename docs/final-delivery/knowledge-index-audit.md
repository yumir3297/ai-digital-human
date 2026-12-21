# 知识索引代际审计（只读定位）

## 结论与证据边界

P2 的 `vector index generation is stale` 明确来自 `backend/app/api/chat.py:224-233` 中数据库 `generation != indexed_generation`，发生在构造向量检索器之前；现有 API 摘录没有记录两个数值、active 指针或 collection 内容，不能据此断言具体初始值或 Chroma 写入结果。P2 已证明发布成功且降级，不证明向量命中（见 `product-acceptance.md:44-60`）。本次为源码和现有证据审计，**未重新启动 PostgreSQL/Chroma，也未执行定向测试**。

新库迁移把两个数值初始化为 1/0（`backend/alembic/versions/ef215e4b1a10_add_knowledge_generation.py:20-33`）；首次增量发布只写向量、提交发布和增加可见性 epoch，不设置 indexed_generation（`backend/app/services/knowledge/publication.py:441-487,609-792`）。因此在没有其他索引构建动作的条件下首次发布仍会 stale；这是能解释 P2 的源码推论，而非已取得的 P2 数据库快照。即使简单地把 0 改为 1，无 active 指针时 legacy 基础 collection 的 pointer generation 是 None，后续带整数代际的读取仍会被拒绝（`vector_store.py:349-352,424-432`）。

这是**契约与可用性缺口**：代码实际要求先有一次成功的 managed rebuild 才能启用受管理向量路径；现有运维文档把重建描述为丢失索引等恢复操作，并未明确规定新库先重建（`docs/knowledge-workspace-operations.md:15-18,35-37`）。不能仅凭现有证据断言原作者本意。发布成功意味着权威知识提交，不意味着索引 current；建议近期明确展示索引状态和重建操作，不要把 fallback 来源显示成向量检索验收。

## 三套状态及场景

* `KnowledgeState.epoch` 是发布可见性变化栅栏；发布和撤回更新它，检索前后读取并重新按数据库核验发布 revision、chunk 和 scope（`publication.py:646-652,760-762`；`workspace.py:137-174`；`chroma_retriever.py:62-77,291-327,376-520`）。它不是 `KnowledgeGeneration`，也不是 `KnowledgeState.index_generation`（后者是演化 profile 使用的独立字段）。
* `KnowledgeGeneration.generation/indexed_generation` 是受管全量索引代际；bootstrap 等旧路径会 bump（`db/bootstrap.py:185-190`），managed rebuild 有条件标记相等并发布相同代际指针（`repositories/knowledge_generation.py:22-49`，`rag/index_publication.py:25-61`）。workspace 增量发布/撤回本身没有 bump 或 mark；这不自动构成错误：增量写入已有 active collection，旧 revision 和撤回记录由权威可见性过滤。撤回残留向量可能影响候选效率，不能泄露为已发布内容。
* Chroma 无 active 文件时落在不带代际的 legacy base；有 managed active 时指向带 generation 的 staging collection；pending 是跨数据库提交与指针切换的持久失败关闭屏障，不是可供检索的 collection（`vector_store.py:349-372,410-432,675-710`）。增量 upsert 选择当前 active；无 pointer 可以创建 base，有 pointer 但 collection 丢失则拒绝（`vector_store.py:712-753`）。
* 空库首次发布：可以创建 legacy base 并提交，但 1/0 保持 stale；已有 managed rebuild 后正常发布：在同一 writer guard 下增量 upsert 到 active，保持原代际，查询仍需通过 generation、pointer 和数据库可见性验证；此为代码路径分析，未实测。重建与发布共享锁，撤回不依赖该锁，因此必须保留 epoch 和最终权威校验。初始化 bootstrap 若增加 generation，也会要求重建。
* 模型配置必须一致：chat/worker 的 `get_cached_embedder` 对 simple-dev 使用 `SimpleEmbedder`，其他模型仅加载本地文件（`api/chat.py:85-95`）；managed rebuild 却直接构造 `SentenceTransformerEmbedder(settings.embedding_model_name, ...)`（`index_publication.py:15-24`），因此 P2 的 simple-dev 配置不能假设可直接通过管理重建，且该构造没有传 `local_files_only=True`。未经授权不得尝试下载。active manifest 仅记录 collection/generation，没有 embedding 身份；更换模型即使维数相同也不能证明语义空间兼容。必须在同一模型和配置下全量重建；不要依赖维数错误作为唯一防护。

## 建议方案与不可绕开约束

短期最低风险：把受管重建作为初始化/恢复的显式操作，修正重建复用同一 embedder 工厂及严格离线行为，并让管理界面区分发布成功和索引 current；在隔离环境先验证再部署。需在真实目标模型已就绪时重建，不凭空把数据库标记为 current。操作涉及重建服务、embedder 工厂、管理状态/文档及相关测试；不会直接要求数据库迁移，但重建有模型计算和暂存磁盘成本。

另一方案是自动初始化受管空索引或发布后自动全量重建，体验更顺，但需要明确后台任务、失败恢复、并发和资源策略；自动增量晋升 legacy 为 managed 需要证明全量覆盖和向量空间身份，复杂度及迁移风险更高，不建议仅为 P2 打补丁。更完整的模型身份持久化和切换拒绝策略可能需要 manifest 兼容/迁移设计，不能假装已有的 generation 能证明模型一致。

不可绕过：writer guard 与 pointer 读写锁、prepared 完整性及 baseline CAS、DB generation 条件更新、commit 前 pending fence、commit 后锁内重新校验再激活、失败保留 pending 的 fail-closed；增量 intent、租约 CAS、补偿及跨进程恢复；请求内 epoch 前后检查和权威 revision/chunk/scope 验证。不能手工改 generation、删除 pending 或把 legacy collection 简单贴上代际标签，也不能因为 DB 数字相等就跳过 active 检查。

## 定向验证建议

仅对新建隔离 UTF-8 PostgreSQL 和 pytest 私有 Chroma 目录运行，禁网络下载，使用合成数据和开发 embedder；不将连接串或 stderr 中账号写入证据。现有 `backend/app/tests/test_vector_recovery_postgres_chroma.py` 通过 `GUIDE_TEST_POSTGRES_URL` 显式启用一次性数据库测试，覆盖真实 Chroma 的崩溃、并发恢复和发布竞争；这些不是首次发布到 chat 向量命中的现成证明。另结合 `test_knowledge_index_admin.py`、`test_chroma_retriever_freshness.py`、`test_vector_store_generations.py`，但应明确各自 fake/真实依赖边界。

新增真实 PG+Chroma 定向场景：记录不含凭据的 epoch、generation/indexed、pointer 类型和 pending 状态；(1) 空库发布前后确认 stale 和 repository fallback；(2) 使用同一 simple-dev embedder 安全重建后断言 DB/active 代际一致、pending 不存在、collection 包含当前已发布 chunk，普通非受限查询实际走 `last_mode=vector` 并命中；(3) 重建后新增/替换发布并确认同一 active 可查新 revision、旧 revision 不返回；(4) 撤回后重查不返回；(5) 注入 rebuild 与发布/撤回竞争、commit 前后中断及恢复，确认不泄露且不错误 current；(6) 不同 embedding 及同维不同模型必须拒绝混用或在全量重建后验证。额外注意受 subject/multi-entry scope 等代码分支会有意走 fallback，测试查询须避开这些分支；`last_mode=vector` 仍可能混入 repository 补充结果，需同时观测 Chroma 查询及对应命中，不只看最终来源。
