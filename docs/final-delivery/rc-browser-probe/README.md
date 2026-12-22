# RC 双站浏览器补验（仅本机合成数据）

现场交互使用 [`serve-demo.sh`](serve-demo.sh)，地址和启动参数见[现场操作卡](../rc-local-verification.md#现场操作卡)。本页的 `run.sh` 用于独立 P4 自动彩排，跑完即关停。

从候选提交的**独立、干净工作树**运行。不使用当前运营库、账号、上传目录、索引或浏览器资料。沿用 P4 对真实 PostgreSQL、API、NGINX、私有静态 `current`、合成文档、本机 OCR 及独立行程 worker 的隔离方式。试跑脚本只在临时目录复制候选 SHA 上的 P4 文件；在 DOCX/OCR 完成与行程浏览器启动之间插入此探针。候选源码、原 P4 脚本和依赖缓存均不修改。

## 调用

先确认没有其他 P4 任务占用 `15464/18044/18765/15144/18144`（入口本身也会拒绝占用）。需要本地 Chrome、PostgreSQL 17 工具、NGINX 和 `mime.types`、带项目依赖的 Python 3.13、离线 npm 缓存，以及 `ocrmypdf` 和 `chi_sim`。脚本只接受既有 P4 记录中的合成 DOCX/PDF 字节。以下是验收机的具体路径；不传真实配置、密钥或录音。

```bash
cd "$CLEAN_CANDIDATE_WORKTREE"
P=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode
PROBE=/Users/yumir/RuanJianBei-rc-workflow/docs/final-delivery/rc-browser-probe
NGINX_HOME="$P/nginx-candidate.sBqo0F/nginx-1.28.3"

SHA="$FROZEN_FULL_SHA" TMPDIR="$P" \
PY=/Users/yumir/.codex/worktrees/competition-final-integration/RuanJianBei/backend/.venv/bin/python \
PYDEPS="$P/q2-overlay-v2" \
NGINX="$NGINX_HOME/objs/nginx" MIME_TYPES="$NGINX_HOME/conf/mime.types" \
CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' \
NPM_CACHE="$P/v5-frontend.4o5wxQB5/cache" \
DEMO_DOCX_PATH="$P/import-fixture.lJhRmy/synthetic.docx" \
DEMO_SCAN_PATH="$P/import-fixture.lJhRmy/synthetic-scan.pdf" \
KNOWLEDGE_OCR_EXECUTABLE=/opt/homebrew/bin/ocrmypdf \
/usr/bin/caffeinate -di /bin/bash "$PROBE/run.sh"
```

若验收工具与候选在同一提交，且候选工作树干净，可将 `PROBE` 改为当前工作树的 `docs/final-delivery/rc-browser-probe`。同组复跑请串行。P4 在私有临时目录写入制品、数据库、上传、索引、日志和截图，退出时停止自己的进程。P4 固定安装目录与本机 loopback 测试配置不等于目标部署、生产 TLS 或对外分发授权。

## 断言和证据

- **P4**：真实管理 UI 上传、编辑、发布；本地 OCR、草稿隔离和原件读回；独立 worker 处理合成行程，游客确认并读回 version 3。独立浏览器上下文之间不复用访客身份。探针失败时仍执行原行程用例，以保留独立结果；整组通过要求退出 `0`、`RC_PROBE_EXIT=0` 和 `GATEWAY WORKER PASS`。
- **游客问答**：从 `/` 实际点击「键盘输入」，填写已发布合成景点问题并点击「发送问题」。实际应用发出的同一请求必须有首个 `status`、非空 `text`、与发布目录相同的来源 revision、无错误及唯一完整终态。打开文字记录，点击该回答的「查看本条参考资料」，验证可见的来源标题及 `synthetic.docx`。若该回答生成行内编号，则实际点击并核对对应条目高亮；若没生成，结果独立记为 `not-rendered-for-this-answer`，不计行内编号通过。
- **SSE 时间**：主流程和两次复测各从新浏览器上下文实际发问，共三轮；服务、数据库与进程缓存没有逐轮重启。探针只观察应用自身对每次真实响应的浏览器 reader，原结果照常交给应用。不为取证重复请求，不替换或人为延迟响应，不记录响应原文、音频或请求头。以应用发起 fetch 为零点，在页面单调时钟上记录首个业务帧、首个非空 `text_chunk`/`text`、终态、EOF 和每次读的字节数。不同读说明浏览器分次获得数据；同一次读记为合并观察，不等于服务不流式，也不会判核心问答失败。三轮只是本机实测样本，不测服务端 flush、TCP 分包、逐帧屏幕绘制、SLA 或真实生成延迟。
- **短版评委演示**：原创 2D 导游、真实界面问答与参考资料、景点探索、示意地图及 390×844 全屏布局、离线落地页风险提示、管理侧只读配置。管理发布和行程确认直接复用 P4，不再重复写入。默认验证 CASS 模拟预警入口未开放；不执行真实应急、GPS、瓦片、麦克风或 TTS。`GuideLoop 试验` 是开发入口，不列为发布包的通过项。离线落地页只验显示提示，禁用 SW；真正离线缓存/接管用现有静态验收。

输出中的 `RC_WRAPPER` 指向输入 SHA-256、临时补丁脚本 SHA-256、`run.log`、`exit-code.txt`。`PRIVATE_EVIDENCE` 指向同次真实服务的 `static-publish.log`、`nginx-test.log`、`import-browser.log`、`browser.log`、`db-proof.log`，以及本探针的 `rc-tourist-reference.{json,log}` 和 `judge-*.png`。JSON 记录进行到哪一步、帧/读时间、合成发布与引用版本对应、阻断外域请求计数。截图仅为私有目检证据；不导出浏览器 trace、令牌、Cookie、完整业务日志、联系电话截图或个人目录。评审报告只摘录合成用例的阶段、退出码及必要 ID。构建、自动化浏览器、截图目检、真人桌面操作和真机各自单列。
