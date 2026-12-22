# 候选架构、关键机制与分支取舍

产品定位：景区游客可查证的导览，以及管理员可审查、可发布、可撤回的知识工作台。评委应优先看到一次资料修改如何改变游客拿到的证据，再看数字人呈现和研究预览。

```mermaid
flowchart LR
    A[管理端] --> G[同一网关 / 独立站点与路由清单]
    U[游客端 / 原创导游] --> G
    G --> K[管理 API / 导入和发布]
    G --> Q[游客 API / 问答 SSE]
    G --> C[情境 API / 行程]
    K --> J[导入解析 / OCR / 草稿审查]
    J --> P[受控发布 / 撤回]
    P --> DB[(PostgreSQL 已发布版本 / epoch)]
    P --> I[代际索引任务]
    I --> V[(Chroma / BGE)]
    Q --> S[视觉确认 / 主体 / FAQ / 可见性]
    S --> V
    S --> DB
    S --> L[配置的生成与语音 / 无供应商时文本回退]
    C --> DB
    C --> W[独立行程 worker / 游客确认提交]
    Q --> E[DynEvo 信号与管理预览]
    E -. 新策略发布关闭 .-> S
```

| 机制 | 当前真实链路 | 参赛定位 |
| --- | --- | --- |
| 知识版本与检索 | `app/api/knowledge_imports.py`、`knowledge_publications.py` → `services/knowledge/publication.py` → `visibility.py` / `rag/chroma_retriever.py`；只有当前已发布版本可以作为可见证据。首次发布可先走数据库回退，向量索引必须完成重建。 | 必演。优先展示版本、来源、撤回与重新提问；区分实际向量与回退。 |
| 多模态证据 | `app/services/qa/vision_evidence.py` 将通过确认、景区和版本校验的识别候选绑定主体；未确认识别只作提示，最终检索还需证据可见性检查。 | 可讲解和展示有条件确认。没有识别准确率数据时不申报视觉模型收益。 |
| CASS 情境 | `app/api/guide_context.py` 核对发布目录摘要及版本、读取服务端天气；`app/services/guide_context/policy.py` 根据剩余时间、播放状态、主动开关及可信天气决定建议。游客位置是未验证提示，行程必须另行确认。 | 现场可展示时间和播放规则；天气模拟需标注，真实预警及真机定位是额外放行项。 |
| GuideMatch | `app/services/qa/faq_path_resolver.py` → 可选 `guidematch_gate.py`：非精确 FAQ 才触发，图像问答、已有主体范围和精确 FAQ 不走这一路。模型不可用时停用非精确 FAQ 快路。 | 默认关闭的研究项目；冻结不依赖 checkpoint。 |
| GuideLoop | `app/repositories/guide_loop.py` 记录、去重和隔离冲突范围；`app/services/guide_loop/publication.py` 走人工发布工作流。游客复用试点受环境和开关限制。 | 展示受控改进机制，避免把分簇守卫、管理工作流和访客试点混成已部署能力。 |
| DynEvo | `app/services/evolution/recorder.py` 收集限长信号；`service.py` 生成提案，`evaluator.py` 只统计旧样本。新候选的审批、发布及历史回滚入口关闭。实际接入改写、范围与检索预算；规则表的 `reranker_mode` 不能证明生产路径据此切换。 | 研究预览和放行保护；候选配置的离线检索比较不等于在线训练或发布。 |

表中 `app/` 路径位于 `backend/`。部署单元、显式迁移、数据卷、静态发布和回滚见 [Linux 运行手册](../deployment/RUNTIME.md)。每个景区部署单独实例、数据库、索引、上传及备份；共享多租户不在当前放行范围。

## 远端血缘

以本轮 `git fetch origin` 后的引用为准：主分支 `c9af839` 是交付分支 `7754195` 的祖先，后者领先 55 提交；`7754195` 相对历史实测 `b6f6f87` 是文档变化。本轮的改动以新运行源码重新验收。`8cb9944` 的实验分支从 `c9af839` 分叉，仅新增评测目录和旧结果；从该提交直接取 runner、对候选复跑，原结果留在原分支。

`392c853`、`3126cfc`、`7d25d0e` 和 `7f9f443` 已在集成交付历史中。`505e15c` 与当前交付存在 5/588 笔分叉，具有不同的数据库迁移血缘；共享迁移 head 不足以证明快照可直接升级。候选采用空库验收，旧运营库须单独核验。Phase 3、情感融合、VRMA 和对话 pilot 继续留在原分支；现场主线不依赖这些模块。
