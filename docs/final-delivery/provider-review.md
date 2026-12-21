# I3 / V4 供应商派发与就绪复验

**结论：可合入。** `7abe4c68609fd3d3f74a13c210fe529e4bb8df47` 修复前轮确认的 P2：百炼 ASR 四项适配器配置齐全、但未设置浏览器录音所需公网基础地址时，`/ready` 不再误报就绪。未发现本次范围内新的阻断问题。此结论仅放行配置、派发和就绪变更，不放行百炼公开录音、真实供应商调用或生产出站。

## 审查对象与集成边界

- 候选工作树 `/Users/yumir/RuanJianBei-delivery-providers`，HEAD `7abe4c6`，工作树干净。`git merge-base 0998a44 HEAD` → `392c853da84e58e65a85782588ab7c9a88c6e116`；`git log --oneline 392c853..HEAD` 仅有 `2e7f16a`、`3316dbc`、`7abe4c6`。`git diff --check 392c853..HEAD` 退出 0、无输出。
- 集成工作树审查时为 `e713283`。应合入上述变更而非用候选树覆盖集成树；`0998a44` 不是候选祖先，直接比较两棵树会把集成侧已存在的网关及凭据排除规则显示为候选删除。集成树 `git check-ignore -v deploy/runtime.env` 仍命中 `.gitignore:24:/deploy/runtime.env`。未实际合并或验证合并后的树。

## 前轮 P2 复验（已关闭）

`backend/app/core/config.py:321–337` 保留四项适配器判定，新增单独的应用级判定；`backend/main.py:59–71` 仅在选择百炼并满足原四项条件后检查公网基础地址。录音上传与适配器执行路径未改（`backend/app/api/voice.py:122–126,165–188`；`backend/app/services/asr/bailian.py:37–49,179–180`）。

| 独立合成探针 | 实测结果 |
|---|---|
| 百炼四项齐全，`ASR_PUBLIC_AUDIO_BASE_URL` 分别为 `''`、仅空格和制表符 | 适配器 `_is_configured()` 仍为 `True`，应用判定为 `False`；两次 `/ready` 均为 503，唯一失败标签 `bailian_asr_public_audio_base_url_missing`。同一配置上传合成 WAV 仍为 HTTP 200、`provider=bailian_unavailable`，明确提示需要公网录音 URL；不是识别成功。 |
| 四项齐全，基础地址为合成 `.invalid` 地址（带首尾空白） | 只请求 `/ready`，返回 200、空失败列表；未上传音频、未解析该地址，也不证明公网可达。 |
| 基础地址非空，四项分别单独设为空白 | 适配器和应用判定均为 `False`；四次 `/ready` 均为 503。Key 缺失仍报 `asr_api_key_missing`；模型、提交 URL、轮询 URL 缺失仍报 `bailian_asr_configuration_incomplete`。 |
| ASR/TTS/LLM/视觉走 stub，基础地址仅空白 | `/ready` 200；合成 WAV 和测试 PNG 经实际路由均返回 200、`provider=stub`。 |

前一轮在 `3316dbc` 的 64 组火山凭据冲突/空白/请求头探针已通过；本轮未重跑该独立矩阵，但重跑了火山及派发回归测试。前轮核对的顺序是同字段构造覆盖值 → ASR 专用值 → 火山 TTS 值，去空白后判断；新式 API Key 存在时使用新式头，否则用旧式 App ID + Access Key 双头。通用 `ASR_API_KEY` 不计入火山 ASR 就绪，TTS 回退是否真的获准访问 ASR 资源仍不能离线判断。

## 运行手册与剩余边界

候选 `docs/deployment/RUNTIME.md:105–110` 明确这是非空检查，不探测公网，也不代表公开录音模式已获准。部署模板 `deploy/runtime.env.example:18–28` 保持 stub 默认。手册的“仍降级”适用于当前未授权、**保持公网地址未配置**的部署；它不是额外的程序授权闸。已有 `_prepare_public_audio_url()` 在配置非空可用基础地址时仍可能落盘、生成下载地址并把 URL 交给适配器；这条路径没有被本次修订开启或加固。手册可把上述前提写得更直白，避免把供应商未放行误解为代码强制拒绝。验收及未获授权的部署保持 stub 或留空，不填真实公网地址。录音访问控制、留存与清理、百炼结果下载目的地、生产网络策略、计费和供应商权限均未放行。

## 实际命令与未测项

- 在候选 `backend/` 用现有隔离 venv `/Users/yumir/RuanJianBei/backend/.venv/bin/python -B`（Python 3.13.16）运行；`env -i` 清空继承环境，确认候选无 `backend/.env`，设置离线环境变量并屏蔽 Python IPv4/IPv6 连接与 DNS。先跑上表独立内联探针，实际 ASGI 路由、假数据库计数、合成 WAV/测试 PNG；**拦截出站尝试 0**。
- 同样的网络保护下，通过内联包装器执行下列 pytest 参数（退出 0）：

  ```text
  pytest -q -rs -p no:cacheprovider \
    app/tests/test_readiness_configuration.py \
    app/tests/test_asr_bailian.py app/tests/test_asr_volcengine.py \
    app/tests/test_asr_local_sensevoice.py app/tests/test_voice_api.py \
    app/tests/test_vision_api.py app/tests/test_deepseek_vision_service.py \
    app/tests/test_budget_provider_guards.py \
    -k 'not experimental_ledger and not ffmpeg_transcoder and not survives_process_kill'
  ```

  **147 passed、1 skipped、13 deselected、1 warning；拦截出站尝试 0。** 跳过项是缺本地 SenseVoice 模型；警告来自依赖的弃用提示。
- 未用真实服务、真实密钥或真实录音；未运行启动生命周期、数据库/索引集成、实际公网音频上传/回取、真实 SenseVoice 推理、FFmpeg 转码或跨进程实验账本。进程内零出站不能代替部署级网络隔离证明。未修改业务文件、未提交。

## 合入后复跑

按候选提交顺序拣入 `737323a`、`f107a53`、`7a05674`；网关清单 `python3 -B scripts/render_api_policy.py --check` 保持通过。在 `7a05674` 的干净归档上用私有 SQLite、`q2-overlay-v2` 和仅允许回环的系统网络沙箱，运行 `test_gateway_api_surface.py`、`test_readiness_configuration.py`、`test_voice_api.py`、`test_vision_api.py`、`test_asr_bailian.py`、`test_asr_volcengine.py`，退出 0：**129 passed，1 warning**。[运行日志](evidence/quality-provider-integration-7a05674.txt)
