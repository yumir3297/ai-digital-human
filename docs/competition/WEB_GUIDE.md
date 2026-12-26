# 从游客操作看 AI 如何参与导览

先按[评审运行指南](../REVIEWER.md)启动双站。游客站 `5173` 提供三维门户和对话页，管理站 `5174` 负责资料发布与运营。下列路径均相对于各自站点根目录。

## 1. 一条回答的出处什么时候可信？

在管理端 `/admin/knowledge` 发布[合成资料](../review/synthetic-guide.json)，到游客端 `/tourist` 问「合成导入景点是什么？」。回答结束后展开出处。再把正文改成容易辨认的新描述，先仅保存草稿，再发布，每一步都用新会话提问，比较引用内容。

1. [问答入口](../../backend/app/api/chat.py)组装检索和回答服务。[问答管道](../../backend/app/services/qa/pipeline.py)处理主体、复用和证据范围，[提示词构造器](../../backend/app/services/llm/prompt_builder.py)组织用于生成的上下文。把景区事实放在可更新的资料库里，运营人员就能独立更新内容。
2. [流式消息处理](../../frontend/src/composables/useSSEStream.js)和[对话状态](../../frontend/src/stores/chat.js)分别处理事件和页面状态。文字可以边生成边显示，提前到达的候选来源要等回答成功结束才展示。若中途停止或资料过期，页面清除临时来源，避免把半条回答标成已核验的结论。
3. [流式回归测试](../../frontend/tests/chat-stream.test.mjs)覆盖中断、旧请求迟到、来源隔离与成功完成。这里验证的是来源展示时机；资料能否支持答案，还要看[冻结问答与审核实验](../acceptance-audit/mainline.md)。

## 2. 照片和文字指向不同景点时怎么办？

图片识别结果先作为候选。前端通过[主体确认逻辑](../../frontend/src/utils/visionConfirmation.js)处理用户选择，后端通过[视觉证据约束](../../backend/app/services/qa/vision_evidence.py)决定候选能否参与检索。对照[确认逻辑测试](../../frontend/tests/vision-confirmation.test.mjs)和[视觉接口](../../frontend/src/api/vision.js)，可以区分识别结果、游客确认和最终检索范围。评审模板使用视觉替身，不能由此估计实景识别率。

## 3. 要求多休息十分钟，谁来修改行程？

按[行程演示步骤](../REVIEWER.md#4-体验显式确认的行程变更)启动本机提供方与独立 worker。进入 `/tourist/routes`，创建并升级行程后发送「演示：行程增加十分钟休息」。先看提案与当前行程的差异，再确认保存，刷新后核对版本和休息时长。

[工具任务](../../backend/app/services/tool_execution/)在独立进程中执行，游客端用[提案差异](../../frontend/src/utils/itineraryProposalDiff.js)展示变化，[行程接口](../../frontend/src/api/itinerary.js)负责提交确认。分开生成和保存，让游客能在路线真正改变前作决定。可核对[差异测试](../../frontend/tests/itinerary-proposal-diff.test.mjs)和[行程变更逻辑](../../backend/app/services/itinerary/mutations.py)。

## 4. 如何复查交互和构建？

在 `frontend/` 完成 `npm ci` 后，执行 `npm test` 检查前端自动化用例，执行 `npm run build` 构建双站。检查构建产物 `dist/tourist/` 和 `dist/admin/`。浏览器交互可按上面三个流程核对；离线体验需先加载生产构建并等待缓存就绪。

真实模型接入见[开发配置](../DEVELOPMENT.md)，实验输入、开关和适用范围见[主线复跑记录](../acceptance-audit/mainline.md)。本地演示与历史实验使用的提供方、数据集各有不同。
