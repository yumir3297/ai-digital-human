# 系统审计：从游客任务而非组件出发

后端链接固定到线上最新后端内容对应的 `c9af839b46fe526a408b8fc6602cc7da6680213e`；前端若链接 `0135aef` 则是有说明的旧版本参考。阅读状态：关键路径静态抽查，并非所有模块逐行审计或线上观测。

## 1. 实际链路与目标

1. **提问**：游客文字、录音或浏览器识别输入，前端发送会话、景点选择、受众、视觉及情感上下文；服务端 `/chat/stream` 组织依赖、SSE 输出。[chat store](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/stores/chat.js#L132-L232) 提供请求取消、音频播放会话隔离；[最新页面](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/views/tourist/ChatView.vue#L1137-L1250) 高置信语音自动提交、其他情况要求确认或重试，并在安全中断时取消录音和识别；尚须运行验证 UI 与异步边界。
2. **决策**：[QAPipeline](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/qa/pipeline.py#L284-L519) 依序处理上下文、可选 GuideLoop、确定性答案、FAQ、缓存、检索、无证据兜底和 LLM；发出 context/emotion/intent/status/sources/text/audio 等事件。这些快路径本意是低延迟、控制内容与成本，但各路径可能带来不同口吻、引用和个性化效果，应以输出体验而非命中率衡量。
3. **知识**：[构造代码](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/api/chat.py#L180-L235) 使用 FAQ、向量检索、重排和数据库回退；[向量检索](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/rag/chroma_retriever.py#L53-L197) 检查内容版本与可见性，向量不可用或索引过期时回退数据库。证据包含 entry/revision/chunk 标识（[evidence_retrieval.py](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/qa/evidence_retrieval.py#L14-L39)）。无文档时记录盲点并兜底，而非默认编造（[实现](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/qa/no_evidence_answer_handler.py#L23-L58)）。**有文档不等于文档足以回答，更不等于引用逐条支持所有事实**；需要评测，不应仅以 sources 非空判定可信。
4. **游览**：[定位](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/composables/useGeolocation.js#L29-L120) 有坐标转换、精度检查和定位失败后模拟；[讲解触发](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/composables/useNarration.js#L20-L120) 有进入/退出滞回、冷却、忙时排队及过久中断策略。目的在于避免抖动重复讲解，但模拟位置、误定位、排队中断用户主动交互应在真实设备验收，不能把模拟当作真实到场。
5. **上下文和安全**：[规则](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/guide_context/policy.py#L21-L109) 根据剩余时间、播放状态和有效天气警报选择讲解/暂缓，严重天气优先；[前端状态机](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/guide/scheduler.js#L10-L53) 用 generation 丢弃过期决策并停止音频。规则是可解释策略，并非完整、经过现场验证的动态导游规划。
6. **视觉和形象**：视觉输入通过已确认景点范围和证据参与问答；VRM/Three.js 在前端呈现。后端注入的 `StubAvatarService` 不意味着前端数字人为 stub（[组装](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/api/chat.py#L253-L285)）。照片识别不应直接升级为可信地点或安全事实。最新前端引入庭院场景和 UI 变动，移动 GPU、音频及权限竞争尚未实测。

## 2. 组件定位与需要质疑的地方

| 机制 | 业务目的与事实 | 判断和风险 |
|---|---|---|
| FAQ、确定性结果、缓存 | 减少生成耗时与事实漂移；[FAQ 优先于缓存](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/qa/answer_knowledge_path_resolver.py#L41-L70)，版本 epoch 检查 | 保留，但快速命中若忽视上下文或直接输出生硬文案会伤害整体体验。对实体、时间、可访问性、版本设计负例；不要以更高命中率单独验收。 |
| 检索与重排 | 向量召回、当前发布版本检查、数据库补充和可选重排；异常可降级 | 当前实现不是标准的“两路独立 BM25+向量并行 RRF”：数据库补充发生在向量路径里，实际重排/跳过取决于 gate。向量与数据库分数、重复片段及过期索引的处理应单独测。 |
| GuideLoop / GuideMatch | 前者复用经发布问答，后者提供相似/不同/需澄清判断；[开关默认 false](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/core/config.py#L17-L40)；[仅 development/test 构建](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/api/chat.py#L248-L251) 且 GuideLoop 同样受环境限制 | 有真实实现但**不能宣称生产已启用**。Gate 存在时禁用共享缓存（上方 resolver），可能增加请求成本；阈值与现场收益未知。先与普通 FAQ 基线盲测，再决定是否上线，不建议为复用模型而改变生产安全边界。 |
| 情感与游客记忆 | 个性化策略、形象与记忆提示均有代码；问答流可输出情感事件 | 并不证明识别准确或游客偏好被正确推断。优先显式受众与用户选择；默认减少敏感推断，保留删除和隐私告知。 |
| 语音 | [录音](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/frontend/src/composables/useRecorder.js#L64-L80) 设计为按键期间不同时播放，主动关闭浏览器 AEC/降噪；旧版前端支持停止与取消 | 这是回合式链路，不等同自然全双工。嘈杂景区可能影响 ASR；若改自动打断，要重新设计回声、噪声和误触发，不可简单复用关闭处理的配置。最新页面语音控制需重验。 |
| 缓存与生成一致性 | 按知识 epoch 检查，快路径在 TTS 和落库前后再次检查（[实现](https://github.com/yumir3297/ai-digital-human/blob/c9af839b46fe526a408b8fc6602cc7da6680213e/backend/app/services/qa/fast_path_answer_coordinator.py#L30-L64)） | 正确地保护版本，但发布期间可能中断游客回答；应测发布、请求并发与重试，不要为减少延迟移除一致性保护。 |

## 3. 历史结果怎么使用

历史集成分支 [retrieval_v0](https://github.com/yumir3297/ai-digital-human/blob/7d25d0e960a4c526725c92c52bd0cd16883b3441/eval/reports/retrieval_v0.json#L2-L16) 报告 30 题、66 条索引、Recall@5=1.0，但只测向量召回，不测 FAQ、重排、生成或现场效果；不能外推泛化。[FAQ v2](https://github.com/yumir3297/ai-digital-human/blob/7d25d0e960a4c526725c92c52bd0cd16883b3441/eval/reports/faq_semantic_v2.json#L2-L27) 只有 21 正/13 负，阈值 0.6 的结果不足以证明可靠性。[sampled-real 报告](https://github.com/yumir3297/ai-digital-human/blob/7d25d0e960a4c526725c92c52bd0cd16883b3441/eval/reports/e2e_eval_b2_sampled_real.json#L45-L65) 首字样本计数为 0，不应把零准确率解释成系统真实表现，也不能当作有效基线。报告已不在 `c9af` 提交版；历史数据与线上数据、模型版本、环境是否一致均未知。

## 4. 审计优先缺口

**高置信事实**：生产开关和实际 provider 未知；存在多个快路径和发布/回退分支；没有本次线上运行证据。**高价值假设**：内容的可信度和口语叙事、提问到首句的等待、讲解时机比增加组件更可能决定比赛体验。**必须实测**：句级依据、跨景点指代、导览讲解被提问打断后是否重复、真假定位界面、语音噪声、低端设备帧率、网络断线以及真实发布中的旧缓存/索引行为。
