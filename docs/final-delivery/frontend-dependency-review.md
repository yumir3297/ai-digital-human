# V5 前端依赖独立复验

**结论：V5 通过，未发现两站静态交付的阻断项。** 候选的生产 npm 依赖图从 9 条 high 记录降至 0；全量图仍有 4 条 moderate 记录，均属于既有的开发期 glTF CLI 链路，不能等同于生产运行时风险。若交付改为在生产主机、带发布凭据的 CI 或其他共享环境中运行该工具处理外部输入，应重新审查这一边界；若 CI 规则要求全量审计为零，候选不满足该规则。

审查范围：`351a26ea821005c1da9ca82409e398ee956bcd63` 对 `392c853da84e58e65a85782588ab7c9a88c6e116`，仅 `frontend/package.json` 与 `frontend/package-lock.json` 有变更；`git diff --check` 通过。以下行号均指候选提交。验证时间为 2026-12-21 UTC（本地 12-22），macOS 26.5.1 arm64，Node v24.11.0、npm 11.6.1。

## 已确认的残余

**中等，开发工具链，非本次静态交付阻断。** `frontend/package.json:38` → `frontend/package-lock.json:634–642` → `:109–123` → `:3058–3068` → `:3657–3665`：`@gltf-transform/cli@4.5.1 → @donmccurdy/caporal@0.0.10 → glob@10.5.0 → minimatch@9.0.9`。其中 `glob`、`minimatch` 命中公告范围，上游两条是传递影响，不是额外的独立漏洞。此链会随完整开发安装进入本地工具环境；若调用该 CLI 处理不可信输入，风险留在运行 CLI 的进程及其可访问的工作目录。它不在 `--omit=dev` 实际安装中，未发现两站入口或构建脚本引用它；仓库的单独素材压缩脚本 `frontend/scripts/compress-vrm.mjs:34–36` 引用的是 `core`、`extensions`、`functions`，不是 CLI。`docs/deployment/RUNTIME.md:68–79` 的发布对象是两站静态产物，不是前端 `node_modules`。

官方 Registry 当时的 CLI 与 Caporal 稳定版本分别仍为 `4.5.1`、`0.0.10`；Caporal 约束为 `glob ^10.3.3`，当前 `10.x` 最新仍为 `10.5.0`。npm 给出的 `3.5.1` 是跨主版本**降级**，并非已验证的兼容修复；不建议为清零而强装跨主版本传递依赖。后续应跟踪上游，或独立验证把素材脚本所需模块声明为直接开发依赖后移除 CLI 的可行性。在此之前仅在隔离的开发环境处理可信素材。[锁定链与生产安装](evidence/dependency-boundary.txt) · [官方 Registry 版本记录](evidence/dependency-dev-residual.txt) · [全量审计](evidence/dependency-audit-target-full.json)

## 锁文件、来源与图边界

- `frontend/package.json:23–43` 与 `frontend/package-lock.json:7–29` 根依赖声明一致。两边均无 `overrides`，不是靠强制覆盖解决：Vue 及其编译、运行组件统一为 `3.5.48`（`:1987–2120`、`:4686–4699`）；`@vitejs/plugin-vue@6.0.7` 的 Vite/Vue peer 与当前版本匹配（`:1970–1985`）。`vite@7.3.8` 明确允许 esbuild `^0.27.0 || ^0.28.0`，锁定的 `esbuild` 和各平台包同为 `0.28.2`（`:2811–2854`、`:4610–4629`）。官方 Axios `1.22.0` 声明不再含 `proxy-from-env`，锁删除与发布元数据一致；`follow-redirects@1.16.3`、`form-data@4.0.7` 符合新约束（`:2309–2318`、`:2931`、`:2968`）。安装未使用 `--force` 或 `--legacy-peer-deps`。
- 候选 371 个非根锁条目的 `resolved` 均为 `https://registry.npmjs.org/`，均含 SHA-512 SRI。52 个有变更且保留的条目逐个比对官方精确版本元数据（名称、版本、tarball URL、SRI、依赖/peer/平台声明），并实际下载 tarball 重算 SHA-512。51 个逐字段一致；`dompurify@3.5.2` 的版本接口把 `@types/trusted-types` 同时列作普通和可选依赖，官方 tarball 的 `package.json` 只列可选项，和锁一致，独立重算 SRI 也一致。对未变更条目尝试逐条核对 Registry 元数据时超时，仅有部分结果；未对其余未变更条目逐包做独立来源验证，也未验证发布者签名或构建来源证明。[变更条目验证](evidence/dependency-registry-changed.txt) · [DOMPurify 复核](evidence/dependency-registry-dompurify.txt) · [未变更条目抽查](evidence/dependency-registry.txt)
- `--omit=dev` 实装 111 包，保留 Axios、DOMPurify、Vue，也保留 Vue 传递引入的 `@vue/compiler-sfc`、`@vue/server-renderer`、PostCSS、nanoid 和 `source-map-js`；不能因为 `compiler-sfc` 同时写在 `devDependencies`、或 PostCSS 也被 Vite 引用，就从生产 npm 图排除它们。Vite、esbuild、Playwright 与上述 glTF CLI 链在生产实装中缺失。反过来，生产 npm 图**不等于**浏览器打包图或已经确认的可达调用。例如工程通过 `frontend/src/api/transport.js:1–13` 使用 Axios，通过 `frontend/src/composables/useMarkdown.js:2,55` 清理 Markdown 渲染结果；不能仅凭锁存在就推断 Axios 的 Node 传递包或 Vue SSR 代码在浏览器中运行。

## 实际验证

从候选 `git archive` 解出 `frontend`、`data`、`docs`、`scripts` 至临时目录；没有复用工作树、已有 `node_modules`、全局缓存或真实配置。使用隔离 HOME、缓存和 `env -i`，只向官方 Registry 查询公开依赖。最初将 npm 的用户与全局配置都指向 `/dev/null`，因重复路径报错；改用两个不同的隔离空路径后重跑成功，不是候选安装错误。

| 检查 | 结果 |
| --- | --- |
| `npm ci --no-audit --no-fund --strict-peer-deps --foreground-scripts`；`npm ls --all` | 均退出 0；安装前后 manifest/lock 的 SHA-256 未变。安装有既有 `glob@10.5.0` 弃用警告。[记录](evidence/dependency-install.txt) |
| 单独目录 `npm ci --omit=dev --no-audit --no-fund --strict-peer-deps`；`npm ls --all --omit=dev` | 均退出 0；核对关键包实际有无。[记录](evidence/dependency-boundary.txt) |
| `npm test` | 310/310 通过，未跳过；退出 0。[记录](evidence/dependency-test.txt) |
| `npm run build` | 游客端、管理端均成功，两个 `index.html` 与构建清单存在，游客端生成 `sw.js`、离线预缓存清单。两站均有超过 500 kB 的 chunk 提示，未阻断构建。[构建](evidence/dependency-build.txt) · [产物检查](evidence/dependency-boundary.txt) |
| `npm audit --package-lock-only --json --omit=dev` | 同一 Registry：基线 9 high，退出 1；候选 0，退出 0。[基线](evidence/dependency-audit-baseline-prod.json) · [候选](evidence/dependency-audit-target-prod.json) |
| `npm audit --package-lock-only --json` | 基线 17 条（2 critical / 9 high / 5 moderate / 1 low），候选 4 moderate；均退出 1。四次审计请求均得到官方 Bulk Advisory HTTP 200。[基线](evidence/dependency-audit-baseline-full.json) · [候选](evidence/dependency-audit-target-full.json) · [退出状态](evidence/dependency-audit-status.txt) |

未跑浏览器 E2E、真实服务、跨 OS 或其他 Node 版本的安装构建、实际静态发布，也未做浏览器 bundle 的逐模块溯源。不执行漏洞利用或复现，不访问真实配置。生产审计为零只说明该时间点官方审计对本锁定生产图无报告；最终合并提交仍应独立重跑安装、两站回归和审计。Context7 查询配额已耗尽；本次验证依据 npm 官方文档、Registry 实际响应和本地证据，不依赖第三方文档摘录。
