# 情境主动讲解：控制信息与主讲任务隔离

日期：2026-12-13。范围：`frontend/src/guide/context.js`、`GuideContextStatus.vue`、`ChatView.vue`、`stores/chat.js`、`ChatRequest` 与问答生成链路的最小改动。未运行线上服务或付费模型。

## 已复现的问题

旧前端把剩余时间、天气适配和下一站标题拼进自然语言 `query`。使用真实 `IntentRouter` 回放旧请求时，天气描述中的“天气”命中 `static_route`；使用真实选择解析回放时，若下一站标题比当前景点更长，较长的下一站会覆盖主讲对象并产生 `query_entity_overrode_selection`。即系统控制状态确实能改变游客意图、检索目标和后续生成上下文。

## 边界与字段

`buildAdaptiveNarrationRequest` 现在只生成主讲任务：

```text
请依据已发布的景点资料介绍<当前景点>。
```

其余信息进入 `ChatRequest.guide_control`，字段为有界白名单：

- `schema_version="1"`、`style`：`short_narration | full_narration`；
- `interests`：最多 3 个已知兴趣键；
- `time_budget`：`short | standard | extended`，由剩余分钟数在客户端分桶；
- `weather_adaptation`：仅 `precipitation`，不携带天气实况、地点或安全结论；
- `simulated`：演示标记。

`GuideNarrationControl` 使用 `extra="ignore"`，未知字段（包括下一站、天气条件）不会进入服务端对象。下一站不再进入 `query` 或 `guide_control`，只留在页面行程状态中，不能成为检索或生成事实。讲解口径继续使用既有 `ChatRequest.audience`，不重复塞入控制字段；它仍参与生成与缓存键，和本任务的“情境控制”保持分层。

## 服务端处理

1. 意图、选择解析、查询改写和检索只读取 `query`；`guide_control` 不参与这些步骤，也不改变普通请求的会话 `context` 改写路径。
2. 所有请求使用同一套 FAQ、GuideLoop 和证据选择。控制请求不会再因控制字段跳过 FAQ 快路径、GuideLoop 发布答案或检索事实路径。
3. 直接 FAQ 回答（`adult`/未指定口径，无需模型）保持原快路径：不调用模型、不读写缓存。这是最安全的行为，但此场景下 `guide_control` 的篇幅、兴趣和节奏表达**不生效**；前端应把它视为可接受的降级，而不是事实或检索差异。
4. styled FAQ（`child`/`expert` 口径，FAQ 需要模型改写）保持既有逻辑：命中的 FAQ 作为同一份证据文档交给生成，证据编号与 `sources` 继续由现有对齐逻辑负责，控制字段不新增、不重排证据。
5. 白名单控制只生成表达要求（篇幅、兴趣侧重、节奏），追加到 LLM 提示；提示明确这些不是游客陈述或景点事实，禁止推断天气、室内外属性、开放/安全状态或声称到访。
6. 缓存策略：普通请求的缓存键完全不变，仍按原规则读写共享缓存。受控且需要生成的回合**不读取共享缓存，也不写回缓存**，避免把某一种表达复用于另一种控制或普通请求；直接 FAQ 与 GuideLoop 快路径本身不经过该共享缓存。删除原先给控制字段追加缓存键摘要的做法，避免制造无谓的缓存分叉。
7. GuideLoop 发布答案仍优先于生成；其正文由发布修订固定，不因 `guide_control` 重写表达。
8. 旧请求不带 `guide_control` 时保持原行为；新前端在新后端缺失该字段时仍只发主讲任务，降级为普通讲解，不冒用控制状态。

## 验证

- 后端 `backend/tests/test_guide_control_isolation.py`：字段边界、意图/检索路径不变、直接 FAQ 快路径、styled FAQ 证据传递、受控回合不缓存、生成提示、管道集成。
- 前端 `frontend/tests/guideControl.test.js`：query 不含天气/剩余时间/下一站、白名单过滤、旧参数兼容。

以上为代码级回归，不证明生成答案的事实质量、语音体验或线上配置；控制字段的“表达指令”效果仍需模型样本和人工盲评。
