# 参赛交付验收

**状态：本机候选 `b6f6f8718fce72ad9f339a2762cf85d229aa1555` 已完成同源验收。** 双站制品限受控私有使用；尚未冻结、推送、打标签，也未批准对外分发或生产部署。正式验收以 `integration/competition-final-delivery` 同一源码提交和对应双站制品为准。[交付台账](README.md)记录各项归属。

## 已有证据

| 场景 | 结果与适用范围 |
| --- | --- |
| 游客与管理站网关 | [本机 NGINX 基线](gateway-local-acceptance.md)覆盖分流、管理登录与令牌检查、未知路径拒绝；[`b6f6f87` 双站](product-gateway-worker-acceptance.md#b6f6f87-同-sha-已发布制品回归)从实际发布后的 `current` 供给页面。目标 HTTPS、正式端口与管理网准入待实测。 |
| 游客与工作台 | [`b6f6f87` 浏览器](product-gateway-worker-acceptance.md#b6f6f87-同-sha-已发布制品回归)通过 DOCX 上传、编辑、发布、游客同版本目录和 SSE 终态引用、实际 OCR、原件与草稿隔离，以及独立 worker 的合成行程确认和读回。问答走仓库回退。此前地图已覆盖两个移动视口；真实瓦片、定位、音频未验。 |
| 版本与索引 | [PostgreSQL 历史对照](postgres-acceptance.md)覆盖三个构造起点及 W02。[`b6f6f87` BGE + Chroma](knowledge-index-review.md#b6f6f87-迁移与索引同-sha-复跑)核对新库默认策略、实际重建和增量命中的版本与 chunk、撤回和空索引。 |
| 供应商与异常响应 | [配置派发与就绪](provider-review.md)离线通过；[导入与理解错误](knowledge-import-privacy-review.md)、[发布与流式错误](error-privacy-review.md)、[百炼传输日志](provider-error-privacy-review.md)通过独立复验并合入。真实出站与 TTS `200` 非音频语义未获验证通过。 |
| 安装与构建 | [前端依赖](frontend-dependency-review.md)及 [macOS 后端](deployment-audit.md)干净安装通过。[`b6f6f87`](evidence/quality-b6f6f87.txt)后端 1499 通过、71 跳过，前端 318 通过，双站构建、PostgreSQL 53 项、Chroma 34 项通过。目标 Linux 无镜像及平台哈希锁实证。 |
| 双站静态制品 | [`b6f6f87`](evidence/showcase-b6f6f87.txt)三种模式构建、随包通知原文及实际内嵌材料、历史 `current` 升级与回滚、旧 SW 接管、缺项及外发拒绝通过。 |
| 创新 | [独立证据复核](research-review.md)与[逐例实验](research-method-and-evidence.md)支持主体范围、撤回可见性和引用版本机制的说明。固定 BGE 对照未观察到 BM25 改善相关条目排名，且有跨景区结果和无答案题的错例；不申报总体准确率、语义检索提升或游客收益。 |

## 放行条件

1. **对外分发**：[双站随包通知已独立核验](showcase-review.md#b6f6f87-集成复跑)。仍须由负责人确认 DOMPurify 许可路径及对应义务、素材权属、历史分发和旧 SW/CDN 缓存处置。历史源码、构建包和已部署资产分别处理；受限模型和历史潜在凭据见[部署审计](deployment-audit.md)。凭据状态与授权由负责人私下确认。当前工具明确拒绝外发模式。
2. **冻结与签字**：`b6f6f87` 已锁定为本轮本机验收的源码 SHA，依赖和模型随证据记录；正式冻结须由负责人确认目标和签字。如有产品变更，在新的待冻结 SHA 上重新记录上述用例、退出码和跳过原因。
3. **目标部署**：按[运行手册](../deployment/RUNTIME.md)在确认过的 Linux 平台生成镜像 digest 和依赖锁，完成隔离恢复演练、迁移/初始化、`/health` 与 `/ready`、HTTPS、管理网准入、API 和独立 worker 检查。[本机恢复演练](deployment-audit.md#备份与恢复的本机演练)已还原合成数据库和状态文件。`505e15c` 的运营快照需单独核对迁移血缘。每景区独立实例、数据库、索引、上传、运行密钥和备份。
4. **真实业务与数据**：供应商及费用授权、出站范围、录音生命周期、真机 GPS/语音/口型、真实地图及联系电话核验仍待目标环境。演示和真实业务使用范围分别记录；公网放行还需满足[安全验收](security-acceptance.md)所列入口和数据边界。

本机整组回归从仓库根执行 [run-integration-regression.sh](evidence/run-integration-regression.sh)。它基于指定 SHA 建立干净归档，运行全量后端、前端离线锁定安装/测试/双站构建、流式断言、网关清单和两个分开的真实 PostgreSQL/Chroma 专项。另用[实际 BGE 生命周期](knowledge-index-review.md)和[双站浏览器流程](product-gateway-worker-acceptance.md)确认真实运行；目标 Linux 部署的验收要求见上一节。

目前没有最终发布包或目标部署验收签字。此记录可用于本机工程联调和评审复验。
