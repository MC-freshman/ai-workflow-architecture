# 更新版 P 表（P-TABLE-v6）

- 日期：2026-11-16（Asia/Shanghai）
- 基线：`<workspace-root>`，HEAD `0f89eaca`；管理台 `architecture-manager` 0.9.1；共享 `wf-runner 0.13.1 / runtime-contracts 1.6.0 / repo-lint 0.7.0`。
- 输入：`GAP-ANALYSIS-v6.md`（16 项差距）与 `MODULAR-OPT-v6.md`（M-01～M-10）。
- 定位：经多轮可行性校验后的**有序执行计划**。每个 P 为 2–3 小时、含 2–4 个子块，每个子块结束可安全停手。
- 边界：不新增一级目录；不改已发布版本字节；不切共享 `current`；不远程加载代码；不把 74 个契约候选写成 74 个生产替换；不执行 V9 全局删除、V10 登录/UAC、V11 自动更新。

## 1. 目标与不变量

### 1.1 本轮目标

1. **先修真实执行面**：`runs:start` 与本地软件调用必须可同意、可取消、可清理、可边界校验。
2. **把模块化从契约候选推进到生产接线**：完成契约 v2、生产 adapter 容器、受保护核心守卫和 1 个真实路由试点。
3. **让证据可信**：修 UI 状态语义、trace 因果、MCP 审计字段、V 表新旧混写。
4. **最小量收口**：所有机器可判项并入既有 `npm test` / `npm run conform`；最终 V 表与 Git 四读数可回读。

### 1.2 不变量

- `module-registry.json`、`module-contracts.json`、`preload.cjs`、`platform_defaults.mjs` 均为生成物，只能由脚本重生成。
- `module-overrides.json` 是唯一开关；默认 `{}`；写域替换必须走 plan/apply/verify/revert。
- 受保护核心：`entry-preload`、`mech-infrastructure`、`mech-transactions`、`packaging-config` 不可拆卸/替换。
- 第三方适配器只能本地钉版接入；CSP `connect-src 'none'` 不变；不引入远程模块联邦。
- 未完成项必须保留 `INFEASIBLE-*` / `BLOCKED-*` / `RETAIN-BY-POLICY` / `EXCLUDED`，不得用绿行替代。

## 2. P 表总览

| 编号 | 目标 | 现状差距 | 优先级 | 依赖 | 预计 | 可行性 | 主要风险 |
|---|---|---|---|---|---|---|---|
| P1 | 基线、回滚点与 V 表纠偏 | V5/V3/V7 新旧结论混写；V 表与盘上事实不一致 | P0 | 无 | 2h | 高 | 误把旧证据当现行 |
| P2 | 执行输入、确认与信任边界 | 单击即执行；路径/环境/协议/runId 校验不足 | P0 | P1 | 2.5h | 高 | 误伤合法平台配置 |
| P3 | 取消、超时、停止与清理 | 取消链路断开；stop 失败可报成功；prompt 不清理 | P0 | P2 | 2.5h | 高 | 进程树/Windows 清理复杂 |
| P4 | UI 危险写操作与状态语义 | 只读标题下藏真实写入；失败统一“未执行” | P0 | P3 | 2.5h | 高 | 文案/状态/可达性回归 |
| P5 | 本地软件调用的可用安全子集 | 网关继承环境、无 OS 沙箱；profile 是协作边界 | P1 | P1 | 2h | 条件性 | 完整容器隔离不在本轮 |
| P6 | 模块契约 v2、生产容器、protected 守卫 | 契约是散文；生产不注入 adapters；核心保护需机判 | P1 | P1 | 2.5h | 中高 | 生成物/契约回归 |
| P7 | 单模块真实路由与影响面试点 | 静态旁路；74 个只有契约候选 | P1 | P6、P2 | 2.5h | 中高 | 只做 1 读域 + 1 UI，不做全量 |
| P8 | 可观测、最终 V 表与 Git 收口 | trace 无父子；MCP 字段不足；文档需定稿 | P1 | P2–P7 | 2.5h | 中高 | 全量回归/权威 digest 需用户终端 |

**总预计**：约 19 小时；不是一次连续执行，每个 P 的每个子块都可停手。  
**依赖图**：`P1 → P2 → P3 → P4`；`P1 → P5`；`P1 → P6 → P7`；`P8` 依赖全部。

## 3. 逐项实施内容

### P1 — 基线、回滚点与 V 表纠偏

- **目标**：固定当前事实基线，清掉 V5/V3/V7 文档中的旧结论，使后续执行有可信起点。
- **现状差距**：G-15；`V-TABLE-v5.md:121/156` 仍写“没有 runs:start”，与 `register-operations.mjs:209-211` 冲突；V9/V10 状态混用；HTML 与 MD 的 `domain-runs` 通道数不一致。
- **优先级**：P0。**依赖**：无。
- **分步**：
  - 1a（40min）只读回读 `git status`、HEAD、远端、共享 current、模块/通道计数；列出在途改动排除项（`qoder/bridge/client-adapter.json`、`zcode/bridge/software-gateway-config.json`、`software/PacketTracer 8.0/`）。**停手点：基线 JSON 落盘。**
  - 1b（50min）修订 V5 文档：V7 统一 `DONE-REAL-STAGE`，V3 统一 `DONE-PILOT`（74 contract-tested / 3 pilot / 0 real），V9/V10 统一登记状态；修正 V7 时间读数（239210ms / 271681ms）。**停手点：文档一致性复核。**
  - 1c（30min）重生成 V 表 HTML/矩阵/检查记录，标出哪些是历史证据、哪些是当前执行入口；写本 P 表。**停手点：回滚点与文档可回读。**
- **验收标准**：不再存在“没有 runs:start”的现行段落；V9/V10 状态一致；矩阵与 HTML 的通道数一致；基线 JSON 含 HEAD、共享 current、在途排除项；不修改业务代码。
- **可行性与风险**：高可行，纯文档/只读。风险是把历史 conform digest 当当前读数；所有 digest 必须带证据路径与日期。

### P2 — 执行输入、确认与信任边界

- **目标**：任何 `runs:start` 都必须有明确确认、固定版本、合法路径和最小环境。
- **现状差距**：G-01/G-03；`runs.jsx` 无确认；`execute.mjs:21-35` 只做存在性检查；`:51-53` 继承完整环境；`:46` runId 秒级；`:98-105` fallback 拼错；`:121-123` 路径检查是死代码。
- **优先级**：P0。**依赖**：P1。
- **分步**：
  - 2a（50min）定义 `architecture-manager-start-run/v2` 输入契约：`platformId`、`target{mode:'workflow',id,version}`、`parameters`、`confirmation{confirmed:true, acknowledgedWrite:true, acknowledgedSingleStage:true}`；版本必填且为精确 semver；`stopAfterFirstStage` 删除或明确只支持 true。**停手点：契约与负例清单。**
  - 2b（60min）实现信任边界：workspace/platform realpath；bridge.platform 一致；`runner.enabled===true`；python 限平台 runtime，release 限共享 `tool/wf-runner/versions/<semver>`，config 限本平台 bridge；`runsRoot` 限平台 runtime/runs；runId 用 UUID，已存在 runRoot 拒绝；stageId 禁止分隔符/越界。**停手点：路径/身份负例通过。**
  - 2c（40min）协议与环境：校验 response 的 schemaVersion/kind/requestId/operation/runId；runner 子进程用环境白名单（PATH/SystemRoot/TEMP 等，不带 API key/token）；去掉原始 stdout/stderr 回传，只保留安全摘要。**停手点：协议错位/敏感环境负例通过。**
- **验收标准**：缺确认/版本/路径越界/协议错位/敏感环境/已有 runId 全部失败关闭；合法七平台配置不被误伤；不写共享仓；`npm test` 中新增用例全绿。
- **可行性与风险**：高可行。风险是路径校验过严导致现有平台不可用；先用真实七平台 bridge 做只读校验，再启用写入。

### P3 — 取消、超时、停止与清理

- **目标**：取消能到子进程，失败一定 best-effort stop，只有真实 stopped 才报成功。
- **现状差距**：G-02；`execute.mjs:125-137` 的 `signal` 从未赋值；`task_worker.mjs:23-30` 未给 `startRun` 注入取消；`:16-18` 可能误停 onboarding；`execute.mjs:171-198` 忽略 stop 失败。
- **优先级**：P0。**依赖**：P2。
- **分步**：
  - 3a（50min）worker 接线：给 `startRun` 传 `{onProgress,registerCancel}`；从 startRun 的通用 cancelLegacy 中移除 `cancelOnboarding`；保留错误 `name/code`，取消统一 `TASK_CANCELLED`。**停手点：worker 单测绿。**
  - 3b（60min）执行器改用 `runOwnedProcess`/`job_controller.py`，Windows 使用 Job Object；prepare/next/execute 共享整体 deadline；取消/超时返回明确错误；stop 使用独立清理上下文。**停手点：超时/取消/进程树用例绿。**
  - 3c（40min）统一结果：`stageDispatched`、`stageExecuted`、`stopped`、`cleanupError`、`runId/runRoot`、`lockSha256`；prompt/非 script、执行非零、协议异常、超时、取消全部进入 finally stop；stop 失败时 `ok:false`。**停手点：结果矩阵与负例绿。**
- **验收标准**：`ok:true` 当且仅当 `exitCode===0 && processTreeEnded===true && stop.ok && finalState.status==='stopped'`；prompt 阶段拒绝且 stop 有证据；取消不会触发 onboarding 取消；不再把部分失败写成“未执行”。
- **可行性与风险**：高可行但 Windows 进程树复杂；复用已有 `job_controller.py`，不新造回收机制；真实 runner 集成测试放在 P8，不在本步伪造。

### P4 — UI 危险写操作与状态语义

- **目标**：只读台账与真实写入分离，执行前看清影响，执行后看清真实状态。
- **现状差距**：G-05/G-11；`runs.jsx:98` 只读标题与 `:103` 写入按钮并存；无确认；`:110` 失败统一“未执行”；成功不检查 stopped；workspace 切换未使旧请求失效。
- **优先级**：P0。**依赖**：P3。
- **分步**：
  - 4a（50min）UI 分层：保留只读台账；新增独立“危险写操作”卡片，显示平台、workflow、版本、runner、隔离档位、写入位置、只执行首 script stage；点击后弹出确认，确认内容与 P2 契约一致。**停手点：确认流程可用。**
  - 4b（50min）状态呈现：`已准备/已领取/已执行/已停止/清理失败/已取消` 分态显示；任何 prepare 后都允许刷新台账；失败显示是否已写入、是否已停止；状态用 `role="status"`/`aria-live`，不只靠颜色。**停手点：状态矩阵通过。**
  - 4c（50min）可达性与竞态：workspace 切换时重置启动状态并使旧 promise 失效；表单可键盘操作、焦点可见；明/暗主题截图；运行 `build:ui` 与针对性 a11y 检查。**停手点：截图与核对表落盘。**
- **验收标准**：不存在“只读面板里直接写”的文案矛盾；无确认不能执行；失败不显示“未执行”假状态；成功必须含 stopped；键盘/焦点/状态消息通过；`build:ui` exit 0。
- **可行性与风险**：高可行；风险是 UI 改动影响 V8 既有判据，新增执行面单独复核，不重写全部视图。

### P5 — 本地软件调用的可用安全子集

- **目标**：在不引入容器基础设施的前提下，先把网关子进程的环境、工作目录和审计边界收紧；完整 OS 隔离单独立项。
- **现状差距**：G-04；`_gateway/versions/1.0.1/gateway.py:119-140` 直接 `subprocess.run`，默认继承环境；`manifest.json:28-34` 只有平台内锁；`_connector 1.0.8` 的 attestation 是 snapshot-only。
- **优先级**：P1。**依赖**：P1。
- **分步**：
  - 5a（40min）只读盘点 `_gateway`/`_connector` 的子进程入口、环境、工作目录、网络/文件系统声明；列出“协作式边界”和“真正强制”两栏。**停手点：差距表。**
  - 5b（50min）如需修共享网关，只能新发 `_gateway` 版本（不改 1.0.1 字节）：子进程环境白名单、显式 cwd、超时、stderr/stdout 上限、调用审计字段；`SHA256SUMS`/`SOURCE.json` 重算。**停手点：候选版本与负例。**
  - 5c（30min）明确边界：profile 的 `hosts/pathRoots/ports` 仍是协作式限制；没有容器/独立账户时不得写“已 OS 隔离”；共享 `current` 不切，平台采纳另立 P 表。**停手点：限制说明与证据。**
- **验收标准**：子进程不继承主机敏感环境；超时/输出上限可测；审计含 softwareId/version/capability/runId；未声明 OS 沙箱；已发布 1.0.1 字节不变。
- **可行性与风险**：**条件性可行**。环境/超时/审计可行；完整容器/网络强制标记 `CONDITIONAL-REQUIRES-CONTAINER`，不在本 P 宣称完成。共享版本发布需授权，未授权则只交付候选与测试。

### P6 — 模块契约 v2、生产容器、protected 守卫

- **目标**：让模块替换具备机器可判契约、生产注入点和不可绕过的核心保护。
- **现状差距**：G-06；`replacementContract` 是散文；`application.mjs:35` 无 adapters；`baselineAdapter()` 永远健康；4 个 protected 需直接/间接/计划三路径拒绝。
- **优先级**：P1。**依赖**：P1。
- **分步**：
  - 6a（60min）新增 `ai-manager-module-contract/v2` 字段：`contractVersion/lifecycle/provides/requires/dataOwnership/permissions/fixture/failureModes/protected`；保留 v1 读法，生成器只输出 v2 增量；不改运行时行为。**停手点：schema/生成器/负例绿。**
  - 6b（50min）新增 `production-adapters.mjs` 与 `application.mjs` 注入；默认 adapters 为空，先证明与 baseline 等价；缺 adapter/health 失败时 fail-closed，不建“半替换”窗口。**停手点：空注入回归绿。**
  - 6c（40min）protected 守卫：manifest `protectedReason/protectedTests`；composition、计划器、依赖闭包三处拒绝；新增 `test/module-protected.test.mjs`。**停手点：4 核心三路径拒绝。**
- **验收标准**：78 模块 manifest 可生成且 v2 字段完整；空 adapters 与基线行为一致；4 protected 的直接/间接/计划替换全部拒绝；`module-registry --check`、`module-contracts`、`module-boundaries` 全绿。
- **可行性与风险**：中高可行。风险是 manifest 字段膨胀和生成物漂移；只保留能驱动测试/UI/回退的字段，不改共享仓。

### P7 — 单模块真实路由与影响面试点

- **目标**：证明生产替换不是纸面：1 个只读 domain 经统一路由，1 个 UI 面板可替换，影响面可预览。
- **现状差距**：G-06；`command-api.mjs:48`、`task_worker.mjs:11-12` 静态调用；74/74 只是契约候选；现有 pilot 未覆盖生产写面。
- **优先级**：P1。**依赖**：P6、P2。
- **分步**：
  - 7a（60min）统一 dispatcher：为 **1 个只读 domain**（优先 `domain-resources`，避免 `domain-runs` 的写面）接入 composition 路由；其余 domain 保持原实现；错误码 `MODULE_DETACHED/ADAPTER_MISSING/CONTRACT_VIOLATION/FALLBACK_USED`。**停手点：同 fixture 输出一致。**
  - 7b（50min）1 个 UI 面板（`panel-runs` 或 `panel-audit`）真实替换：本地 loader、同数据渲染、health、回退；模块货架只读显示 enabled/replacement/closure/write/health；如需写 override，新增 `plan:module-override` 并同步 operations/preload/registry。**停手点：真机截图 + 回退。**
  - 7c（40min）影响预览与状态：`buildModuleOverridePlan` 返回闭包/通道/写权限/数据/protected/回退；`module-replacement-status.json` 只在有证据后把该模块从 contract-tested 改为 real-replacement；其余仍候选。**停手点：状态与证据一致。**
- **验收标准**：1 个只读 domain 真实路由 + 1 个 UI 面板真实替换；同 fixture 逐字一致；缺 adapter/health 失败回退 baseline；protected 不受影响；不得写“74 个已真实替换”；默认 overrides 演示后还原 `{}`。
- **可行性与风险**：中高可行。范围严格限 1 读域 + 1 UI；写域和全量 74 不在本步。新增通道时必须同步生成物与边界测试。

### P8 — 可观测、最终 V 表与 Git 收口

- **目标**：证据能回答“谁、何时、哪个模块/server、结果如何”，并最终形成可入库 V 表。
- **现状差距**：G-07/G-08/G-15；trace 只有 root spans；MCP 缺 session/tool/schema 字段；V 表需按本轮真实结果重写。
- **优先级**：P1。**依赖**：P2–P7。
- **分步**：
  - 8a（50min）trace/审计：传播 Span Context，补 `parentSpanId`；MCP/软件调用记录 timestamp、platform、runId、sessionId、serverId/version、tool/capability、schemaVersion、resultCode；只记摘要，不记正文/凭据；health/fallback 入 trace。**停手点：结构化字段与断链负例。**
  - 8b（50min）最终 V 表：重写 `V-TABLE-v6.md`，附 P 表状态、不可行标记、R1–R4 复审、78 模块矩阵、真实证据路径；明确 V3 只到试点、V7 只到首 script stage、V9/V10/V11 边界。**停手点：文档与盘上事实一致。**
  - 8c（50min）回归与收口：`npm test`、`npm run conform`、`release-gate`；真实 runner 只读集成只跑 1 个已批准 script stage；Git 四读数（HEAD、白名单 status、远端一致、入库早于破坏）；会话内 digest 不冒充用户终端权威读数。**停手点：证据可回读。**
- **验收标准**：trace 至少 1 个真实父子链；MCP/软件调用字段齐全且脱敏；V 表无新旧混写；全量测试 0 fail；conform 五段全绿；四读数齐备；未提交项明确列出。
- **可行性与风险**：中高可行。风险是环境敏感测试与真实 run 时长；失败必须保留现场，不用旧 digest 覆盖。推送与权威 digest 以用户终端/授权为准。

## 4. 不可行/阻断项标记

| 标记 | 对象 | 原因 | 本表处置 |
|---|---|---|---|
| `INFEASIBLE-WITHIN-BUDGET` | V3 全量 74 个生产真实替换 | 74 个模块逐个实现/回归需几十个 P 步 | P7 只做 1 读域 + 1 UI；全量另立分批 P 表 |
| `BLOCKED-MODEL-HOST` | V7 整条 workflow 多阶段、prompt 执行 | prompt 归 host，需要真实模型/会话，不是管理台可代办 | 仍只执行首 script stage 后 stop |
| `CONDITIONAL-REQUIRES-CONTAINER` | 第三方软件本体的完整 OS/网络隔离 | 需要容器/独立账户/egress proxy；当前未声明 | P5 只做环境/cwd/超时/审计，不写“已 OS 隔离” |
| `OUT-OF-SCOPE-BY-BP4` | 跨平台互斥/中立仲裁层 | BP-4 已撤销跨平台仲裁要求 | 不复活；同项目双开仍可能互相覆盖 |
| `RETAIN-BY-POLICY` | V9 全局 prune、唯一 restore-drill 删除 | BP-7 不可重建件保留；删除需政策例外 | 保持登记，不删除 |
| `BLOCKED-AUTH` | V10 原生/业务补证 | 需逐平台登录/UAC/GUI/真实模型调用 | 只读回读，不代办 |
| `EXCLUDED` | V11 自动更新 | 无受信签名/更新源/元数据 | 不交付自动安装 |
| `INFEASIBLE-BY-CSP` | 远程模块联邦/远程加载 | `connect-src 'none'`；本地只读是安全边界 | 只允许本地钉版适配器 |
| `INFEASIBLE-BY-READONLY` | 修改 nmap 1.0.1 等已发布字节 | 已发布版本只读 | 只能发新版本，不能改旧版 |
| `DEFERRED-SEPARATE-P-TABLE` | `repo-lint 0.8.0` 抬共享 current | 需共享发布 + 七平台 scannerRelease 配对 | 不在本表，另立 V5-A2 |

## 5. 多轮可行性校验

### R1：技术可行性

| 检查 | 结果 | 修订 |
|---|---|---|
| `runOwnedProcess`/`job_controller.py` 已具备 Windows Job Object、超时、取消 | 可复用；P3 不新造回收器 | 通过 |
| 现有 `composition-root` 已支持 adapter map、activate/health/dispose、依赖闭包 | 可扩展；但生产未注入 | P6 先空 adapters 等价，再接真实模块 |
| UI 已有本地 lazy loader、Suspense、统一空态 | 可复用 | P4/P7 不重写视图框架 |
| 模块 manifest 当前为 v1、contract 为散文 | 可演进 | P6 升 v2，保留 v1 读法 |
| 真实 runner 单次 script stage 已有证据 | 可复用作集成基准 | P8 只跑 1 个已批准 stage，不扩到多阶段 |
| 全量 74 真实替换 | 不现实 | 标记 `INFEASIBLE-WITHIN-BUDGET` |

### R2：契约与边界

| 检查 | 结果 | 修订 |
|---|---|---|
| 已发布版本只读 | 任何 `_gateway` 修复必须新版本目录 | P5 明确候选版本与零改旧版 |
| 共享 current 与平台 scannerRelease 配对 | 不能单独抬 repo-lint | V5-A2 移出本表 |
| 受保护核心不可替换 | 不能只靠 composition 一处判断 | P6 增设计划器/依赖闭包守卫 |
| 写操作必须 plan/apply/verify | `runs:start` 属业务执行命令，不是配置事务 | P2/P3 用确认 + run-lock + stop 证据，不伪称 plan 事务 |
| 远程加载被 CSP 禁止 | 第三方模块只能本地钉版 | P7/M-07 不做模块联邦 |
| 审计不能记凭据/正文 | 字段只保留标识/版本/结果码 | P8 脱敏与字段上限 |

### R3：授权与环境

| 检查 | 结果 | 修订 |
|---|---|---|
| 本地执行真实写入 | 需用户明确确认 | P2/P4 确认与影响展示 |
| 共享 `_gateway` 新版发布 | 需共享仓授权 | 未授权则只交候选，不切 current |
| 真实模型/登录/UAC | 助手不可代办 | V10 保持 `BLOCKED-AUTH` |
| 破坏性清理 | 需逐项授权与恢复演练 | V9 保持 `RETAIN-BY-POLICY` |
| 容器/网络强制隔离 | 当前无基础设施 | P5 降级为可用子集并标条件 |
| 全量 conform/权威 digest | 需用户终端 | P8 明确不以会话内指纹冒充权威 |

### R4：收敛复审

1. **P0 先于模块化**：执行安全未修前，不扩大真实替换面。
2. **模块化只到可证明的试点**：P6/P7 只承诺 1 读域 + 1 UI；全量 74 不在本轮。
3. **隔离不夸大**：P5 只承诺环境/cwd/超时/审计；完整 OS 隔离另立条件项。
4. **证据与文档同批收口**：P8 同时修 trace 字段、V 表、conform、Git 四读数，不留下“代码完成但文档仍旧”。
5. **不再追加判据**：P1–P8 的验收已在本版写定；执行期新发现非阻断缺陷只登记，另立修复 P 表。

## 6. 修订记录

| 议题 | 原方案/旧结论 | 修订后 | 理由 |
|---|---|---|---|
| V7 真实执行 | 旧文档曾写“没有 runs:start / INFEASIBLE” | 统一为 `DONE-REAL-STAGE`，但先补 P2/P3 安全语义 | 盘上已有真实首 stage，但取消/停止不足 |
| V3 全量替换 | “74 个模块可独立替换” | 74 个契约候选 + 3 pilot + P7 的 1 读域/1 UI 真实试点 | 预算与生产接线现实 |
| 软件 OS 隔离 | “软件面有 profile 即有边界” | 改为协作式边界；P5 只做可落地子集 | 无容器/独立账户时不能宣称 OS 隔离 |
| 模块 override UI | 早期只读预览 | P7 允许单模块真实替换，写 override 走计划 | 防止 UI 绕过事务 |
| trace 关联 | 同 traceId 即关联 | P8 补 parentSpanId/Span Context | 仅 traceId 不能证明因果 |
| V5 边界 | “唯一保留是共享 current 未切” | 改为“发布采纳方面的保留边界”；另记 runtimeStatus=not-validated | 避免过满声明 |
| 备份/原生/更新 | 曾出现可收口倾向 | 保持 RETAIN/BLOCKED/EXCLUDED | 政策与授权未变 |
| V 表文档 | 新旧表述混写 | P1/P8 两次一致性校验 | 最终交付必须可审计 |

## 7. 总体验收口径

只有同时满足以下条件，才允许把本轮标为“P 表已执行”：

1. P1–P8 的预定判据逐项有证据；未执行项保留阻断标记。
2. `npm test` 与 `npm run conform` 全绿；失败现场保留；digest 带证据路径与源快照。
3. 真实执行只发生在已确认的平台/版本/首 script stage；prompt/多阶段不冒称完成。
4. 模块状态与证据一致：contract-tested / pilot / real-replacement / protected 不混用。
5. 最终 `V-TABLE-v6.md`、矩阵、R1–R4、不可行标记与 Git 四读数可回读。
6. 不改已发布字节、不切共享 current、不新增一级目录、不删除未授权备份、不代做登录/UAC。

## 8. 本表边界

- 本表是计划与复审结论，不代表已执行；执行结果必须在任务 5 的 V 表中逐项回写。
- 当前工作区的在途改动继续保留；提交时只点名本轮目标，不夹带 `qoder/bridge/client-adapter.json`、`zcode/bridge/software-gateway-config.json`、`software/PacketTracer 8.0/`。
- 任何新增授权、容器基础设施、共享仓发布或跨平台演练都另立 P 表，不在执行期顺手扩范围。
