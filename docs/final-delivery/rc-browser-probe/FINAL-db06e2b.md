# 独立验收：`db06e2b8978c73d990ed2dc1057e1b043cd4051e`

**本机 P4 私有双站打包及浏览器补验通过。** 从干净的 detached checkout 归档构建；NGINX 读取 `web/tourist/current` 与 `web/admin/current`。两站 `release.json` 的 `source_sha` 均为上述完整 SHA，`purpose` 均为 `private`。`7754195`、`1b76d75`、`c32b815` 的运行不计入本验收。

| 站点 | release ID | `release.json` SHA-256 |
|---|---|---|
| 游客 | `p4-tourist` | `12c1738670f6f9527fe7b0e10247480b9a00c2a3d50cc3cb4199a0022888fd0e` |
| 管理 | `p4-admin` | `1018ce0b351035674d6d921edefca370864714ca9ea0bc2066c678a249701933` |

## 原始证据摘录

```text
RC_PROBE_EXIT=0
GATEWAY WORKER PASS
DOCX PASS {"entry":1,"sourceVersion":"d7b35f59-259f-4783-8835-0d519969b402","revision":"388e7a63-406d-4b10-a7ab-d1f0eaa698b8","publication":"d6661da1-cb2a-414b-b8d5-83a32a9ff9d2"}
OCR PASS {"entry":2,"sourceVersion":"3127625e-75e9-468d-8438-cbb1ca8de7aa","draft":"813f0fa0-83e3-43d1-ae61-5a8da2de1531","published":null,"downloadedBytesMatch":true}
WORKER EXIT 0
ITINERARY PASS
NETWORK_BLOCKED_COUNT 0
100 passed, 1 warning in 0.66s
```

- 构建与发布：两站构建、私有打包、静态发布、NGINX 配置检查通过；构建提示部分分块超 500 kB。外层退出码为 `0`。API 就绪轮询的两次早期连接失败未持续；退出后确认五个 P4 端口均已释放。
- 自动化浏览器：合成 DOCX 经管理 UI 发布；游客用键盘实际提交问题，引用来源与发布 revision `388e7a63-406d-4b10-a7ab-d1f0eaa698b8` 一致。打开该回答的参考资料看到标题和 `synthetic.docx`，点击行内证据编号高亮对应条目。扫描 PDF 仅为草稿，原件下载字节一致。独立行程 worker 成功；游客确认后在页面内重新请求接口读回 `version=3`，数据库任务与尝试结果为 `succeeded`／`confirmed_success`。这轮没有在确认后刷新整个浏览器页面。
- 后端专项：在同 SHA 的独立归档中运行情境策略/API、讲解 API、百炼 TTS 和日志隐私测试，100 通过，1 条依赖弃用提示。使用合成响应覆盖单帧 MP3 与第二帧截断，不是外部百炼联调。
- 截图目检：参考资料标题、节选与文件名可见；390×844 浏览器视口中可见全屏示意地图、标记和主要控件。另有 2D 首页、问答、离线提示、管理只读页截图。未执行真人桌面交互、手机真机、GPS、外部瓦片、实时天气或音频设备测试；离线仅查看落地页提示（SW 禁用），未验证离线缓存接管。没有目标 Linux/HTTPS 部署或公开发布结论。

## 实测浏览器 SSE

以应用 `fetch` 为零点，单位毫秒。`@` 后表示浏览器 reader 的第几次非空读取。每轮新建浏览器上下文，同一服务不重启；未注入响应、未人为延迟。

| 轮次 | HTTP 响应头 | 首个业务帧 `status` | 首个非空 `text_chunk` | 唯一 `done` | 首个文本到 `done` | EOF |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 12.7 | 12.9 @1 | 14.8 @3 | 26.5 @13 | 11.7 | 31.3 |
| 2 | 13.2 | 13.5 @1 | 13.5 @1 | 18.4 @3 | 4.9 | 34.4 |
| 3 | 14.5 | 14.7 @1 | 14.7 @1 | 18.4 @3 | 3.7 | 33.5 |

三轮均为 HTTP `200`、`text/event-stream`、`done.completion=complete`，且 `done.degraded=true`。每轮首个非空文本与终态分属不同读，表明浏览器在终态前已读到文本。此路径是实际部署链路经本机资料库回退回答（不是实时模型）；这些是浏览器读取时间，不代表逐帧绘制、服务端 flush、生产网络性能或真实模型延迟。

## 复跑与产物

本机复跑使用 [README 的命令](README.md#调用)，并按下列值替换其 SHA、工作树、探针和 Python 参数；其他本机输入路径不变。启动前检查 `15464/18044/18765/15144/18144`，同机串行。若只想离线复核计时，直接读取 `rc-tourist-reference.json` 的顶层结果和 `repeatRuns`，不需要占用端口。

```bash
P=/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode
CLEAN_CANDIDATE_WORKTREE="$P/rc-browser-db06-source.uRb9ci9t"
FROZEN_FULL_SHA=db06e2b8978c73d990ed2dc1057e1b043cd4051e
PROBE="$P/rc-browser-final-harness.8HP9aLhN"
PY=/Users/yumir/RuanJianBei/backend/.venv/bin/python
PYDEPS="$P/q2-overlay-v2:$P/deploy-uv.3L107z/venv/lib/python3.13/site-packages"
(cd "$PROBE" && shasum -a 256 -c sha256.txt)
```

以同一 `$P` 为根的私有文件：

| 路径 | 用途 |
|---|---|
| `product-gateway-worker.DNk8K0nd/web/{tourist,admin}/current/release.json` | 实际服务的双站清单 |
| `product-gateway-worker.DNk8K0nd/logs/rc-tourist-reference.{json,log}` | 三轮逐帧、逐次读取、HTTP 状态与完成标记；JSON SHA-256 `16324f47affdb4ccbd78ed0493de726641ab629c73f5ff858d44dcb283bff42f` |
| `product-gateway-worker.DNk8K0nd/logs/{build,static-publish,nginx-test,import-browser,browser,db-proof}.log` | 构建、发布、导入和 worker 原始证据 |
| `product-gateway-worker.DNk8K0nd/logs/judge-*.png` | 私有截图 |
| `rc-browser-wrapper.vcHbKTrI/{run.log,exit-code.txt,input-sha256.txt,instrumented-sha256.txt}` | 执行记录与原 P4/插桩脚本指纹 |
| `rc-browser-final-harness.8HP9aLhN/sha256.txt` | 独立验收工具指纹，与产品 SHA 分开 |
| `rc-browser-db06-targeted.NwT6RpH2/{focused.log,exit-code.txt}` | 后端专项原始记录 |

评委演示顺序：管理端发布合成 DOCX → 游客「键盘输入」问“合成导入景点是什么？” →「文字记录」打开该回答的参考资料 → 景点探索与示意地图 → 游客确认模拟行程并刷新读回。离线落地页和后台只读说明可作补充；不把模拟预警、合成行程或示意地图当作实地服务。
