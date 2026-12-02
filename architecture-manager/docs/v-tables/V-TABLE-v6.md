# V-TABLE-v6（2026-11-16 执行定稿）

- 日期：2026-11-16（Asia/Shanghai）
- 执行对象：`P-TABLE-v6.md` 的 P1–P8；执行范围以该表预先写明的判据为准。
- 基线：执行前 HEAD `0f89eaca`；管理台 `architecture-manager 0.9.1`；共享 `wf-runner 0.13.1 / runtime-contracts 1.6.0 / repo-lint 0.7.0`。
- 结论：P2/P3/P6 已完成；P1/P4/P7/P8 完成核心判据但保留明确边界；P5 未执行（共享 `_gateway` 发布未授权）；V9/V10/V11 保持原登记。
- 本轮不宣布：74 个整模块真实替换、整条 workflow 多阶段、完整 OS 隔离、跨平台互斥、V10 原生/业务验证。

## 1. 执行结果总表

| P | 状态 | 关键读数 | 边界 |
|---|---|---|---|
| P1 基线/回滚/V 表纠偏 | `DONE-CORE` | V5 关键旧段落已改正；V6 成为现行入口；HEAD/共享 current 已回读 | V5 HTML/旧台账保留历史形态，最终以 V6 为准 |
| P2 执行输入/确认/边界 | `DONE` | 新 `architecture-manager-start-run/v2`；确认绑定、realpath、最小环境、协议校验、UUID runId | 表单当前只适配 `repo-lint` 参数 |
| P3 取消/超时/清理 | `DONE` | `runOwnedProcess`/Job Object；prompt/非零/取消/stop 失败均 best-effort stop | Windows 进程树由 Job Object 管理，macOS/Linux 未在本轮实测 |
| P4 UI 危险写操作 | `DONE-CODE/BUILD/SMOKE` | `build:ui` 93 modules；生产 Electron 12 视图 smoke 通过；截图 368,523 bytes | 未做完整 WCAG/屏幕阅读器认证；runs 面板专项截图未单独出证 |
| P5 软件调用安全子集 | `NOT-EXECUTED-SHARED-RELEASE` | 仅完成差距与边界设计；未改 `_gateway 1.0.1` | 新版本发布/平台采纳需单独授权；完整容器隔离 `CONDITIONAL-REQUIRES-CONTAINER` |
| P6 契约 v2/生产容器/protected | `DONE` | 78 manifest 含 v2 字段；`productionAdapters` 注入；4 protected 直接/间接/计划拒绝 | 生产 overrides 仍为空；不代表整模块替换 |
| P7 单模块真实路由 | `DONE-PILOT` | `domain-resources.readRegistryBaseline` 经真实 adapter 与 baseline 逐字节一致；4 pilot / 0 real | 只有 1 个只读操作；UI 真实替换沿用既有 pilot，未新增生产启用 |
| P8 可观测/最终 V 表/Git | `DONE-EVIDENCE` | 真实 qoder-cn run 成功 + 3 spans 同 trace；conform 五段全绿；V6 成稿 | trace 仍 3 个 root span（parent=null）；MCP 进程级字段/因果传播未完成；Git 提交待收口 |

## 2. 真实执行证据

### 2.1 qoder-cn 真实 run

| 项 | 读数 |
|---|---|
| runId | `v6-trace-1794799742329` |
| 平台 | `qoder-cn` |
| workflow | `repo-lint@0.7.0`，stage `inspect`（script） |
| run-lock | `ai-run-lock/v1.2`；`execPath=kernel-sandbox`；`rigor=balanced`；`resources=12` |
| state | `status=stopped`、`stateRevision=5`、`stopRequested=true` |
| process | `exitCode=0`、`processTreeEnded=true`、`elapsedMilliseconds=291832`、`landlockAbi=3` |
| trace | `PHASE4` 风格的 3 spans：`plan:defect-book-edit` / `runs:start` / `gate:cockpit`；同一 traceId，statuses `ok/ok/ok`；`parentSpanIds=[null,null,null]` |
| run span | `runId=v6-trace-1794799742329`、`stageId=inspect`、`stageStatus=executed`、`stageExecuted=true`、`stopped=true`、`writePerformed=true` |
| 证据 | `qoder-cn/runtime/maintenance/20261116-v6/trace/v6-trace.json`、`.../traces-v6-final/spans.jsonl`；run 目录 `qoder-cn/runtime/runs/v6-trace-1794799742329` |

失败路径也已实测：前三次真实 run 在 qoder-cn 密封环境 `HASH_MISMATCH`（清单含 108 个已不存在的 `__pycache__` 条目）时，执行器返回 `ok:false`、`stageStatus=failed`、`writePerformed=true`、`stopped=true`，没有把失败写成成功。随后仅清理清单中的 108 个缓存条目（备份 `inbox/backup/qoder-cn/manifest-backup-20261116/script-environment.before.json`；清单 317→209 文件；before `BA8DF13F…`、after `90B39A89…`），未删除源码/本体，重跑成功。

### 2.2 UI/构建

- `npm run build:ui`：exit 0，93 modules transformed；`dist/assets/runs-BxOZebvM.js` 12.35 kB。
- `MANAGER_ELECTRON_SMOKE=1 node --test test/electron-smoke.test.mjs`：1/1 pass，12 视图渲染，30,905 ms。
- 截图：`qoder-cn/runtime/maintenance/20261116-v6/trace/ui-smoke.png`（368,523 bytes）。
- 未把“12 视图 smoke”写成完整 WCAG 或屏幕阅读器认证。

### 2.3 门禁

- `npm test`：**628 tests / 623 pass / 0 fail / 5 skipped / 0 cancelled**，退出码 0。
- `npm run conform -- --out .../conform-v6`：五段全绿，`sourceStable=true`，digest `298ca5a83d78882489aefb9f302d1f5d02bebfeff7c73b4fa6c31742ad5928a0`，证据 `qoder-cn/runtime/maintenance/20261116-v6/conform-v6/conform.json`。
- 说明：该 digest 是本次执行环境读数；按项目口径，用户终端复跑登记才作为最终权威 digest。

## 3. V 表最终状态

| 编号 | 目标 | 状态 | 判定依据 | 边界 |
|---|---|---|---|---|
| V1 | 依赖与供应链审计 | `DONE` | fast-uri 生产命中 0；D-178 closed | 不持续宣称无新漏洞 |
| V2 | 78 manifest/依赖图 | `DONE` | 78 modules / 83 DAG edges / 44 coupling / 1 SCC；v2 字段已生成 | runtime coupling 不是 DAG 环 |
| V3 | 组合根/74 契约/4 protected | `DONE-PILOT` | 74 contract-tested；4 pilot（domain-resources/domain-runs/panel-runs/domain-git）；0 real | 全量 74 真实替换 `INFEASIBLE-WITHIN-BUDGET` |
| V4 | IPC sender 绑定 | `DONE` | 真实第二窗口/销毁 sender/销毁 child frame 负例 | 未覆盖任意远端网页/进程级崩溃 |
| V5 | MCP 计划/哈希链/协议矩阵/GUI | `DONE` | repo-lint 0.8.0 证据版本；live lint exit 0/error 0；v5-gate ok；MCP current 3.1.0/3.2.0 | 共享 `repo-lint/current` 仍 0.7.0；外部 MCP 进程 trace 未闭合 |
| V6 | 证据复用与失效 | `DONE` | 生产 probe 第二次 reused；六键绑定 | renderer 子项不认证 |
| V7 | trace/run 执行/双 run diff | `DONE-REAL-STAGE` | qoder-cn 首 script stage 成功；state stopped；3 spans 同 trace | 整条 workflow 多阶段 `BLOCKED-MODEL-HOST`；trace parent=null |
| V8 | UI 层级/a11y/计划中心/文档 IA | `DONE` | 12 视图 smoke；axe/人工/对比度历史证据；docs 双档 11/0/0 | 不宣称完整 WCAG；新 runs 写入面未单独 a11y 截图 |
| V9 | 备份/链接/恢复 | `REGISTERED-DONE-LIMIT` | qoder 74,193 文件恢复 0 mismatch；726MB 重复回收；唯一 restore-drill 保留 | 全局 prune `RETAIN-BY-POLICY` |
| V10 | 七平台原生/业务补证 | `REGISTERED-BLOCKED-AUTH` | 七平台只读包；nativeVerified=0、cliBusinessVerified=0 | 需逐平台登录/UAC/GUI/模型授权 |
| V11 | 自动更新 | `EXCLUDED` | 无受信签名/更新源/元数据 | 不交付自动安装 |

## 4. 模块化最终读数

| 指标 | 读数 |
|---|---|
| 注册模块 | 78 |
| 可替换契约 | 74 |
| 受保护核心 | 4（`entry-preload`、`mech-infrastructure`、`mech-transactions`、`packaging-config`） |
| 生产真实整模块替换 | 0 |
| 显式 pilot | 4（`domain-resources` 的 `readRegistryBaseline` 单操作、`domain-runs`、`panel-runs`、`domain-git`） |
| 生产 adapter 容器 | `src/app/production-adapters.mjs`，已注入 `application.mjs`；默认 overrides 仍空 |
| 统一路由 | `src/app/module-dispatcher.mjs`；只路由 `readRegistryBaseline`；缺 adapter/拆卸 fail-closed |
| 契约 v2 | 78 manifest 均含 `contractVersion/lifecycle/dataOwnership/failureMode/protectedReason/contractTest` |
| 保护测试 | `test/module-dispatch-v6.test.mjs` 覆盖 4 核心直接/间接/计划拒绝 |
| 说明 | `domain-resources` 仍是 `contract-tested + pilot`，不是整模块 real-replacement |

## 5. P1–P8 逐项结果

### P1 — 基线、回滚点与 V 表纠偏（DONE-CORE）

- V5 中“没有 runs:start”“V7 P4 不可行”“V3 adapters 未注入”等现行段落已改正；V5-REMAINING 的 V7 现状改为“已执行、仍只首 stage”。
- V5 历史 HTML 的 `domain-runs` 通道数由 2 改为 3；V6 成为现行入口。
- 未删除 V5 历史页；最终以 V6 为准。

### P2 — 执行输入、确认与信任边界（DONE）

- `execute.mjs` 重写为 `architecture-manager-start-run/v2`：确认必须同时绑定 platform/workflow/version；版本必填；参数上限 256 KiB。
- realpath 限制：workspace/platform、bridge config、runner release（共享 tool）、python（平台 runtime）、runsRoot/tmpRoot。
- 最小环境白名单；UUID runId；已存在 runRoot 拒绝；协议 response 校验 requestId/operation/runId/schemaVersion。
- 测试 `test/run-execute-v6.test.mjs` 6/6：成功、缺确认、prompt、stop 失败、取消、路径越界。

### P3 — 取消、超时、停止与清理（DONE）

- `task_worker.mjs` 给 `startRun` 注入 `onProgress/registerCancel`；不再把通用取消误用于 onboarding；保留错误 name/code。
- 执行器使用 `runOwnedProcess`/`job_controller.py`（Windows Job Object）；prepare/next/execute 共享整体 deadline；stop 使用独立清理上下文。
- 成功判据：`exitCode===0 && processTreeEnded===true && stop.ok && finalState.status==='stopped'`；stop 失败返回 `RUN_STOP_FAILED`，不报成功。
- prompt/非零/取消/超时全部 best-effort stop；`stageDispatched/stageExecuted/stopped/cleanupError` 进入结果与 trace。

### P4 — UI 危险写操作与状态语义（DONE-CODE/BUILD/SMOKE）

- `runs.jsx` 拆为：只读台账 / 只读双 run 差异 / 危险写操作。
- 危险区显示平台、workflow、版本、参数、写入位置；两项确认后才允许执行；表单仅适配 `repo-lint`。
- 失败分态：未写入/未执行、已写入未执行、已派发未成功、已执行但清理失败；成功必须 stopped。
- workspace 切换使旧请求失效；状态使用 `role="status"`。
- 边界：未做完整 WCAG；runs 面板专项截图未单独保存。

### P5 — 软件调用安全子集（NOT-EXECUTED-SHARED-RELEASE）

- 未修改 `software/_gateway/versions/1.0.1` 字节；未发布新版；未切共享 `current`。
- 原因：环境白名单/超时/审计可在新版本实现，但会触发共享仓发布与平台采纳；完整 OS 隔离还需要容器/独立账户，不在本轮。
- 现状仍为：`_gateway` 子进程继承环境、无 OS 沙箱；profile 是协作式边界。`CONDITIONAL-REQUIRES-CONTAINER` 保留。

### P6 — 模块契约 v2、生产容器、protected 守卫（DONE）

- 78 manifest 新增 v2 字段，schema 允许并校验；`module-registry --check`、`module-manifests --check`、`module-contracts --check` 均 fresh。
- `productionAdapters` 注入 `application.mjs`；空 overrides 与 baseline 等价。
- 4 protected 由 `createCompositionRoot` 与测试覆盖直接替换/拆卸拒绝。

### P7 — 单模块真实路由与影响面（DONE-PILOT）

- `module-dispatcher` 只路由 `readRegistryBaseline`；`domain-resources-alt` 调用真实 `readRegistryBaseline`，与 baseline 逐字节一致。
- 缺 adapter `ADAPTER_MISSING`、拆卸 `MODULE_DETACHED` fail-closed。
- status ledger 增 `domain-resources` 为 `pilot`，`realReplacement` 仍 0。
- 未启用生产 override；未把单操作试点写成整模块替换。

### P8 — 可观测、最终 V 表与 Git 收口（DONE-EVIDENCE）

- 真实 trace 3 spans 同一 traceId，run span 带 runId/stageId/status/stopped/writePerformed；但 `parentSpanId` 仍全 null。
- MCP/软件调用字段未扩到 OWASP 最小契约；`parentSpanId` 因果传播未完成，保留 `TRACE-CAUSALITY-PARTIAL`。
- 最终 V6 成稿；Git 提交与四读数在收口步骤完成（见 §7）。

## 6. 不可行/阻断项

| 标记 | 对象 | 处置 |
|---|---|---|
| `INFEASIBLE-WITHIN-BUDGET` | 74 个整模块真实替换 | P7 只做 1 个只读操作 + 既有 UI pilot |
| `BLOCKED-MODEL-HOST` | 整条 workflow 多阶段/prompt | 只执行首 script stage |
| `CONDITIONAL-REQUIRES-CONTAINER` | 第三方本体完整 OS/网络隔离 | P5 未执行；只登记 |
| `TRACE-CAUSALITY-PARTIAL` | 跨进程 parentSpanId/OTel 传播 | 3 root spans；不宣称因果链完成 |
| `MCP-AUDIT-PARTIAL` | OWASP MCP08 最小字段 | 只保留现有审计链，未改外部 MCP 进程 |
| `RETAIN-BY-POLICY` | V9 全局 prune/唯一 restore-drill | 不删除 |
| `BLOCKED-AUTH` | V10 原生/业务补证 | 不代办 |
| `EXCLUDED` | V11 自动更新 | 不交付 |
| `DEFERRED-SEPARATE-P-TABLE` | repo-lint 0.8.0 共享抬针 | V5-A2 另立 |

## 7. Git 与提交边界

- 执行前 HEAD：`0f89eacabc3330d88dab15e92594babf9fac27e2`。
- 本轮改动包含：执行器/worker/UI/trace/模块契约与生成物、P/V/GAP/MODULAR 文档、V5 纠偏、`electron-operation-trace-check.mjs`、新增测试、qoder-cn 密封清单缓存清理（备份已登记）。
- 未触碰：`qoder/bridge/client-adapter.json`、`zcode/bridge/software-gateway-config.json`、`zcode/bridge/client-adapter.json`、`zcode/bridge/zcode-config.json`、`software/PacketTracer 8.0/` 等既有在途项；提交时只点名本轮目标。
- 本轮 commit：`cbaace26190ea67c1a2c56d74aef26d6aababc54`（`feat: harden run execution and wire module adapters (V6)`）。
- 提交后四读数：HEAD `cbaace26…`；`git status` 仅 5 个既有排除项；`origin/main` 仍 `0f89eaca…`；ahead=1、behind=0。**remoteConsistent=false**，状态 `PUSH-PENDING`；未推送、未强推、未 amend。
- 机检读数：`V-TABLE-v6-CHECK.json`；权威 digest 以用户终端复跑为准。

## 8. 可用证据索引

- `qoder-cn/runtime/maintenance/20261116-v6/trace/v6-trace.json`
- `qoder-cn/runtime/maintenance/20261116-v6/trace/traces-v6-final/spans.jsonl`
- `qoder-cn/runtime/maintenance/20261116-v6/trace/ui-smoke.png`
- `qoder-cn/runtime/maintenance/20261116-v6/conform-v6/conform.json`
- `qoder-cn/runtime/runs/v6-trace-1794799742329/{run-lock.json,state.json,processes/inspect/stage/result.json}`
- `inbox/backup/qoder-cn/manifest-backup-20261116/script-environment.before.json`
- `architecture-manager/docs/v-tables/GAP-ANALYSIS-v6.md`
- `architecture-manager/docs/v-tables/MODULAR-OPT-v6.md`
- `architecture-manager/docs/v-tables/P-TABLE-v6.md`
- `architecture-manager/docs/v-tables/V-TABLE-v6-CHECK.json`
