# P3 自然对话与表达：文献调研与候选实现

日期：2026-12-08；候选设计，未实现、未测试。独立于知识组织层，但共享任务状态与证据。不是对 ChatGPT 内部实现的推断。

## 依据
- CHI 2026, From Human Pragmatic Language Skills to Conversational Agent Design: A Systematic Review of Transfer Strategies, https://doi.org/10.1145/3772318.3792787 ：语用能力迁移，包括主动倾听、风格、提问、情绪回应和历史引用；本次仅核对检索摘要/片段，全文链接未成功打开。
- ISO 24617-2:2020 https://www.iso.org/standard/76443.html ；DialogBank https://doi.org/10.1007/s10579-018-9436-9 ：多维对话行为（任务、反馈、轮次、时间、话语组织、沟通修复、社交礼节）。参考而非声称符合全部标准。
- Sun et al., NAACL 2021 ACCENTOR https://aclanthology.org/2021.naacl-main.124/ 及 https://github.com/facebookresearch/accentor ：23.8k 任务对话的闲聊增强；研究报告人评交互表现改善并维持有竞争力的任务表现，不能直接外推中文导游。复用前查许可、数据适配。
- Bickmore & Cassell, CHI 2001 https://www.justinecassell.com/publications/absRelational.htm ：社交闲聊对外向倾向参与者的信任有影响，非普遍提升；不以最大化信任为目标。
- Google Conversation Design: https://developers.google.com/assistant/conversation-design/acknowledgements ; https://developers.google.com/assistant/conversation-design/discourse-markers ; https://developers.google.com/assistant/conversation-design/write-sample-dialogs ：回应、衔接、样例对话和TTS试听。
- Skantze 2021 https://doi.org/10.1016/j.csl.2020.101178 ：语音轮次、增量处理与双工。
- Microsoft Research RESPOND (2026-03) https://www.microsoft.com/en-us/research/publication/respond-responsive-engagement-strategy-for-predictive-orchestration-and-dialogue/ ：流式ASR、增量语义、反馈频率和抢话程度可分别控制；预印本方向，未验证可直接复用。

## 设计
状态快照 + 用户话语 + 讲解目标/证据 -> 选择对话行为 (可多标签) -> 简短表达计划 -> LLM生成 -> TTS/动作 -> 用户反馈与状态更新。
候选行为：acknowledge、answer、explain、bridge、small_talk、ask、clarify、repair、yield、wait、resume、close。行为不是固定句库，不要求每轮开头认同或结尾反问。
会话字段：当前主题、任务及恢复点、上轮对话行为、用户明确的交流偏好、近期主动提问/闲聊记录、待回答事项、证据与置信度、语音轮次状态。短期状态默认会话级；不强推情绪、人格或敏感信息。
优先级：安全/明确停止 > 用户明确问题与纠错 > 澄清必要信息 > 讲解任务 > 可选社交互动。社交不是每次必选；可与任务行为同轮结合。用户拒绝、赶时间、正在讲话或已连续被提问时减少主动内容。没有真实观察不得说看到用户表情、现场天气等，不虚构亲历；幽默不改写事实。
风格：自然口语、长短交替、具体回应、适量语气词、中文语用样例；避免空洞赞美、复述、固定模板。TTS 按意群切分，支持停顿/重音（依供应商能力），实际播放进度用于恢复；用户明确打断优先取消播放。后续评估流式ASR、VAD+语义端点、回声消除、点头等非语言反馈，避免把短反馈当抢话。
示例（原创测试材料）：用户“我快累死了” -> “那我们先歇会儿吧。要不要我帮你找个休息的地方？”；不自动声称已找到。用户“别讲了，我想拍照” -> “好，你先拍。” -> 等待，不自动恢复。用户“这个屋顶像帽子” -> 接住具体比喻并根据证据讲解；无证据先确认对象。

## 实施与测试
V0 在当前一次 LLM 调用中加入精简语用策略和少量对比示例，先测基线；V1 加应用层确定性限制和会话状态、可选结构化表达计划（不强制第二次模型调用），验证是否比同预算 prompt 更好；V2 语音轮次控制、取消与恢复、实际音频盲评；按需评估专门行为选择模型或数据微调，先不训练。
同一事实、模型、任务和尽可能匹配的输出长度；对比原系统、仅风格 prompt、行为策略+状态；独立测试语音时序。用中文场景（疲劳、赞叹、冷场、追问、赶时间、纠错、拒绝、危险）回放与多轮真人盲评，指标：自然度、具体接话、相关性、事实准确、任务完成、重复/强行提问、打扰程度、用户控制、token/延迟、打断停止时间和恢复准确。提前定义阈值，真实参与者知情同意，不以互动时长/拟人度单独优化。
