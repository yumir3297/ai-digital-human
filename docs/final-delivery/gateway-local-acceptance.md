# 本机 NGINX 双站验收

2026-12-22，macOS arm64，分支提交 `44bf26e`。从 NGINX 官方源码构建 `1.28.3` 到私有临时目录；未安装到系统。本次按 [官方构建说明](https://nginx.org/en/docs/configure.html)及[配置检查参数](https://nginx.org/en/docs/switches.html)复验，Context7 配额不可用。使用本地 Python 3.13 的既有虚拟环境、一次性迁移的 SQLite、真实 `main:app` 和合成登录；Uvicorn 关闭 lifespan，未启动后台任务或供应商。两个站点用合成静态页验证各自的入口，NGINX 和 API 都只监听回环地址。测试完成后停止本次进程。

生成命令：

```sh
python3 -B scripts/render_api_policy.py --check --render-nginx "$TEST_DIR/generated" \
  --tourist-host guide.example.test --admin-host admin.example.test
```

将生成的两份 map 原样加载到 `http`；临时副本仅将站点监听、静态根目录、snippet 路径和上游地址改为本机路径/端口。`nginx -t` 退出 0。向 `127.0.0.1` 发送 HTTP 请求并选择对应站点 Host；成功登录所得令牌只存在于进程内。

| 请求 | 游客站 | 管理站 |
| --- | --- | --- |
| 对应的游客/管理页面入口 | 200，游客静态占位 | 200，管理静态占位 |
| `GET /health` | 200 | 未检查 |
| `GET /api/visitor-config` | 200 | 404 |
| `POST /api/auth/login`，合成正常账号 | 404 | 200 |
| `GET /api/knowledge-imports/recent`，无管理员令牌 | 404 | 401 |
| `GET /api/evolution/overview`，无管理员令牌 | 404 | 401 |
| 上述两条管理 GET，使用登录所得令牌 | 未检查 | 两条均 200 |
| 未列入清单的 `/api/` 路由 | 404 | 404 |

这是本地 HTTP 网关验证。浏览器完整工作台链路、Linux Compose 镜像、目标 HTTPS 和管理网入口需在相应配置上验收。[独立代码复验](gateway-review.md)记录了全部 114 条路由、依赖和新增路径的检查。

在 `60209c3` 上另外运行 `python3 -B scripts/render_api_policy.py --check` 和 `backend/app/tests/test_gateway_api_surface.py`（5 项通过）：比对运行时注册与清单时包含 `/health`、`/ready`，同时检查 `/api` 下不允许隐式挂载和三个管理路由组的令牌依赖。修正已合入为 `6099935`、`2731dd3`；这是应用导入级测试，未替代以上 NGINX 实测。
