# 参赛交付验收

**状态：本机联调候选，尚未冻结，未批准对外分发或生产部署。** 验收以 `integration/competition-final-delivery` 同一源码提交和对应双站制品为准；下表分项结果来自不同候选，不能合并视为最终版本通过。[交付台账](README.md)记录分支、待验提交与各项归属。

## 已有证据

| 场景 | 结果与适用范围 |
| --- | --- |
| 游客与管理站网关 | [真实本机 NGINX](gateway-local-acceptance.md)：双站分流、管理登录与令牌检查、未知路径拒绝；[`6f62409` 的构建双站和 worker](product-gateway-worker-acceptance.md#6f62409-同-sha-回归)亦通过回环浏览器的发布及行程流程。目标 HTTPS、正式端口与限入管理网仍待实测。 |
| 游客与工作台 | [真实 API 和浏览器](product-acceptance.md)：合成 DOCX 导入、草稿隔离、游客目录和引用；开发期 embedding、数据库回退和业务 stub。[双站 UI 实测](product-ui-worker-acceptance.md)验证实际点击发布、游客读到同一版本，以及独立 worker 处理合成行程、确认保存后读回。地图覆盖两个移动视口；真实瓦片、定位、音频不在范围。 |
| 版本与索引 | [PostgreSQL](postgres-acceptance.md)：三个构造起点及 W02 历史对照，后续 `6f62409` 复跑 PostgreSQL 53 项、Chroma 34 项。[同 SHA BGE + Chroma](knowledge-index-review.md#6f62409-迁移与索引同-sha-复跑)核对空库策略种子，以及重建、增量发布和撤回时的实际匹配记录。 |
| 供应商与异常响应 | [配置派发与就绪](provider-review.md)离线复验通过，保持默认 stub；[知识导入与理解错误](knowledge-import-privacy-review.md)、[发布与流式错误](error-privacy-review.md)通过独立复验并已合入。[百炼传输日志](provider-error-privacy-review.md)仍待独立验收。 |
| 安装与构建 | [候选前端依赖](frontend-dependency-review.md)及 [macOS 后端](deployment-audit.md)干净安装通过。[集成快照 `6f62409`](quality-baseline.md#后续同源快照)后端 1466 通过、71 跳过，前端 312 通过、双站构建成功。目标 Linux 无镜像及平台哈希锁实证。 |
| 创新 | [独立证据复核](research-review.md)与[逐例实验](research-method-and-evidence.md)支持主体范围、撤回可见性和引用版本机制的说明。固定 BGE 对照未观察到 BM25 改善相关条目排名，且有跨景区结果和无答案题的错例；不申报总体准确率、语义检索提升或游客收益。 |

## 放行条件

1. **双站成品**：[`7b3cb30` 独立复验](showcase-review.md#7b3cb30-独立复验2026-12-22)通过本机发布/回滚、存量配置只读及游客端 Leaflet 通知，已合入内部集成。两站实际随包的其他第三方通知、素材权属及旧 SW/CDN 缓存处置仍阻断对外分发。历史源码、构建包和已部署资产分别处理；已知受限模型和历史潜在凭据见[部署审计](deployment-audit.md)。凭据状态与授权由负责人在私下确认。
2. **冻结复验**：只合入独立通过的候选；固定源码 SHA、依赖和模型，跑全量前后端、双站制品、网关、浏览器工作台发布与游客行程、真实数据库和 Chroma。记录测试退出码及跳过原因，按实际覆盖报结果。
3. **目标部署**：按[运行手册](../deployment/RUNTIME.md)在确认过的 Linux 平台生成镜像 digest 和依赖锁，完成隔离恢复演练、迁移/初始化、`/health` 与 `/ready`、HTTPS、管理网准入、API 和独立 worker 检查。[本机恢复演练](deployment-audit.md#备份与恢复的本机演练)已还原合成数据库和状态文件。`505e15c` 的运营快照需单独核对迁移血缘。每景区独立实例、数据库、索引、上传、运行密钥和备份。
4. **真实业务与数据**：供应商及费用授权、出站范围、录音生命周期、真机 GPS/语音/口型、真实地图及联系电话核验仍待目标环境。演示和真实业务使用范围分别记录；公网放行还需满足[安全验收](security-acceptance.md)所列入口和数据边界。

本机整组回归从仓库根执行 [run-integration-regression.sh](evidence/run-integration-regression.sh)。它基于指定 SHA 建立干净归档，运行全量后端、前端离线锁定安装/测试/双站构建、流式断言、网关清单和两个分开的真实 PostgreSQL/Chroma 专项。另用[实际 BGE 生命周期](knowledge-index-review.md)和[双站浏览器流程](product-gateway-worker-acceptance.md)确认真实运行；目标 Linux 部署的验收要求见上一节。

目前没有最终发布包或目标部署验收签字。此记录可用于本机工程联调和评审复验。
