# V1 独立复验：网关 API 清单与生成器

审查对象：`/Users/yumir/RuanJianBei-delivery-gateway`，`4e4f0c5` 相对 `392c853`。按交付索引的 I1/V1 范围，独立核对实际挂载、生成物及站点/鉴权边界。**V1 代码范围内未发现合入 blocker；不等于真实 NGINX 或演化功能已验收。** 未修改审查工作树、未启动服务、未使用实际凭据。

## 已证实的结果与限制

- **原有阻断已解除。** 在内存执行基线的生成器导入，复现 `ModuleNotFoundError: check_repo_map`；目标改从仓库内的 `scripts/_api_route_scan.py` 导入（`scripts/render_api_policy.py:12–16`）。基线 98 项的 `(method, path, boundary, sites)` 全部原样保留；新增 16 项全部是 `admin-token`、仅管理站，游客 map 字节未变。新增项是 `/api/evolution` 10 条和知识导入/理解 6 条（`deploy/api-surface.json:284–364,468–517,604–612`；`deploy/nginx/admin-api-map.conf:15–18,26,45–50,53–56,61`）。
- **当前路由等价成立，限注册的应用 HTTP API。** `backend/app/api/router.py:7–28` 的 21 个子 Router 由 `backend/main.py:186–206` 挂载。直接导入实际 `main:app`、不运行 lifespan：`api_router` 有 112 个 `APIRoute`，`app` 有 114 个（另两项是 `/health`、`/ready`）。实际 `APIRoute` 与静态采集按 `(method, path, handler, source file)` 多重集完全相等；JSON 按 `(method, path)` 也完全相等，无重复、遗漏或额外条目。额外枚举得到 4 个普通 `Route`（OpenAPI/文档，均非 `/api/`）与 `Mount /ui-assets`，不归 API map 管；当前无 `/api/` 下的其他路由类。`backend/main.py:235–240` 可再挂载 legacy SPA，本次未出现；部署候选也关闭后端 SPA。未挂载的 `backend/app/api/map_routes.py` 不应计入。`/health` 清单的 `internal/gateway` 是分类标记，不是仅内网可访问的保证；游客模板显式代理 `/health`（`deploy/nginx/tourist.conf.template:37`），`/ready` 未配置站点代理。
- **真实端点的鉴权与策略一致。** 递归检查依赖图：64 个 `admin-token` 项都绑定 `require_admin_token`，其他项不绑定；30 个 `visitor-cookie` 项都绑定 `get_tour_identity`，这不是对每项的资源授权/CSRF 做全量复验。`/api/evolution` 在 Router 级绑定管理员依赖（`backend/app/api/router.py:28`、`backend/app/api/evolution.py:29`），知识导入和知识条目也同样绑定（`backend/app/api/knowledge_imports.py:27`、`backend/app/api/knowledge.py:24`）。对实际 `main:app` 用本机进程内请求，不带 `Authorization`，新增 16/16 条均返回 `401`（鉴权实现：`backend/app/api/auth.py:60–81`）。双站 map 的规则顺序、代表性参数路径与 112 条 `/api/` 注册条目逐项对比，0 个站点分类不一致；这个结果是静态 map 校验，不是 NGINX 请求结果。
- **非阻断，已证实：新增私有脚本直接运行走入失效的文档检查。** `python3 -B scripts/_api_route_scan.py` 实测退出 1，报告六份不存在的文档（`scripts/_api_route_scan.py:17–21,169–206`）。V1 的生成器只导入 `collect_routes`，不受影响。建议删除误带入的旧文档检查入口，或明确将其与生产 API 扫描分离；不必新增伪造文档来满足退出码。
- **残余风险：`--check` 本身不会防止未来路由注册方式漂移。** 扫描只识别显式所有者及有限注册形式（`scripts/_api_route_scan.py:49–98,101–135`），例如不处理 `mount`、不沿别名追踪，也不核对鉴权依赖。`scripts/render_api_policy.py:19–44,122–132` 的分类依赖文件/函数名，`--check` 只比较自产 JSON/map。当前已从运行时排除漏项，未证实当前有路由暴露或遗漏。建议把本次运行时枚举（显式报告 `/api/` 下不同路由类）、依赖校验和站点断言固化成回归测试。

## 实测记录

| 检查 | 环境 / 结果 |
| --- | --- |
| `python3 -B scripts/render_api_policy.py --check`；`git diff --check 392c853 4e4f0c5` | macOS / Python 3.12.9，均退出 0；核对已入库 JSON 和两份站点 map。 |
| `--check --render-nginx`，在内存拦截文件写入 | 5 个输出：两站点配置、两份 map、代理 snippet；域名映射、输入 `1 × 50 MiB` 的 `55m`、另测 `20 × 50 MiB` 的 `1009m`、map 和 snippet 原样复制均通过；未写盘，也未执行 `nginx -t`。 |
| 实际 `main:app` 的路由、依赖、双站 map 对比及无凭据请求 | macOS / 既有 Python 3.12.16 测试环境，清空继承环境；114/114 多重集匹配，112 项双站分类一致，16/16 新增项无凭据返回 `401`。 |
| `test_dynamic_evolution.py` 与 `test_knowledge_generation.py::test_qa_pipeline_uses_live_database_fallback_when_vector_index_is_stale` | pytest 10 passed；包含演化鉴权、发布/回滚服务回归和知识世代过期时的数据库回退。1 条依赖弃用警告。 |
| `test_guide_loop_knowledge_binding.py` | pytest 2 passed；不改测试文件，在进程内把 `tmp_path` 对应数据库切换为 SQLite 内存 URI。覆盖重新发布/撤回后隐藏旧答案、拒绝失效绑定。 |
| `test_knowledge_generation.py::test_knowledge_generation_is_durable_and_index_generation_lags_after_change` | 不计为通过。同样的内存 URI 运行到关闭最后连接、重新打开数据库时丢失数据，`generation` 为 1 而非 2；该用例本就要求磁盘持久化。未运行原生磁盘夹具，不能据此判定产品缺陷或持久化已通过。 |
| `node --test frontend/tests/request-generation.test.mjs` | Node 24.11.0，3 passed；仅覆盖前端请求世代，不是浏览器绑定 E2E。 |

## 发布前尚需验证

- Compose 实际挂载的是两份生成站点配置、两份 map 和 snippets；API 没有独立宿主机端口（`deploy/compose.yaml:31–55`）。未运行 NGINX/Docker、`nginx -t`、真实域名/TLS、站点转发或已鉴权业务成功路径。真实部署验收应使用生成物，不能拿未加载 map 的 `deploy/nginx/default.conf:8–15,37–44` 当等价配置。
- 网关放行并未接通演化管理页面：实际 split-admin 路由没有 `/admin/evolution`，未匹配路径重定向到 dashboard（`frontend/apps/admin/router.js:16–26`）。如果把演化界面列为交付能力，这是该能力的阻断项，不是 V1 的 API 清单回归；还须按 V2 验证演化发布约束。未运行浏览器绑定、真实 PostgreSQL、磁盘持久化或真实向量索引路径。
