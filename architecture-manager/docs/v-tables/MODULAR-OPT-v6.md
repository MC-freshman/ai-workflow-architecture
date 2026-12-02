# 模块化优化项与替换影响面（MODULAR-OPT-v6）

- 日期：2026-11-16（Asia/Shanghai）
- 基线：`architecture-manager` 0.9.1；78 模块 / 74 可替换 / 4 受保护 / 119 通道；生产 real replacement = 0，pilot = 3。
- 输入：`GAP-ANALYSIS-v6.md` 的 G-06（模块生产替换未完成）与 G-01～G-04（执行安全边界）。
- 定位：任务 3 的**设计稿**，不是实施授权。具体 P 步、工期与验收在任务 4 的 P 表中给出。
- 边界：不改变三仓骨架、不新增一级目录、不切换共享 `current`、不远程加载代码、不把 74 个契约候选写成 74 个生产替换。

## 1. 设计目标

把“模块可独立拆卸、替换、重组”从**声明**推进到**可机判的生产机制**，同时保持以下不变量：

1. **单一声明源**：`module-overrides.json` 是唯一开关；`module-registry.json` 永远是派生视图，禁手改。
2. **契约先行**：替换实现必须通过同一契约 fixture，输入/输出逐字可比；写域必须走 `plan → apply → verify → revert`。
3. **默认关闭**：基线默认 `overrides={}`；任何替换默认不启用，启用必须留证据。
4. **失败关闭**：缺 adapter、health 失败、依赖闭包不完整时回退 baseline 或显示统一空态，不得静默半替换。
5. **本地只读**：`remoteLoad=false`；第三方代码只能以本地钉版依赖/二进制/MCP 接入，CSP `connect-src 'none'` 不放宽。
6. **受保护核心不可替换**：`entry-preload`、`mech-infrastructure`、`mech-transactions`、`packaging-config` 只验收“拆卸/替换失败关闭”。

## 2. 当前基础与关键缺口

### 2.1 已有基础

| 件 | 位置 | 已具备 |
|---|---|---|
| 模块注册表 | `src/app/module-registry.json` | 78 模块、composeMode、enabled/replacement、视图组合 |
| 模块 manifest | `src/app/module-manifests/*.json` | entry/files/exports/contributes/permissions/dependsOn/runtimeCoupling/replacement/healthCheck |
| 契约矩阵 | `src/app/module-contracts.json` | 74 contract-tested / 4 protected；closure、channels、write 权限、remoteLoad=false |
| 开关 | `src/app/module-overrides.json` | `enabled` / `replacement`，默认空 |
| 组合根 | `src/app/composition-root.mjs` | 拓扑排序、依赖闭包、activate/deactivate/health/dispose、baselineAdapter |
| UI 装载 | `src/renderer/features/workspace/panel-loaders.mjs`、`ViewRenderer.jsx` | 本地动态 import、Suspense、错误边界、统一空态 |
| 试点 | `scripts/v3-pilot.mjs`、`pilot-adapters.mjs` | 3 个显式 adapter：domain-runs / panel-runs / domain-git |

### 2.2 关键缺口

1. **生产不注入 adapters**：`application.mjs:35` 调用 `loadRuntimeComposition({sourceRoot})`，没有 `adapters`；`module-overrides.json:4` 为空。开启 replacement 会在建窗口前 `COMPOSITION_INVALID`。
2. **调用面仍有静态旁路**：`command-api.mjs:48` 静态导出 `startRun`；`task_worker.mjs:11-12` 直接 import `api.mjs`，不知道 composition/adapter。即使主进程注入替代实现，`runs:start` 仍走原实现。
3. **契约是散文，不是机器可判**：`replacementContract` 是字符串（如“同 fixture run 目录 → 输出逐字可比一致”），没有 `contractVersion`、fixture 路径、lifecycle 语义、失败模式、数据所有权。
4. **pilot 不是生产**：`domain-runs` 只实现读面，未覆盖 `runs:start` 的写/安全契约；`domain-git` 是临时仓库 commit/revert probe，不是生产替换；`panel-runs` 只检查 loader 存在，未渲染验证。
5. **health 基线是 no-op**：`baselineAdapter()` 永远 `ok:true`，所以“78 active/healthy”只证明生命周期遍历，不证明实现可加载。
6. **影响面没有统一视图**：closure/channels/write 已有，但缺少数据格式、审计链、凭据、运行时耦合、打包/回滚、UI 可达性等维度。

## 3. 模块化优化项

### M-01 模块契约 v2：从散文到机判

- **目标**：每个模块声明可执行的替换契约，而不是一句自然语言。
- **设计字段**：
  - `contractVersion`（`ai-manager-module-contract/v2`）
  - `lifecycle`: `activate/deactivate/health/dispose` 的必填性与超时
  - `provides`: exports/channels/UI slots/gates
  - `requires`: 依赖模块、runtime coupling、外部 profile
  - `dataOwnership`: 读/写的数据文件、格式版本、迁移责任
  - `permissions`: read/write/channels、fs/network/process/credentials
  - `fixture`: 契约 fixture 路径、输入形状、逐字比较字段
  - `failureModes`: `fallback | disabled | refuse | degrade`
  - `protected`: 是否受保护核心及理由
- **替换选项**：自写实现必须提供同版本 contract；第三方适配器必须提供 contract 映射表。
- **影响面**：所有 78 模块的 manifest 与生成器；不改运行时行为，属于前置。
- **风险**：字段过多会变成第二套文档；只保留能驱动测试/UI/回退的字段。

### M-02 生产 adapter 容器与注入

- **目标**：`composition-root` 在生产启动时拿到真实 adapters，而不是只在脚本里注入。
- **设计**：
  - 新增 `src/app/production-adapters.mjs`，按模块 id 导出 `activate/deactivate/health/dispose`。
  - `application.mjs` 改为 `loadRuntimeComposition({sourceRoot, adapters: productionAdapters})`。
  - `productionAdapters` 只实现**已批准的真实替换**；未替换的模块继续走 baselineAdapter，不伪造实现。
  - 启动失败必须 fail-closed：compose error 时不建窗口，写诊断并退出，不显示“已接入”。
- **自写选项**：本仓实现 + 契约测试。
- **第三方选项**：本地钉版适配器包，经 `adapter-registry` 加载；不允许远程 import。
- **影响面**：启动顺序、窗口创建、所有 replacement 模块、错误报告。
- **风险**：生产注入会改变启动失败模式；必须先做“空 adapters 等价”回归，再接第一个真实模块。

### M-03 统一调用路由：消除静态旁路

- **目标**：模块的读/写调用都经过 composition 的 adapter 解析，而不是 `api.mjs` / `task_worker.mjs` 静态绑定。
- **设计**：
  - 新增 `invokeModule(moduleId, method, input)` 或 `dispatcher`，由 composition root 提供。
  - `task_worker` 通过 workerData 接收 dispatcher 描述/入口，不再直接 import 具体 domain。
  - 受保护核心（`mech-transactions` 等）保留直接调用白名单；不得把 protected 也塞进可替换 dispatcher。
  - 错误码统一：`MODULE_NOT_FOUND`、`MODULE_DETACHED`、`ADAPTER_MISSING`、`CONTRACT_VIOLATION`、`FALLBACK_USED`。
- **自写选项**：本仓 dispatcher + contract tests。
- **第三方选项**：无等价；第三方只能实现模块 adapter，不接管 dispatcher。
- **影响面**：119 通道、worker 调用、写路径、错误语义、trace。
- **风险**：这是最大改动面；必须按读域 → UI → 写域分批，不可一次切换全部。

### M-04 契约测试 harness 与 golden fixture

- **目标**：每个可替换模块有可重复的契约 fixture，替换实现与基线逐字/逐字段比较。
- **设计**：
  - `test/fixtures/modules/<module-id>/` 存输入与 golden 输出；禁止使用生产凭据/真实平台 runtime。
  - 测试三态：`equivalent`（同输出）、`degraded`（显式缺字段并声明）、`refused`（失败关闭）。
  - 写域 fixture 必须覆盖 `plan → apply → verify → revert` 与失败注入。
  - 测试入口支持单模块：`npm test -- test/module-contract-<id>.test.mjs`；不全量重跑。
- **自写选项**：fixture 由模块作者维护，评审时冻结。
- **第三方选项**：适配器必须提供 map 层，把第三方输出映射到 fixture 契约；不能直接比较第三方原始格式。
- **影响面**：测试目录、模块 manifest、替换启用判据、CI/发布门禁时长。
- **风险**：fixture 可能过度拟合基线；需至少一个反例/边界用例，避免“只证明 happy path”。

### M-05 模块货架 UI：拆卸/替换/重组可视化

- **目标**：用户能在管理台看清每个模块的 enabled/replacement/health/closure/write/影响面，并安全操作。
- **设计**：
  - 新增/扩展“模块货架”视图：按 kind 分组，显示 protected、依赖闭包、通道、写权限、health、最后证据。
  - 操作走 `plan`（`module-override`）→ 确认 → apply → verify；不直接改 `module-registry.json`。
  - 拆卸后统一空态“模块已拆卸”，并显示依赖被阻断的模块；替换后显示“替代实现 + 健康检查 + 回退”。
  - 状态消息使用 `role="status"` / `aria-live`，不能只用颜色；键盘可操作、焦点可见。
- **自写选项**：React + 现有 registry，本地 lazy loader。
- **第三方选项**：第三方 UI 组件只能构建期打入；模块联邦/远程加载因 CSP 不可行。
- **影响面**：12 视图/25 面板、导航、a11y、确认流程、审计。
- **风险**：写操作必须走事务；UI 不能成为绕过 plan/apply/verify 的旁路。

### M-06 影响预览与 override 计划

- **目标**：启用/拆卸前，机器算出影响面并让用户确认。
- **设计**：
  - 新增 `buildModuleOverridePlan({moduleId, enabled, replacement})`，返回 `architecture-manager-plan/v1`。
  - 计划包含：依赖闭包、被阻断模块、通道变化、写权限、数据格式、protected 依赖、运行时耦合、回退步骤。
  - apply 只写 `module-overrides.json` 并重建 registry；verify 重新生成并比对；失败回滚。
- **自写选项**：本仓 `module-overrides` 计划器。
- **第三方选项**：无等价。
- **影响面**：所有模块开关、注册表生成、UI、审计、回退。
- **风险**：闭包计算错误会误伤；以 `module-registry` 的 closure 为唯一来源，不另写公式。

### M-07 第三方适配器 SDK 与供应链钉版

- **目标**：第三方软件接入有统一形态，且可审计、可钉版、可拒绝。
- **设计**：
  - `ai-manager-adapter/v1`：`id`、`moduleId`、`version`、`entry`、`sha256`、`engines`、`permissions`、`profile`、`fixture`、`health`、`fallback`。
  - 适配器只能本地安装：`<platform>/runtime/adapters/<id>/<version>/` 或仓内 vendored 目录；不执行 `npm install` 于启动期。
  - 适配器必须声明 `remoteLoad:false`；不得读取未声明的 FS/网络/凭据。
  - 启用前跑 `checkAdapterPackage`：哈希、依赖、权限、fixture、protected 冲突。
- **自写选项**：本仓 adapter 与第三方适配器共用同一接口。
- **第三方选项**：钉版 npm 包/CLI/MCP；只允许本地、可哈希、可拒绝。
- **影响面**：软件域、外部适配面、打包、平台 runtime、供应链证据。
- **风险**：第三方适配器可能携带原生依赖/凭据需求；默认不启用，先在单模块/单平台试点。

### M-08 受保护核心守卫

- **目标**：4 个 protected 模块在任何路径下都不能被拆卸/替换，也不能通过依赖闭包绕过。
- **设计**：
  - manifest 增加 `protectedReason`、`protectedTests`。
  - `composition-root` 拒绝 `PROTECTED_CORE_DETACHED` / `PROTECTED_CORE_REPLACED`；计划器同样拒绝。
  - 依赖 protected 的模块如果被拆卸，protected 仍保持 active；不能通过“拆依赖”让核心失效。
  - 新增 `test/module-protected.test.mjs`，覆盖直接/间接/计划三条路径。
- **自写选项**：无；protected 不开放替换。
- **第三方选项**：无。
- **影响面**：启动、preload、事务内核、打包；默认拒绝。
- **风险**：误把可替换模块列入 protected 会降低能力；只保留 4 个既有核心。

### M-09 健康、回退与可观测

- **目标**：替换失败可被看见、可自动回退，而不是“页面还在但功能坏了”。
- **设计**：
  - `health()` 返回 `{ok, code, detail, checkedAt, evidence}`；health 失败自动 `deactivate` 替代实现并回退 baseline。
  - 记录 `activationLatencyMs`、`fallbackCount`、`lastErrorCode`、`adapterVersion`。
  - 与 trace 关联：每个模块操作产生 span，带 `moduleId/adapterId/fallbackUsed`；不记录正文/凭据。
  - 模块货架与审计只读显示健康/回退，不用绿色掩盖失败。
- **自写选项**：本仓 health + trace。
- **第三方选项**：第三方适配器必须实现 health；不可省略。
- **影响面**：UI/审计/trace、回退、发布门禁。
- **风险**：health 过严会导致频繁回退；按模块定义关键检查，不做全量深度探针。

### M-10 分批真实替换与状态证据

- **目标**：真实替换按“外部面 → 只读域 → UI 面板 → 写域”推进，每批只动 1 个模块。
- **设计**：
  - 每批：选择 1 个模块 → 写 adapter + fixture → 契约测试 → 单模块 smoke → 计划确认 → 启用 → 真机截图/健康 → 回退演练 → 更新 `module-replacement-status.json`。
  - 状态只允许 `contract-tested` / `pilot` / `real-replacement` / `protected`；`real-replacement` 必须有 adapter、fixture、health、回退、真机证据。
  - 74 个全量真实替换标记 `INFEASIBLE-WITHIN-BUDGET`，不做“一次性 74 个”。
- **自写选项**：优先。
- **第三方选项**：在单模块试点通过后再考虑；不因“外部有”而替换。
- **影响面**：状态台账、证据、发布门禁、维护成本。
- **风险**：状态先改、证据后补；禁止。只允许证据先行。

## 4. 七维影响面

任何替换/拆卸至少评估以下七面；后文用 `R0–R4` 评级。

| 维度 | 内容 | 评级要点 |
|---|---|---|
| C 契约与通道 | exports、channels、payload、错误码 | 改通道/错误语义 = R3+ |
| D 数据与证据 | 文件格式、审计链、哈希、迁移、fixture | 改格式/哈希 = R3+ |
| P 权限与安全 | 读写、fs/network/process/credential、consent | 触及写/凭据/进程 = R4 |
| X 组合与依赖 | closure、runtime coupling、startup/lazy、protected | 闭包大/含核心 = R3+ |
| U UI 与可达性 | 视图/面板、键盘/焦点/状态/对比度 | 只改 UI = R1–R2 |
| O 运行与可观测 | health、fallback、trace、日志、告警 | 缺 health/回退 = R2+ |
| R 发布与回滚 | schema 版本、打包、钉版、回退、证据 | 改打包/门禁 = R3+ |

评级：`R0` 无影响；`R1` UI-only；`R2` 只读/证据面；`R3` 写/数据/发布面；`R4` 安全核心/进程/凭据面。

## 5. 78 模块分组替换矩阵

> 逐模块的完整 78 行已有 `V-TABLE-v5-MODULE-MATRIX.md` / `.csv`。本表按组列出全部模块 ID，给出统一的自写/第三方选项与影响面；例外模块在 §6 单列。

| 组 | 模块 ID（全部） | 自写选项 | 第三方选项 | 影响面 | 推荐 |
|---|---|---|---|---|---|
| 领域（12） | `domain-onboarding`、`domain-platforms`、`domain-intake`、`domain-software`、`domain-resources`、`domain-certification`、`domain-git`、`domain-audit`、`domain-plans`、`domain-docs`、`domain-runs`、`domain-workspace` | 保持同契约，重写内部实现；写域必须保留 plan/apply/verify | 无等价外部软件；git/audit/software 有局部第三方选项（§6） | C3/D3/P3/X3/U2/O3/R3 | 只读域可试点；写域逐个人工批准 |
| 面板（25） | `panel-anchor`、`panel-audit`、`panel-body-intake-panel`、`panel-catalog`、`panel-clone`、`panel-cockpit`、`panel-documents`、`panel-git`、`panel-global-update`、`panel-governance`、`panel-inbox`、`panel-integration`、`panel-onboard`、`panel-plan-preview`、`panel-plancenter`、`panel-platform`、`panel-platform-resource-versions`、`panel-pulse`、`panel-releases`、`panel-resources`、`panel-runs`、`panel-run-timeline`、`panel-safety`、`panel-software`、`panel-stats` | 本地 lazy loader + 替代组件；不改通道 | 本地 UI 组件库，构建期打入；模块联邦不可行（CSP） | C1/D1/P1/X2/U3/O2/R2 | 优先；`panel-runs`/`panel-audit` 已有试点 |
| 视图（12） | `view-dashboard`、`view-resources`、`view-intake`、`view-platform`、`view-runs`、`view-governance`、`view-documents`、`view-audit`、`view-inbox`、`view-software`、`view-git`、`view-safety` | 改 `view-definitions.json` 组合与顺序；不改渲染器 | 无等价 | C1/D0/P0/X1/U3/O1/R1 | 配置驱动，优先 |
| 门禁（16） | `gate-audit-workspace`、`gate-build-management-bridge`、`gate-check-governance-drift`、`gate-check-mcp-binding`、`gate-check-runtime-drift`、`gate-collect-seed`、`gate-conform`、`gate-conform-proof`、`gate-export-governance-public`、`gate-generate-module-registry`、`gate-generate-preload`、`gate-release-gate`、`gate-release-gate-waiting`、`gate-release-proof`、`gate-verify`、`gate-verify-onboarding` | 保持现有脚本；只允许抽公共函数 | 无 CI/hook 政策；第三方 SCA/SBOM 只能作为可选步 | C2/D3/P2/X2/U0/O2/R3 | 保持共享判据，不替换 |
| 机制（6） | `mech-app`、`mech-core`、`mech-infrastructure`、`mech-transactions`、`packaging-config`、`schema-validation-dep` | `mech-app`/`mech-core` 可重写；其余 4 个中 3 个 protected | `schema-validation-dep` 保持 ajv；`mech-core` 外部 sha256 无必要 | C3/D3/P3/X3/U0/O2/R3 | 3 protected 不替换；ajv 不换 |
| 入口（3） | `entry-cli`、`entry-main`、`entry-preload` | main/cli 可重写；preload 不可替换 | 无等价；electron-trpc 会重写通道模型 | C3/D2/P4/X2/U0/O2/R3 | preload protected；main/cli 低优先 |
| 外部适配（3） | `defect-book-surface`、`docs-site-surface`、`mcp-recipe-surface` | JSON/自写 SSG/零依赖 stdio | SQLite / VitePress/Astro / MCP SDK | C2/D3/P2/X2/U1/O2/R3 | 默认保持；单项评估（§6） |
| 运行时（1） | `runtime-probes` | 部分探针 Node 化 | 保持 Python（平台 runtime） | C2/D2/P3/X2/U0/O1/R2 | 保持 Python，逐项评估 |

## 6. 例外模块与单项影响面

| 模块 | 自写实现 | 第三方接入 | 必须重验的影响面 | 推荐 |
|---|---|---|---|---|
| `domain-runs` | 读面 pilot 已有；写面需补 `runs:start` 的安全/取消/清理契约 | 无外部等价（数据专有） | C3（`runs:start` 契约）、D3（run-lock/state/evidence）、P4（进程/取消/路径）、X2（依赖 audit）、U3（运行面板）、O3（trace/health）、R3（状态证据） | 先补写面契约，再谈生产替换 |
| `panel-runs` | 已有 `runs-alt-panel` 试点；需覆盖台账 + 启动 + 差异 | 无 | C1、D2（同数据逐字）、U3（可达性/状态）、O2（health）、R2 | 低风险试点，优先 |
| `domain-git` | 保持 shell git 计划层；临时仓库 probe 不等于生产 | `isomorphic-git`（纯 JS；Windows 凭据/GPG/性能局限）或 `simple-git`（仍包 CLI） | C3（commit/push/备份计划）、D3（Git 历史/凭据）、P4（凭据/GPG）、X3（事务）、O2、R3 | 保持 shell git；第三方仅纸面选项 |
| `domain-audit` | 保持 JSONL + 封条核对 | `SQLite/sql.js`（查询强；引依赖、迁移成本） | C3（events schema）、D4（哈希链/checkpoint）、P2、X3（全写路径）、O3、R3 | 保持自写；不因查询方便换存储 |
| `domain-software` | 简化直读配方；保持 `software-call` 八步链 | MCP 直连/网关（方向已登记；需 consent/隔离） | C3（配方能力）、D3（快照/健康）、P4（本地进程/凭据）、X3、O3、R3 | 先补 G-04 隔离，再谈替换 |
| `mcp-recipe-surface` | 保持自包含 stdio（零依赖硬优点） | `@modelcontextprotocol/sdk`（钉版；安装需 npm 依赖） | C2（工具面）、D2（协议版本）、P2（stdio 权限）、R3（配方依赖） | 保持零依赖；SDK 仅候选 |
| `docs-site-surface` | 自写 SSG（不推荐，C1–C11 重写） | VitePress/Astro（门禁重写） | C2、D3（源锁/白名单）、P1、R3（双档发布） | 保持 Docusaurus；只改信息架构 |
| `defect-book-surface` | 保持 JSON + check.py | SQLite（治理判据重写） | C2、D3（缺陷行/闭合范围）、P1、R2 | 保持 JSON |
| `schema-validation-dep` | 自写校验器（不推荐） | 保持 ajv；fast-uri 已修 | C3（全契约）、D2、P1、R3（依赖钉版） | 保持 ajv |
| `entry-preload` | 仅研究；不替换 | 不开放默认接入 | 119 通道、contextIsolation、sandbox | **protected** |
| `mech-infrastructure` | 仅研究；不替换 | 无等价 | 恢复语义、进程/任务边界 | **protected** |
| `mech-transactions` | 仅研究；不替换 | 无等价 | 全部写路径、审计/回滚 | **protected** |
| `packaging-config` | 仅研究；不替换 | Tauri 整体重写不可行；electron-forge 收益低 | 双包、签名、seed | **protected** |

## 7. 替换选项判定规则

| 情形 | 自写 | 第三方 | 判定 |
|---|---|---|---|
| 纯 UI 面板/视图 | 推荐 | 本地组件库可用，构建期打入 | 先做，R1–R2 |
| 只读领域/证据面 | 可用 | 本地库可用，需同 fixture | 中风险，需 golden 对比 |
| 写领域/事务/凭据 | 仅在本仓内重写，必须保留事务语义 | 只允许本地钉版适配器；不得接管事务内核 | 高风险，逐模块批准 |
| 数据格式/审计链 | 优先保持 | 换存储需迁移 + 哈希重算 + 回滚 | 默认不换 |
| 进程/本机执行 | 保持受控执行器 | 必须补 OS 隔离/consent/egress | 先修 G-01～G-04 |
| 受保护核心 | 不允许 | 不允许 | 只验收拒绝 |
| 无等价/无收益 | 保持 | 不引入 | 不做 |

## 8. 建议落地顺序

1. **先契约后接线**：M-01 → M-04 → M-02/M-03（先空 adapters 等价，再单模块）。
2. **先 UI 后写域**：M-05/M-06 先让拆卸/替换可见、可计划；再接只读 domain，最后写域。
3. **先自写后第三方**：M-07 的第三方适配器只在自写 pilot 稳定后启用；不拿第三方接管核心。
4. **先单模块后批量**：M-10 每批 1 个模块；74 个全量真实替换标记 `INFEASIBLE-WITHIN-BUDGET`。
5. **先保护后扩展**：M-08 在任何生产替换前完成；protected 的拒绝测试是发布门禁。

## 9. 本轮边界

- 本文是设计稿，不是 P 表；具体 P 步、依赖、工期、验收和风险在任务 4 中给出。
- 未修改代码、配置、共享仓或平台 runtime；未执行测试或真实 run。
- 现有 78 行逐模块矩阵仍以 `V-TABLE-v5-MODULE-MATRIX.md` 为准；本文新增“七维影响面 + 分组替换选项 + 例外模块”设计层。
