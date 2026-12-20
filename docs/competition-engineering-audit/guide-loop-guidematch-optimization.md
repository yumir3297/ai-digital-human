# GuideLoop / GuideMatch 对比测评与优化记录

## 结论

GuideLoop 和 GuideMatch 已重新接入当前 Knowledge Workspace + FAQ/RAG 主链路，但定位已经收敛：

- **GuideMatch** 是候选答案安全门，只输出 `reuse`、`distinct`、`clarify`，不生成事实、不发布知识。
- **GuideLoop** 是问答路径协调层，决定 FAQ 候选是否可以复用、是否需要按受众改写，或是否回到 RAG。
- 最终事实仍来自当前 FAQ、RAG 和已发布知识；没有恢复历史 GuideLoop 独立 revision 表，避免形成第二套知识版本体系。

## 现有组件对比

| 场景 | 原有主链路 | 优化后 | 处理结果 |
|---|---|---|---|
| 精确 FAQ | FAQ exact 直接回答 | GuideMatch 校验范围后进入统一输出 | 保留低延迟快路径 |
| FAQ fuzzy/semantic | FAQ gate 后直接复用 | GuideLoop -> GuideMatch -> FAQ/RAG | 跨范围、日期冲突和复杂问题不复用 |
| 多意图/路线 | FAQ gate 拒绝，进入完整链路 | GuideMatch 明确 `clarify`，Assist 模式回到 RAG | 不把单条 FAQ 当路线规划 |
| 缓存 | 统一 QACache | Assist 模式下被拒绝的 FAQ 候选不读取共享缓存 | 避免安全门被缓存绕过 |
| 知识发布 | Knowledge Workspace + epoch | 继续复用现有 epoch 检查 | 不新增第二套发布版本 |
| 观测 | blind spot / chat log | SSE `guide_loop` + `done.guide_runtime` 可观测 | 前置上下文不冒充最终路径 |

## 运行模式

`GUIDE_LOOP_MODE` 支持：

- `off`：关闭 GuideLoop，保留原 FAQ/RAG 主链路。
- `observe`：计算并输出决策，但不改变答案路径。
- `shadow`：计算决策并保留现有答案路径，用于对照观察。
- `assist`：GuideLoop/GuideMatch 对 FAQ 候选生效；拒绝候选时继续 RAG，不能命中该候选的共享缓存。

默认配置为 `assist`，可以通过环境变量快速回退到 `shadow`、`observe` 或 `off`。

## 固定样本对比

评测入口：

```bash
PYTHONPATH=backend backend/.venv/bin/python eval/scripts/guidematch_regression.py
```

样本：`eval/testset/guide_match_test.json`，覆盖同问法、跨景点、日期冲突、多意图和相似但不安全的问法。

当前离线结果：

- 基线：7 题，准确率 `57.14%`，错误复用 `1` 次；
- 优化版：7 题，准确率 `100%`，错误复用 `0` 次。

该结果只证明固定规则样本上的方向性收益，不代表真实 LLM、真实游客或真实景区环境表现。扩大放行前仍应增加人工标注的未见问法、真实 FAQ 命中日志和延迟/成本指标。

## 关键安全边界

1. GuideMatch 不能生成答案或覆盖实体、日期、知识版本硬冲突。
2. `distinct` 表示候选不能复用，不是拒绝游客；Assist 模式继续普通 RAG。
3. `clarify` 不直接编造澄清事实；Assist 模式不复用候选答案。
4. GuideLoop 失败不应阻断主问答；当前实现是纯内存决策，不写入独立数据库事务。
5. 所有最终输出仍经过现有 `_emit_final_answer()`、引用、TTS、数字人和 epoch 检查。
