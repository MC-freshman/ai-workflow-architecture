# V-TABLE-v5 模块替换矩阵（78 模块逐行）

- 来源：`architecture-manager/src/app/module-contracts.json`（生成时间 2026-11-15T05:29:55.185Z）
- 汇总：78 模块 / 74 可替换 / 4 受保护；25 面板 / 12 视图 / 119 通道
- 规则：`自写实现`/`软件接入` 是候选，不等于已经启用；任何替换必须走同契约适配器、健康检查、计划确认与回退。`remoteLoad` 必须为 false。
- 受保护核心：`entry-preload`、`mech-infrastructure`、`mech-transactions`、`packaging-config`；默认只验收“拆卸/替换失败关闭”，不承诺替换实现。
- 影响范围中的“闭包”是 `closure` 派生数，代表替换/拆卸会波及的模块数；“通道”是该模块声明的 IPC 面；“写权限”非空必须走事务计划。

## 总则

| 类别 | 默认 | 自写实现 | 软件接入 | 影响范围 |
|---|---|---|---|---|
| 只读 domain | 保持现实现 | 本地适配器 + 同契约测试 | 本地钉版库，禁远程代码 | 查询结果、审计/证据读取、依赖闭包 |
| 写 domain | 保持事务内核 | 自写 startup adapter，必须走 plan/apply/verify | 仅在本地进程内适配，需权限与回滚 | 写入目标、权限、审计、回滚、失败关闭 |
| UI panel | 现有 panelLoader | 清单驱动 lazy loader | 本地组件包，构建时打入 | 视图导航、空态、面板替换、截图回归 |
| external surface | JSON/MCP/文档面 | 本地 JSON/SQLite/文件 | 版本化外部工具，只读优先 | 数据格式、哈希、导出、恢复 |
| protected core | 4 个核心不可替换 | 仅研究选项 | 不开放默认接入 | 入口、preload、打包、事务内核；默认拒绝拆卸 |

## 逐模块矩阵

### 外部适配面（3）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `defect-book-surface` | M23 | external-adapter | yes | 保持 JSON | 保持 JSON | SQLite（治理判据重写） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `docs-site-surface` | M21 | external-adapter | yes | 自写 SSG（不推荐） | 自写 SSG（不推荐） | VitePress/Astro：高成本（门禁重写） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `mcp-recipe-surface` | M20 | external-adapter | yes | 保持自包含 stdio（零依赖硬优点） | 保持自包含 stdio（零依赖硬优点） | @modelcontextprotocol/sdk（钉版；配方安装需 npm 依赖） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 领域模块（12）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `domain-audit` | M10 | startup | yes | 保持自写 | 保持自写 | SQLite/sql.js（引依赖、迁移成本） | 闭包 26；通道 4；写权限 1 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `domain-certification` | M08 | startup | yes | 共享 platform-conformance 判据（已接） | 共享 platform-conformance 判据（已接） | 同左 | 闭包 26；通道 2；写权限 1 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `domain-docs` | M12 | startup | yes | 可重写 | 可重写 | 无等价 | 闭包 26；通道 4；写权限 2 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 4 | `domain-git` | M09 | startup | yes | 保持自写计划层 | 保持自写计划层 | isomorphic-git（Windows 凭据/GPG/性能局限）或 simple-git | 闭包 26；通道 2；写权限 0 条；remoteLoad=false；pilot=git-alt-write（真实 commit/revert） | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 5 | `domain-intake` | M05 | startup | yes | 手动 CLI 发布（release_tool 路径）可作降级 | 手动 CLI 发布（release_tool 路径）可作降级 | 无等价 | 闭包 26；通道 20；写权限 9 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 6 | `domain-onboarding` | M03 | startup | yes | 契约不变、实现可重写 | 契约不变、实现可重写 | 无等价外部软件（厂商专有） | 闭包 26；通道 14；写权限 9 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 7 | `domain-plans` | M11 | startup | yes | 可重写 | 可重写 | 无等价 | 闭包 26；通道 33；写权限 32 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 8 | `domain-platforms` | M04 | startup | yes | 契约不变、实现可重写 | 契约不变、实现可重写 | 无等价 | 闭包 26；通道 18；写权限 9 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 9 | `domain-resources` | M07 | startup | yes | 直读三仓 registry（已如此） | 直读三仓 registry（已如此） | 无必要 | 闭包 26；通道 3；写权限 1 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 10 | `domain-runs` | M13 | startup | yes | 最小自写替代实现（P4 试点） | 最小自写替代实现（P4 试点） | 无外部等价（数据专有） | 闭包 7；通道 3（runs:detail/ledger/start）；写权限 1 条；remoteLoad=false；pilot=runs-alt-read | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 11 | `domain-software` | M06 | startup | yes | 简化直读配方 | 简化直读配方 | MCP 直连（09-22 登记方向，D-60 落差另案） | 闭包 26；通道 6；写权限 3 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 12 | `domain-workspace` | M14 | startup | yes | 可重写 | 可重写 | 无等价 | 闭包 4；通道 5；写权限 3 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 入口模块（3）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `entry-cli` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `entry-main` | M01 | startup | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `entry-preload` | M02 | startup | no（protected） | 保留原实现（受保护核心） | 仅研究；默认不替换 | 不开放默认接入 | 受保护核心；闭包 1；通道 0；拆卸/替换失败关闭 | `test/module-registry.test.mjs` | 拒绝替换；不产生 overrides |

### 门禁模块（16）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `gate-audit-workspace` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `gate-build-management-bridge` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `gate-check-governance-drift` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 4 | `gate-check-mcp-binding` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 27；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 5 | `gate-check-runtime-drift` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 6 | `gate-collect-seed` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 7 | `gate-conform` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 8 | `gate-conform-proof` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 29；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 9 | `gate-export-governance-public` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 10 | `gate-generate-module-registry` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 11 | `gate-generate-preload` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 12 | `gate-release-gate` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 13 | `gate-release-gate-waiting` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 14 | `gate-release-proof` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 15 | `gate-verify` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 16 | `gate-verify-onboarding` | M18 | startup | yes | 共享 architecture-ops/platform-conformance（已接） | 共享 architecture-ops/platform-conformance（已接） | 同左 | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 机制模块（6）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `mech-app` | M02 | startup | yes | 注册表派生校验（P2），声明源不变 | 注册表派生校验（P2），声明源不变 | electron-trpc：不推荐（重写 116 通道模型） | 闭包 3；通道 3；写权限 2 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `mech-core` | M16 | startup | yes | 保持 node:crypto | 保持 node:crypto | 外部 sha256sum（无必要） | 闭包 26；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `mech-infrastructure` | M15 | startup | no（protected） | 保留原实现（受保护核心） | 仅研究；默认不替换 | 不开放默认接入 | 受保护核心；闭包 26；通道 0；拆卸/替换失败关闭 | `test/module-registry.test.mjs` | 拒绝替换；不产生 overrides |
| 4 | `mech-transactions` | M15 | startup | no（protected） | 保留原实现（受保护核心） | 仅研究；默认不替换 | 不开放默认接入 | 受保护核心；闭包 26；通道 2；拆卸/替换失败关闭 | `test/module-registry.test.mjs` | 拒绝替换；不产生 overrides |
| 5 | `packaging-config` | M19 | startup | no（protected） | 保留原实现（受保护核心） | 仅研究；默认不替换 | 不开放默认接入 | 受保护核心；闭包 1；通道 0；拆卸/替换失败关闭 | `test/module-registry.test.mjs` | 拒绝替换；不产生 overrides |
| 6 | `schema-validation-dep` | M22 | startup | yes | 自写校验器（不推荐） | 自写校验器（不推荐） | 保持 ajv；fast-uri 漏洞经升级 ajv 修（另决） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 面板模块（25）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `panel-anchor` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `panel-audit` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `panel-body-intake-panel` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 4 | `panel-catalog` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 5 | `panel-clone` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 6 | `panel-cockpit` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 7 | `panel-documents` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 8 | `panel-git` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 9 | `panel-global-update` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 10 | `panel-governance` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 11 | `panel-inbox` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 12 | `panel-integration` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 13 | `panel-onboard` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 14 | `panel-plan-preview` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 15 | `panel-plancenter` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 16 | `panel-platform` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 17 | `panel-platform-resource-versions` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 3；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 18 | `panel-pulse` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 19 | `panel-releases` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 20 | `panel-resources` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 21 | `panel-run-timeline` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 22 | `panel-runs` | M13 | ui-lazy | yes | 最小自写替代实现（P4 试点） | 最小自写替代实现（P4 试点） | 无外部等价（数据专有） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false；pilot=panel-runs-alt（已注册 loader） | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 23 | `panel-safety` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 24 | `panel-software` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 25 | `panel-stats` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 2；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 运行时模块（1）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `runtime-probes` | M17 | startup | yes | 部分探针 Node 化（逐项评估，另案） | 部分探针 Node 化（逐项评估，另案） | 保持 Python（BP-1 §1.6③ 平台 runtime） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

### 视图模块（12）

| # | 模块 | matrix | composeMode | 可替换 | 默认路径 | 自写实现 | 软件接入 | 影响范围 | 健康检查 | 回退 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `view-audit` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 2 | `view-dashboard` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 3 | `view-documents` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 4 | `view-git` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 5 | `view-governance` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 6 | `view-inbox` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 7 | `view-intake` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 8 | `view-platform` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 9 | `view-resources` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 10 | `view-runs` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 11 | `view-safety` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |
| 12 | `view-software` | M01 | ui-lazy | yes | 配置驱动注册表 + 按视图懒加载（P3） | 配置驱动注册表 + 按视图懒加载（P3） | single-spa / 模块联邦：不可行（CSP connect-src none 禁远程加载） | 闭包 1；通道 0；写权限 0 条；remoteLoad=false | `test/module-registry.test.mjs` | adapter 失败 -> baseline/禁用 override -> 重建 registry |

## 影响范围读法

- `闭包` 越大，拆卸/替换影响越广；替换前必须看 `closure` 内的模块。
- `写权限` 非空的行必须走事务计划、确认、应用、验证、回滚，不能直接写。
- `external-adapter` 行只能接本地钉版软件或本地文件，不允许 renderer 远程加载。
- 4 个 protected 行即使 `replaceable=false` 也必须保留健康检查和拒绝测试，不能静默绕过。
- 本矩阵只证明“契约级可替换候选”存在；不证明 74 个模块都已在生产替换。当前 `module-replacement-status.json` 仍是 74 contract-tested / 0 real-replacement。

生成脚本：`build-v5-matrix.py`；CSV：`V-TABLE-v5-MODULE-MATRIX.csv`。
