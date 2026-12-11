# 晨雾庭院验收

## 实拍庭院版

Chrome headless / Apple M5 / ANGLE Metal；前台可见画布，VRM ready 后预热 1.7 秒。Playwright 以实际连续渲染时间结束采样，游客 API 用固定响应，关闭开发热更新连接。移动仅是同一台 Mac 的 390×844 触控模拟（设备 DPR 3、渲染 DPR 1.25 上限）。

| 视口 | 连续采样 | FPS | 帧间隔 P50 / P95 | CPU 提交 P50 / P95 | 画布缓冲 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1440×900 桌面 | 60.57 s | 60.00 | 16.7 / 17.6 ms | 1.9 / 2.6 ms | 876×804 |
| 390×844 移动模拟 | 60.60 s | 60.00 | 16.7 / 17.5 ms | 2.4 / 3.5 ms | 457×671 |

[原始逐帧 CSV 和 JSON](measurements/)：`garden-v2-*`。CPU 提交时间不等于 GPU 帧时间。两组每帧主通道 40 draw calls，首版分别为 93 和 62；该计数不含 ShadowMap pass。每端首屏各请求一张 WebP：桌面 136,030 B、竖屏 99,874 B，无 HDR 请求。游客端和后台端 `npm run build` 通过（仍有大 chunk 提示），`git diff --check` 通过。

- Playwright 验证文本提问、SSE 音频播放与停止、VRM 口型、`ningling_exhibit_draft` 资源请求、文字记录与景点探索。验证 Legacy 往返五轮复用同一画布，发材质原值恢复；管理员背景不请求庭院图；Canvas 2D 与 WebP 的失败降级、卸载后调试引用清理通过。
- 未联通真实后端语音/识别，未进行手机实机性能测试。
- Go Luna 完成场景与材质实现，Astra 用实际截图盲审，Sol 做只读结构审查。美术资产费用 0 元，无购买或充值；本轮未调 Claude/xiaoni，模型实际结算账单不可见。

## 首版归档

## 60 秒实测

Apple M5 MacBook Air，Chrome headless，ANGLE/Apple Metal。桌面为 1440×900、DPR 1；竖屏为同一台 Mac 上的 390×844、DPR 3、触控模拟，庭院实际渲染 DPR 上限为 1.25。两组均等待 VRM 加载和 1.7 秒预热后测量，使用相同的空游客 API fixture 和 reduced-motion 设置。最终两次各记录 60.48 秒。

| 版本 | FPS | 帧间隔 P50 / P95 | CPU render 提交 P50 / P95 | 画布缓冲 |
| --- | ---: | ---: | ---: | ---: |
| 原版桌面 | 58.80 | 16.7 / 18.6 ms | 1.5 / 2.3 ms | 876×728 |
| 庭院桌面 | 58.71 | 16.7 / 19.0 ms | 1.8 / 3.0 ms | 876×804 |
| 原版移动模拟 | 58.55 | 16.7 / 19.0 ms | 1.6 / 2.5 ms | 549×708 |
| 庭院移动模拟 | 58.61 | 16.8 / 19.1 ms | 1.8 / 2.9 ms | 457×671 |

CPU 提交为 `renderer.render()` 的墙钟时间，包含渲染提交和探针成本，不能当 GPU 帧时间。`renderer.info` 起止资源量稳定；原版两端为 30 draws、56,990 triangles、100 points、20 geometries、41 textures、10 shader programs；最终桌面为 93 / 61,872 / 0 / 82 / 47 / 16，最终移动模拟为 62 / 60,012 / 0 / 48 / 47 / 15。新增静态几何提高了 draw calls，移动模拟目前没有出现可见帧率损失；低端 GPU 尚无证据。

最终游客首次到 VRM ready：桌面 764 ms，移动模拟 688 ms（浏览器本机 dev + API fixture，包含导航和探针）；VRM 同为 1,693,712 B，资源请求约 21 / 27 ms，基线约 26 / 28 ms。`paving.webp` 本机请求约 3–4 ms。生产构建新增地坪贴图 40.03 kB，游客 JS/CSS gzip 增约 8.8 kB，合计约 **48.8 kB**；默认庭院冷加载不再请求原背景图（dev 基线约 448 kB）。此处不将本机加载时间外推为公网或蜂窝网络时间。

可核对 [实测 JSON 与最终逐帧 CSV](measurements/)。生产 `npm run build` 游客端和后台端通过，均有大 chunk 提示。`git diff --check` 通过。移动实机约 30 FPS 目标待验证。

## 功能回归范围

- Playwright 用本地录音与 `avatar`、`text`、`audio`、`done` SSE fixture 验证提问、讲解播放与停止、口型表情变化、宁灵引景 VRMA、文字记录和景点探索工具。使用真实浏览器音频和 WebGL，未连接生产语音、识别或讲解后端。
- `?stage=legacy` 可用；在同一画布重复切换 5 轮，肤色 MToon 原值恢复，渲染资源计数不增长。验证卸载触发 renderer 销毁、开发调试引用清理；重新加载能正常进入自定义背景且不取地坪图像；禁用 2D Canvas context 时回退原背景，VRM 正常加载。
- 基线已有 `welcome_invite` 不在启用动作名单中的控制台警告，最终依然可见；两次性能采集未记录页面异常。该警告与本轮验证通过的宁灵引景动作分别记录。

## 费用与分工

- OpenCode Go `deepseek-v4.1-flash` 做首轮尝试，连接多次中断；`gpt-6-luna` 完成场景、材质、接入和迭代。既有 `cli-proxy` 的 Astra 做视觉盲审、Sol 做只读结构盲审。未购买、充值或使用付费美术资产。
- CLI 项目统计的独立 Go 会话收费字段为 `$0.00`，无法据此认定实际用量为零。[模型目录](https://models.dev/api.json)单价结合当日项目 token，按较高档位并计入 reasoning 估算，Go 等值用量约 **$0.29 以内（约 2.1 元）**，不是供应商结算账单；既有代理的账单不可见。Claude/xiaoni 的价格与余额未能确认，未发起美学请求。
