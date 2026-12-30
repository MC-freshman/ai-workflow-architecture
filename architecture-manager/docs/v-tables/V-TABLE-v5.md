# V-TABLE-v5（更新版执行 V 表）

> 历史基线：2026-11-15。2026-11-16 的现行执行定稿是 `V-TABLE-v6.md`；本文件关键旧段落已按实况更正，但不再作为最终入口。

- 版本：`v5.1`（2026-11-15，Asia/Shanghai）
- 基线：`<workspace-root>`，Git `main`，HEAD = 远端 `0f89eacabc3330d88dab15e92594babf9fac27e2`（`0f89eaca`）；V5 证据版本与 V 表已提交并推送；V3/V7 执行证据与 V 表本轮变更未提交、未推送。
- 前版：`V-TABLE-v4.md`（执行闭合版，约 405 行）；本表**更新而非覆盖**，V1–V11 的历史证据保留在 `execution-v2/CLOSURE/`。
- 定位：把“项目目标、现有架构、管理台能力、使用场景与约束、外部对照、未完成项、逐项 V、模块替换矩阵、多轮校验、执行队列、提交边界”收在一张可执行表里。
- 结论摘要：**78 模块 / 74 可替换 / 4 受保护 / 119 通道 / 83 DAG 边 / 44 runtime coupling / 1 SCC**；`module-replacement-status.json` 为 **74 contract-tested / 3 pilot / 0 生产 real-replacement**；最新全量 conform **618 tests / 613 pass / 0 fail / 5 skipped**、digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`（V5 自身历史 conform 为 614/609/0/5）。
- 重要口径：**“74/74 contract-tested”只证明契约候选可路由，不证明 74 个模块都已在生产替换。** 本表继续把这条边界写死。

---

## 0. 快速导航

| 章节 | 内容 | 用途 |
|---|---|---|
| 1 | 项目概况：目标、架构、管理台能力、场景、约束 | 先看“这是什么、为什么这样设计” |
| 2 | 外部对照：Electron/MCP/模块化/备份/可观测性 | 看当前做法与外部标准的差距 |
| 3 | 未完成项清单 G-01…G-11 | 先看“还缺什么、依据是什么” |
| 4 | V 表总览 V1–V11 | 看状态、优先级、依赖、可行性 |
| 5 | 逐项实施内容 | 看每项的目标、差距、P 步、验收、风险 |
| 6 | 模块化与替换矩阵 | 看 78 个模块的自写/软件接入选项与影响范围 |
| 7 | 多轮可行性校验 R1–R5 | 看不可行项、修订与复审结论 |
| 8 | 执行队列 | 看现在先做什么、什么被政策排除 |
| 9 | 提交与执行边界 | 看授权、Git、证据和不能冒称的边界 |

---

## 1. 项目概况

### 1.1 项目目标

`<workspace-root>` 是一个 Windows 本机的 AI 工作流治理工作区。它的目标不是“再写一个 AI 客户端”，而是把多个相互隔离的 AI 平台（codex、dsh、workbuddy、zcode、qoder、doubao、qoder-cn）放进同一套可冻结、可审计、可复现的共享骨架里：

1. **共享**：`tool`、`agent`、`software` 三个共享仓保存可跨平台复用的工作流、专家、软件配方。
2. **隔离**：每个平台目录保存自己的配置、凭据、缓存、日志、运行产物和软件本体；平台之间不互改配置、不互读 `runtime/`。
3. **可复现**：每个版本有语义化目录、逐版本 `SHA256SUMS`、`current.json` 指针和钉版依赖；已发布版本只读。
4. **可审计**：管理台 `<workspace-root>\architecture-manager` 负责扫描、选版、组合根、审计、证据、发布门禁、MCP 驾驶舱、trace、文件治理与平台接入。
5. **可继续**：一个项目可以拆成多个 run 跨平台执行；续跑要有版本一致性校验和带 sha256 的交接载体，达到“run 粒度续跑等价”。

### 1.2 现有架构

| 层 | 目录/对象 | 职责 | 不可逾越的边界 |
|---|---|---|---|
| 共享工作流仓 | `<workspace-root>\tool` | 工作流、引擎、判据 harness、scanner | 只放可冻结文本；已发布版本只读 |
| 共享专家仓 | `<workspace-root>\agent` | 专家定义、技能引用、依赖钉版 | 不存平台凭据/运行产物 |
| 共享软件配方仓 | `<workspace-root>\software` | 软件 manifest、能力快照、schema、recipe、selftest | 只存配方文本，不存软件本体 |
| 平台目录 | `codex`、`dsh`、`workbuddy`、`zcode`、`qoder`、`doubao`、`qoder-cn` | 平台配置、凭据、缓存、日志、运行产物、软件本体 | 平台不得互改配置或互读 `runtime/` |
| 管理台 | `<workspace-root>\architecture-manager` | Electron 桌面控制面 | 源码仓独立；生产写入必须走 plan/apply/verify |
| 治理文档 | `<workspace-root>\versions`、根级文档 | 架构基本原则、版本基线、平台接入清单 | 一级目录变更须授权 |
| 隔离区 | `<workspace-root>\inbox` | `backup` / `archive` / `trash` | 不自动发现、不执行、不删除 |

**三仓骨架（BP-1，2026-11-18 修订）**：三仓的存在与职责不可取消、合并、降级，也不得在平台目录内另建平行功能面绕过。**仓的数量可变**：新增仓须过审计（边界 / 重复 / 成环四项）+ 用户本人明示授权。**同构五项**（`current.json` 指针 + 语义化 `versions/` + 逐版本 `SHA256SUMS` + 依赖锁钉版 + 一句话切默认）**已降为功能完善后的次选保障**，不作准入条件；未齐时仍守三条底线：可按 id + 版本查到、已发布版本不得原地覆盖、改动有审计记录。

**平台对等（BP-2）**：所有已接入平台在能力面上对等；能力并集由共享侧从三仓 registry 集中算出一次，平台“接入完成”的判据是对并集 0 个 `declaredAbsent`。当前差异只能是时间差，不能写成永久分层。

**验收最小量（BP-3）**：验收、接入、认证、演练一律最小量；能机器判的收敛成一条 `conform` 命令出 pass/fail digest；全矩阵只在首次平台接入与引擎/契约大版本升级两个时刻跑。

**续跑等价（BP-4，2026-11-18 修订）**：以 run 粒度为续跑单位。**一项必需 + 一项可选**：续跑版本一致性校验为必需（缺失即未满足），可回读带 sha256 的交接载体降为可选（可用人工拷贝过渡，缺失只登记待补）；不要求进行中的单个 run 在线热迁移。跨平台互斥不是现行必需项，已实现的锁表作用域如实声明为“同一平台内”。

**分步实施（BP-5）**：进入执行前必须给出 `P1…Pn` 有序表；单个 P 控制在 2–3 小时墙钟，内部 2–4 个子块；执行期新发现的非阻断缺陷只登记，收口后另立修复方案。

**入库先行（BP-6）**：宣布完成前必须把治理文本与平台配置面提交进根仓；破坏性动作之前先有可回滚 commit；推送前过凭据/本体/大文件扫描，禁止强推。

**不可入库件隔离与备份（BP-7）**：venv、密封脚本环境、软件本体、真机数据目录、大缓存必须按平台隔离在 `<platform>/runtime/`；在 `inbox/backup/<platform>/` 留登记；经一次真实恢复演练才算备份；不可重建件留完整副本。

### 1.3 管理台能力

`architecture-manager` 当前 `package.json` 版本 **0.9.1**（`HANDOFF.md` 与 `AI_ARCHITECTURE_SYSTEM_PROMPT.md` 仍写 0.8.14，属于文档滞后，另登记）。它已经具备：

| 能力 | 入口/证据 | 现状 |
|---|---|---|
| 扫描与工作区选择 | `scan`、workspace 面板 | 可扫描平台/共享仓/版本 |
| 版本选择与组合根 | `src/app/composition-root.mjs`、`loadRuntimeComposition` | 78 模块有 composeMode、依赖闭包、健康检查、回退；生产 `application.mjs` 仍不注入 adapters |
| 审计与证据 | `src/domains/audit`、`evidence-index`、`gate:cockpit` | 审计读取、证据索引、MCP 驾驶舱只读 |
| 发布门禁 | `npm run release-gate`、`conform` | 四读数、远端一致性、waiting 清单 |
| MCP 驾驶舱 | `src/renderer/panels/cockpit.jsx`、`gate:cockpit` | 只读审计；不是外部 MCP server 进程 |
| trace | `src/electron/operation-trace.mjs`、`runtime/traces` | 生产 IPC 3 spans 同一 traceId；`runs:start` span 来自真实 `wf-runner` script stage 执行，含 `runId/stageId/stageStatus` |
| 文件治理 | `src/domains/certification/file-governance.mjs` | report-only / dry-run / 内容寻址快照 / 隔离恢复；无 prune/delete API |
| 平台接入 | `domain-onboarding`、`V10-P1` | 七平台只读包；native/业务新鲜验证为 0 |
| UI/文档 | `src/renderer`、`docs-site` | 12 视图层级、axe/人工/对比度、docs 双档；不是完整 WCAG 认证 |
| 模块替换 | `module-contracts.json`、`module-overrides.json`、`module-replacement-status.json` | 74 contract-tested、3 pilot、4 protected、0 生产 real-replacement |

### 1.4 使用场景

1. **跨平台继续一个项目**：一个项目拆成多个 run，在 A 平台跑完后切 B 平台继续；要求版本一致、交接包可回读、目标平台不直读别平台 `runtime/`。
2. **共享资源升级**：发布新 workflow/agent/software 版本，逐版本 `SHA256SUMS`，通过 `current.json` 切换默认；已发布版本只读。
3. **新平台接入**：按 11 步 onboarding 逐平台出证；配置、环境、矩阵、客户端回环、Git 读数全部通过才算完成。
4. **运行审计与故障复盘**：以 traceId 串起 plan、run、gate、MCP 读取；双 run 阶段/事件/资源 diff；本地 JSONL 默认。
5. **发布门禁与回滚**：plan→apply→verify→revert；四读数（HEAD、白名单内 status、远端一致、入库时间早于破坏时间）。
6. **文件治理与恢复**：内容寻址快照、隔离恢复、逐文件 SHA-256；默认 report-only，不删除。
7. **管理台日常操作**：12 视图、计划中心、审计锚、文档导航、键盘/对比度可达性。

### 1.5 约束与红线

| 约束 | 含义 | 对 V 表的影响 |
|---|---|---|
| 已发布版本只读 | 不改写已发布 `versions/<semver>` 字节 | 修 nmap 1.0.1 的 `note` 不可行；只能发新 checker 或新 recipe |
| run 必钉版 | run-lock 固定 agent/workflow/skill/pack 版本 | V7 真实 run 不能绕过锁；V5 current 切换必须可回退 |
| 哈希可回读 | 证据、交接包、版本都要有 sha256 | 任何“完成”必须带路径 + 哈希/退出码 |
| 不谎报 | 候选、fixture、test double、只读预览不能冒称生产 | V3 不得把 74 contract-tested 写成 74 real replacement |
| 未授权不写共享仓/不建一级目录 | 共享仓写入、一级目录新增须授权 | V5 发 repo-lint 0.8.0 属于共享仓写入，须在 V 表授权内 |
| 档位口径统一 | 未写档位=草稿；过图/交稿才走全阶段 | 不得用“更严谨”当扩范围理由 |
| 主机执行降级须当次同意 | `host-controlled` 执行必须请求自带同意 | V5 live lint 走已声明密封 jail，不改 backend |
| 平台隔离 | 不互改配置、不互读 `runtime/` | V10 逐平台独立，结论不互抄 |

---

## 2. 外部对照

本轮重新检索了 Electron、MCP 与模块化架构资料；下表只列与当前架构直接相关的对照，不把“外部有”直接当成“本项目必须做”。

| # | 外部资料 | 关键结论 | 与本项目对照 | 判断依据 |
|---|---|---|---|---|
| E-01 | Electron Security：<https://www.electronjs.org/docs/latest/tutorial/security> | 应验证所有 IPC 消息的 `sender`，不要对不受信任 renderer 执行动作或发送信息；iframe/子窗口也可能发 IPC | V4 的 sender guard 方向正确；V4 已用真实第二窗口、销毁 sender、销毁 child frame 负例验证 | 官方文档明确“validate sender”；本项目证据 `PHASE1/v4-window.json` |
| E-02 | Electron Context Isolation：<https://www.electronjs.org/docs/latest/tutorial/context-isolation> | preload 与页面应在隔离上下文；不要把完整 `ipcRenderer` 暴露给 renderer | V4 的 preload 只暴露白名单通道；V3 的 `entry-preload` 被列为 protected core | 官方文档 + 本项目 119 通道/74 可替换/4 protected |
| E-03 | MCP Security Best Practices：<https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices> | stdio 传输要限制/沙箱化、限制文件系统访问、记录使用；客户端要有防御 | V5 的 MCP 候选目前有 stdio 握手、协议矩阵、三根只读；仍缺统一 MCP 进程级 trace | 官方安全页 + V5 r3 6 请求证据 |
| E-04 | OWASP MCP08:2025（Lack of Audit and Telemetry）：<https://owasp.org/www-project-mcp-top-10/2025/MCP08-2025%E2%80%93Lack-of-Audit-and-Telemetry> | 结构化、可篡改检测的日志；记录工具调用、schema 版本、上下文快照；哈希/HMAC、append-only | V5 的 seq/prev/hash 审计链方向符合；V7 仍只覆盖 manager 读取，不是外部 MCP 全链路 | OWASP 条目 + 本项目 V5/V7 边界 |
| E-05 | MCP 审计内容建议（Sim）：<https://www.sim.ai/library/mcp-security> | 至少记录时间/请求或 trace id、发起者、server 身份与版本、工具名与定义版本/hash、授权、尝试与结果 | V5 的审计链已有 seq/prev/hash；缺“外部 server 进程身份/版本”统一字段 | 外部建议 + 本项目 `V5-P1` 审计链证据 |
| E-06 | 模块化架构：<https://developersvoice.com/blog/dotnet/building_plugin_ready_modular_monolith/> | 模块只通过公共接口/契约通信；共享内核要薄；不允许直接访问别的模块 DbContext | V3 的 78 manifest + 74 契约 + 4 protected 方向正确；44 runtime coupling 说明物理独立还不彻底 | 外部文章 + 本项目 `module-registry.json` 44 coupling/1 SCC |
| E-07 | 模块可替换性：<https://modular-architectures.com/whitepaper-pt.html> | 模块可被移除/修改/替换而不影响其余架构；依赖通过接口抽象，公共契约稳定 | V3 的替换契约/健康检查/回退路径已具备；3 个 pilot 已真实注入，但生产 0 real replacement，说明 74/74 仍是候选态 | 外部白皮书 + `module-replacement-status.json` + `PHASE5/v3-pilot.json` |
| E-08 | OpenTelemetry Trace Context：<https://opentelemetry.io/docs/specs/otel/compatibility/logging_trace_context/> | traceId/spanId/parentSpanId 要能跨日志关联；上下文传播是规范问题 | V7 的 schema/关联 fixture 与 `runs:start` 已接入；跨进程 parent 传播仍未完成 | V4 已收录此来源；2026-11-16 复核 |
| E-09 | 备份 3-2-1 与恢复检查：<https://www.breachroad.com/en/blog/backup-strategy-3-2-1/>、<https://hometechops.com/guides/backup-restore-check> | 备份要有副本、异地/离线、定期恢复演练；没演练过按未备份 | V9 已做 qoder 74193 文件隔离恢复 0 mismatch；`manager-resources/restore-drill` 缺 `REBUILD.json`/`wheels`，按 BP-7 保留 | 外部备份原则 + `PHASE6/d175-manager-resource-compare.json` |
| E-10 | WCAG/axe 工具资料：<https://developer.chrome.google.cn/docs/devtools/accessibility/reference/>、<https://developer.mozilla.org/zh-CN/docs/Learn_web_development/Core/Accessibility/Tooling> | 自动工具只能覆盖部分问题；仍需人工键盘/焦点/对比度检查 | V8 已做 axe + 人工 + 对比度，但不宣称完整 WCAG/屏幕阅读器认证 | V4 已收录；V8 双档证据保留 |

**外部对照结论**：

- Electron 侧，V4 的方向与官方要求一致，且已有真实窗口级负例；不应再回退成“只做单元测试”。
- MCP 侧，V5 的协议矩阵和审计链方向正确，但“外部 MCP server 进程级 trace/身份”仍是缺口；V7 不能把 manager 的 `gate:cockpit` 读取当成外部 MCP server 的 trace。
- 模块化侧，V3 的契约层已经接近“可替换架构”的骨架，但 44 runtime coupling / 1 SCC 说明“所有模块物理独立拆卸”不成立；本表只承诺契约级可替换 + 4 核心保护 + 分批真实替换。
- 备份侧，V9 的“先证明重复、再精确删除”符合 3-2-1 与恢复演练原则；未演练/缺配方的 `restore-drill` 不应删除。

---

## 3. 未完成项清单

| 编号 | 未完成项 | 现状证据 | 判断依据 | 归属 |
|---|---|---|---|---|
| G-01 | 依赖漏洞与审计回退 | fast-uri 生产命中 0；D-178 已闭合；push #1 已把 V1 提交带入远端 | `V1-P2/report.json`、`four-readings.json`、`release-gate.json` | V1 `DONE` |
| G-02 | 78 模块 manifest/依赖图 | 78 modules / 119 channels / 83 edges / 44 runtimeCoupling / 1 SCC；44 条 coupling 全部有 owner/reason | `module-registry.json`、`module-runtime-coupling-allowlist.json` | V2 `DONE` |
| G-03 | 74 模块真实替换 | 74/74 contract-tested、4/4 protected、0 生产 real-replacement、3 pilot；生产 `application.mjs` 不注入 adapters；`module-overrides.json` 空 | `module-replacement-status.json`、`composition-root.mjs`、`application.mjs`、`PHASE5/v3-pilot.json` | V3 `DONE-PILOT`；全量 `INFEASIBLE-WITHIN-BUDGET` |
| G-04 | IPC sender 绑定 | 真实第二窗口拒绝、销毁 sender 拒绝、销毁 child frame 拒绝；handler 只调用 1 次 | `PHASE1/v4-window.json`、`V5-P4/v4-window.json` | V4 `DONE` |
| G-05 | MCP 持久计划、哈希链、协议矩阵、GUI | r3 6 请求、current 切换/回退、三根只读通过；`repo-lint 0.8.0` 真实 jail live lint `exitCode=0`、`errorCount=0`、341 files / 19 warnings；`v5-gate.json ok=true`；两个 MCP current 已切 3.1.0/3.2.0 | `PHASE3/v5-final/live-lint.json`、`PHASE3/v5-final/v5-gate.json`、`PHASE3/mcp-current-final.json`、`PHASE4/conform-v5/conform.json` | V5 `DONE`（`0.8.0` 仅证据版本；共享 current 未切；V5-A2 平台采纳波另立） |
| G-06 | 证据复用与失效闭环 | 真实生产 `capability_probe` 第二次 `reused=true`、`writePerformed=false`、同路径同 SHA | `PHASE1/v6-real-probe.json`、`V6-P3/probe-cache-live.tap` | V6 `DONE` |
| G-07 | 统一 trace、本地 exporter、双 run diff | 生产 IPC 3 spans 同一 traceId；`runs:start` span 来自真实 `wf-runner` script stage 执行，含 `runId/stageId/stageStatus`；MCP span 是 `gate:cockpit` 审计读取 | `PHASE4/v7-trace.json`、`operation-trace.mjs` | V7 `DONE-REAL-STAGE`；整条 workflow 多阶段 `INFEASIBLE-WITHIN-BUDGET` |
| G-08 | UI 信息层级、a11y、计划中心、文档 IA | 12 视图标题/状态、axe/人工/对比度、计划中心、docs 双档 11/0/0；shareable `/reference/platforms` 404 | `V8-P5` 证据、`PHASE-STATUS.md` | V8 `DONE（边界保留）` |
| G-09 | 备份/链接/pyc 治理与真实恢复 | qoder 74,193 文件源/恢复 0 mismatch；726,105,692 字节重复 drill 回收；33 条非 registered 链接清零；全局 prune 未执行 | `PHASE2/qoder-candidate-evidence.json`、`PHASE6/d175-final.json`、`d176-final.json` | V9 `DONE-LIMIT`；全局 prune `RETAIN-BY-POLICY` |
| G-10 | 七平台原生入口与 11 步 | 七平台只读包完成；`nativeVerifiedCount=0`、`cliBusinessVerifiedCount=0`；doubao/qoder-cn 仅 administrative complete | `V10-P1/summary.json`、`V10-P2/business-model-gap.json`、`V10-P3/native-gap.json` | V10 `BLOCKED-AUTH` |
| G-11 | 更新检查与自动更新 | 无自动更新链；无受信签名/更新源 | V4/V2 证据 | V11 `EXCLUDED` |

### 3.1 未完成项严格证明

**V5**：旧读数 3 条 error 全部是 `software/nmap/versions/1.0.1/recipes/windows.json` 的 `verify.files[0..2].note` 触发 `SW5 recipe-shape`；该文件已发布只读，新增 nmap 1.0.2 不会消除 1.0.1 的错误，因此没有改 nmap 字节。唯一非破坏路径已执行：新发 `repo-lint 0.8.0`（46 文件、45 条 sums、`mismatches=[]`），只在 schema 的 `verify.files.items.properties` 增加 `note`，且 0.7.0 的 45 条 sums 全部未变；用 0.8.0 在真实 WSL jail 跑 `--select workflow:repo-lint@0.8.0`，结果 `exitCode=0`、`errorCount=0`、`warningCount=19`、`checkedFiles=341`、`reportSha256=231bacd6b08e7a8700781ad7d527521af73d41c0e40e54ab6b53ef4d5f2bbfeb`，三根 `/shared/tool` `/shared/agent` `/shared/software` 均 `readOnly=true`，`sharedWriteProbe` 对 tool/agent 均 denied。随后 `v5-gate.json ok=true`，两个 MCP current 切到 `architecture-manager-mcp 3.1.0` / `ai-novel-platform-mcp 3.2.0`，`switchVerified=true`、`restoreVerified=true`。`0.8.0` 只作 V5 证据版本，`tool/repo-lint/current.json` 仍 0.7.0；七平台 `scannerRelease=0.7.0` 不因本项改动，V5-A2 平台采纳波另立。`_connector` 的 `SW9` 已由 `004a4340` 修复，旧 4→3 不再作为 V5 完成依据。

**V3**：74/74 是契约测试，不是 74 个生产替换。2026-11-16 已给生产 `application.mjs` 注入 `productionAdapters`，但 `module-overrides.json` 仍为空；只有 `domain-resources` 的 `readRegistryBaseline` 有真实路由试点（status 仍为 `contract-tested` + `pilot`，不是整模块替换）。`replacementLoaders` 只有两个未启用的 UI 试点。把 74 个模块逐一做行为级实现并回归，按每模块 2–3 小时是几十个 P 步，超出本轮预算，标记 `INFEASIBLE-WITHIN-BUDGET`。

**V7**：`runs:start` 已存在并由生产路径执行过 `repo-lint@0.7.0` 的 `inspect` script stage（exit 0，随后 stop）。2026-11-16 又补了确认绑定、路径/环境/协议校验、Job Object 取消、整体 deadline 和 stop 失败不报成功的语义；但整条 workflow 多阶段与 prompt 执行仍未做，不能写成“完整 workflow 已追踪”。

**V9**：`file-governance.mjs` 只有 `inspectFileGovernance`（report-only）、`buildRetentionDryRun`（候选，`deletePerformed:false`，每个候选 `authorizationRequired:true`）、`createContentAddressedSnapshot`、`restoreContentAddressedSnapshot`；没有 prune/delete API。`manager-resources/restore-drill` 是唯一恢复副本，9,131 文件 / 364,301,949 字节，同级有 `RESTORE-VERIFIED.json`，缺 `REBUILD.json`/`wheels`；按 BP-7 不可重建件保留，删除需另立政策例外，不在本表默认方案。

**V10**：七平台只读包已完成，但 `nativeVerifiedCount=0`、`cliBusinessVerifiedCount=0`；`V10-P2`/`V10-P3` 全为 `PENDING-AUTH`。需要逐平台登录、UAC、厂商 GUI、真实模型调用与当次授权；助手不能单方面完成，不能把 administrative complete 当成 native/业务验证。

---

## 4. V 表总览

| 编号 | 目标 | 现状差距 | 优先级 | 依赖 | P 步 | 可行性 | 状态 | 本版处置 |
|---|---|---|---|---|---|---|---|---|
| V1 | fast-uri 修复 + 审计回退 | 已闭合；远端一致 | P0 | 无 | 2 | 高 | `DONE` | 保留 |
| V2 | 契约三态 + 78 manifest/依赖图 | 技术闭合；44 coupling/1 SCC 语义已裁定 | P0 | 无 | 3 | 高 | `DONE` | 保留 |
| V3 | 组合根、74 契约可替换、4 核心保护 | 3 个显式 pilot adapter 已真实激活/健康/提交-回退；74/74 contract-tested、0 生产 real-replacement | P0 | V2、V4 | 7 | 中高 | `DONE-PILOT` | 全量 74 真实替换仍 `INFEASIBLE-WITHIN-BUDGET`；pilot 证据见 `PHASE5/v3-pilot.json` |
| V4 | IPC sender 绑定与伪造负例 | 已真实窗口级闭合 | P0 | 无 | 3 | 高 | `DONE` | 保留 |
| V5 | MCP 持久计划、哈希链、协议矩阵、GUI | 主路径已闭合；`repo-lint 0.8.0` 真实 jail `errorCount=0`；两个 MCP current 已切；共享 current 未切 | P1 | V2、V4 | 5 | 中高 | `DONE` | `0.8.0` 仅证据版本；V5-A2 平台采纳波另立 |
| V6 | 证据复用与失效闭环 | 真实生产 probe 已复用 | P1 | V2 | 3 | 高 | `DONE` | 保留 |
| V7 | 本地 trace/span、双 run diff、可选 OTLP | 生产 `runs:start` 已真实执行一个 `repo-lint` script stage（exit 0），trace span 带 runId/stageId | P1 | V3、V5 | 4 | 中高 | `DONE-REAL-STAGE` | 只执行首 stage 后 stop；不代表整条 workflow 完成 |
| V8 | UI 层级、a11y、计划中心、文档 IA | 12 视图/axe/人工/双档已出证；shareable 平台页 404 | P1 | V3；P3/P4 依赖 V7 | 5 | 中高 | `DONE` | 边界保留，不扩判据 |
| V9 | 备份/链接/pyc 治理与真实恢复 | qoder 恢复 0 mismatch；全局 prune 未执行；唯一 restore-drill 保留 | P2 | 无；清理另授权 | 3 | 中 | `REGISTERED-DONE-LIMIT` | 全局 prune `RETAIN-BY-POLICY`；登记见 `V-TABLE-v5-V9-V10-REGISTER.md` |
| V10 | 逐平台原生入口与 11 步补证 | native/业务新鲜通过均为 0 | P1 | V5、V6；账号/UAC | 8 | 条件性中 | `REGISTERED-BLOCKED-AUTH` | 只做只读回读，逐平台人工补证；登记见 `V-TABLE-v5-V9-V10-REGISTER.md` |
| V11 | 更新检查/自动更新 | 无更新链 | P2 | V1、V4；签名与源 | 3 | 条件性中 | `EXCLUDED` | 不交付自动安装 |

---

## 5. 逐项实施内容

### V1 — 依赖修复与供应链审计韧性（DONE）

- **目标**：生产依赖已知漏洞清零；审计端点失败可区分；D-178 按证据关闭。
- **现状差距**：G-01 已闭环；`V1-P2/report.json` 显示 fast-uri 生产命中 0；无新增 high/critical；push #1 已把 V1 提交带入远端。
- **优先级/依赖**：P0；无。
- **分步实施**：
  - P1 固定 lockfile/Node/npm/audit JSON 与依赖链，在隔离 staging 仅改必要传递版本。
  - P2 在 allowlist 内增加官方回退，记录实际端点，404/超时/网络错误分域；重跑 SBOM/build/test/conform/release-gate，关闭 D-178。
- **验收标准**：fast-uri 生产命中 0；无新增 high/critical；端点失败有非绿状态；lockfile 无无关漂移；四类命令有退出码；D-178 可回读。
- **可行性/风险**：高；风险是传递更新改变校验行为，回退候选锁，不忽略 advisory。
- **证据**：`V1-P2/report.json`、`four-readings.json`、`release-gate.json`、`defect-check.json`、`npm-test-final.tap`；lock SHA-256 `7c9b8d2c...`；本地提交 `0991810f...`。

### V2 — 契约兼容与模块清单/依赖图（DONE）

- **目标**：78 模块有机器可读 manifest、依赖、贡献点、兼容范围和替换契约。
- **现状差距**：G-02 技术闭环；“依赖缺失和循环为 0”与 44 runtime coupling / 1 SCC 存在语义冲突，已裁定为“装载 DAG 零环 + 运行期耦合显式登记”。
- **优先级/依赖**：P0；无。
- **分步实施**：
  - P1 Schema + 保守三态 + 9 fixture。
  - P2 78 manifest、显式 dependsOn、query/command/UI/gate/external 贡献、派生计数。
  - P3 DAG/缺失/环/越界/拆卸闭包与 CLI 检查。
- **验收标准**：78/78 manifest；DAG 0 环；三态 fixture 全过；不可判组合只给 warning；25/119 由声明源派生；默认输出不变。
- **可行性/风险**：高；风险是 manifest 误声明阻断合法组合，先 report-only 再强制。
- **证据**：`V2-P2/green.tap` 18/18、`v2-graph-report.json`、`cycle-files.txt`、`registry-generate.stdout.txt`；最新 `module-registry.json` digest `9523a4977ea39ca4de35f13485c1ea2dc30b48d2f1f90044e43d8126682eff6a`；44 条 coupling 全部有 owner/reason。

### V3 — 全模块组合根、分类替换与拆卸闭包（DONE-PILOT：74 契约通过，3 个真实 pilot adapter 已激活；生产 real-replacement 0）

- **目标**：74 个声明可替换模块按 UI 懒加载、启动期领域、外部适配器分类验证；4 个安全核心纳入治理但不默认替换。
- **现状差距**：P5.1 已完成 74/74 契约与 4/4 protected；P5.7 真实 pilot 已完成 1 领域 `domain-runs`、1 UI `panel-runs`、1 写域 `domain-git` 的 adapter 激活、健康检查、真实 run-lock 读等价、真实 git commit/revert、缺失 adapter fail-closed。全量 74 个真实 replacement 仍未执行；生产 `application.mjs` 第 35 行 `loadRuntimeComposition({sourceRoot})` 无 `adapters`；`module-overrides.json` 为空；`replacementLoaders` 只有 `panel-runs-alt`、`panel-audit-alt` 两个未启用试点。
- **优先级/依赖**：P0；V2、V4。
- **分步实施**：
  - P1 只读 domains/runtime/gates 适配器 + 等价 fixture。
  - P2 panelLoaders 清单驱动、12 视图排序/分节/移动/懒加载、导航/空态。
  - P3 25 面板分类渲染契约、替换/拆卸/恢复默认、关键截图。
  - P4 写域 startup adapter、目标/权限/事务/审计校验、故障注入回滚。
  - P5 protected core 拒绝测试与依赖者不能绕过。
  - P6 SDK 示例、74 行替换矩阵、4 核心拒绝矩阵、全量回归、恢复 overrides。
  - P7 真实 replacement 分批：每批只选 1 个读域/1 个 UI 面板/1 个写域，逐批出健康检查、闭包、回退和截图；不做“一次性 74 个”。本轮 P7 的 1 批已执行并出证。
- **验收标准**：
  - 契约层：78 模块均有 composeMode/依赖闭包/健康检查/回退路径；74 个声明可替换模块通过对应契约测试；4 核心拆卸/替换失败关闭；空 overrides 与基线一致；远程加载 0。
  - 真实层：至少 1 个领域模块 + 1 个 UI 面板 + 1 个写域完成真实 adapter 注入、健康检查、回退演练和回归；**本轮已满足试点判据，但不得写成 74/74 real replacement**。
- **可行性/风险**：中高；写路径语义漂移和循环依赖是最大风险；分批停手，失败只回退本批 overrides。**全量 74 个真实替换按 2–3 小时/模块是几十个 P 步，标记 `INFEASIBLE-WITHIN-BUDGET`；本版只承诺契约层 + 试点/分批。**
- **证据**：`V3-P1/green.tap` 7/7、`V3-P7/green.tap` 3/3、`src/app/module-contracts.json` 78/74/4；`PHASE5/module-replacement-matrix-green.tap` 3/3、`module-contract-regression.tap` 13/13、`module-replacement-status.json` 74 contract-tested / 4 protected / 0 real-replacement / 3 pilot。真实 pilot 证据 `PHASE5/v3-pilot.json`；`test/module-replacement-pilot-runtime.test.mjs` 2/2。
- **修订**：若要求“74 个模块逐一真实替换且每个 2–3 小时”，总工作量远超 7 个 P 步；标记 `INFEASIBLE-WITHIN-BUDGET`。本版只承诺“74 个契约候选可通过对应契约测试”，真实 replacement 分级扩展，不把声明冒充实现。

### V4 — IPC sender 绑定与伪造负例（DONE）

- **目标**：所有声明通道只接受当前主窗口主 frame 的合法应用文档。
- **现状差距**：G-04 已由真实第二窗口、真实销毁 sender、真实 child frame 负例闭合；不再只有单元证据。
- **优先级/依赖**：P0；无。
- **分步实施**：
  - P1 建 guard 单元矩阵。
  - P2 接 operation-registry/ipc-router/application，119 通道统一 wrapper，固定错误码且审计只记 channel/code。
  - P3 真实 Electron 合法路径复核，修复 guard 对象集成缺陷。
- **验收标准**：第二窗口、伪造 sender、错误 origin、非主 frame、销毁 frame 全部失败关闭；失败发生在任何 dispatch/handler 之前；审计不含路径/URL。
- **可行性/风险**：高；风险是误伤合法主窗口，已用真实源码版启动复核。
- **证据**：`V5-P4/v4-red.tap` 5/4/1、`v4-green.tap` 5/5、全量 118/118、源码版 0.9.1 启动成功；`PHASE1/v4-window.json`：`mainAllowed=true`、`secondWindowRejected=IPC_SENDER_REJECTED`、`handlerCalls=1`、`SENDER_DESTROYED`、`SENDER_FRAME_DESTROYED`、审计仅 `ui:version/SENDER_MISMATCH`。
- **边界**：真实负例覆盖窗口/销毁 sender/销毁 child frame；未覆盖任意远端网页内容与 Electron 进程级崩溃恢复。

### V5 — MCP 持久计划、哈希链、协议矩阵与 GUI（DONE；0.8.0 仅证据版本）

- **目标**：arch_plan/novel_plan 跨重启持久、单次消费、哈希链审计、协议矩阵、驾驶舱只读。
- **现状差距**：G-05 技术闭环；`repo-lint 0.8.0` 已在真实 WSL jail 出 `exitCode=0` / `errorCount=0`；`v5-gate.json ok=true`；两个 MCP current 已切 3.1.0/3.2.0；全量 conform 614/609/0/5。共享 `tool/repo-lint/current.json` 仍 0.7.0，这是本版有意保留的边界。
- **优先级/依赖**：P1；V2、V4。
- **分步实施**：
  - P1 发布 `repo-lint 0.8.0`：复制 `0.7.0` 为一个新目录，**只**在 `software-recipe-v1.schema.json` 的 `verify.files.items.properties` 增加 `"note":{"type":"string"}`；同步 `manifest.json`/`workflow.yaml`/`scripts/repo_lint.py` 的 `VERSION`/`SOURCE.json`；重算 `SHA256SUMS`。**不改 `nmap 1.0.1` 的已发布字节。**
  - P2 用 `0.8.0` 在真实 WSL jail 里跑 `--select workflow:repo-lint@0.8.0` 的全软件仓 live lint；目标 `errorCount=0`。此路径**不切共享 `tool/repo-lint/current.json`**，避免七个平台 `scannerRelease=0.7.0` 触发 `VERSION_CONFLICT`；`0.8.0` 只作为 V5 证据版本。
  - P3 `build-v5-gate` 读取新的 `live-lint.json`，要求 `ok=true`、`errorCount=0`，再切两个 MCP current（`architecture-manager-mcp 3.0.1→3.1.0`、`ai-novel-platform-mcp 3.1.1→3.2.0`）。
  - P4 跑 r3 6 请求、current 切换/回退、三根只读、cockpit 只读；保存 `mcp-current-final.json`。
  - P5 全量 `npm test` + `conform` + `release-gate`；提交并 push。
- **验收标准**：重启不丢 plan；token 单用；审计 seq/prev/hash 可复算；非法 namespace 拒绝；缺审计/断链/过期不显示绿；`v5-gate.json ok=true`；两个 current 指向新版本；`switchVerified=true`、`restoreVerified=true`；live lint `errorCount=0`；四读数通过。
- **可行性/风险**：中高；风险是跨平台 runtime 读取与敏感参数泄露，已用命名空间隔离和脱敏。**改动 `nmap 1.0.1` 已发布字节不可行（违反只读）；只发 nmap 1.0.2 不能消 1.0.1 的错误；本路径是唯一非破坏闭合路径。**
- **证据**：旧路径 `V5-P1/v5-all.tap` 17/17、`V5-P2/software-lint-candidate.json` 0/0、`V5-P3/regression.tap` 2/2、`V5-P4/green.tap` 5/5、`cockpit-panel.png`；新路径 `PHASE3/v5-final/live-lint.json`（exit 0 / error 0 / 341 files / 19 warnings / reportSha256 `231bacd6…`）、`PHASE3/v5-final/v5-gate.json`（ok=true，两候选 exports/liveLint/r3/rollback 均 PASS）、`PHASE3/mcp-current-final.json`（ok=true）、`PHASE4/conform-v5/conform.json`（ok=true，614 tests / 609 pass / 0 fail / 5 skipped，digest `1d3f779b…`）；`pointer-check.json` 9/9 版本一致。
- **边界**：`repo-lint 0.8.0` 未写入 `tool/repo-lint/current.json`，七平台 `scannerRelease` 未翻；V5-A2 平台采纳波是单独决策，不在本项完成声明内。`nmap 1.0.1` 的 3 条 `note` 仍存在，但 0.8.0 checker 已按新 schema 接受，未改已发布字节。

### V6 — 证据复用与失效闭环（DONE）

- **目标**：matrix/conform/client-loop/capability-probe/resource-state 证据跨轮复用有统一六键绑定；任一变化即失效。
- **现状差距**：G-06 已由真实生产入口 probe 闭合；第二次 `reused=true`、`writePerformed=false`、同 evidencePath/SHA。
- **优先级/依赖**：P1；V2。
- **分步实施**：
  - P1 五类证据盘点、六键 Schema、覆盖清单。
  - P2 索引分类/记录/摘要、原子落盘、缺失/坏哈希/跨平台负例。
  - P3 UI 只读摘要 + onboarding probe 缓存 + 增量报告 + 缺陷回读。
- **验收标准**：完全相同绑定复用且标注 reused；任一键变化 invalidated；跨平台永不复用；缺失/损坏不假绿；受影响格数与重跑数可解释。
- **可行性/风险**：高；风险是漏掉探针实现或资源版本，已把 probe/resource 纳入六键。
- **证据**：`V6-P1/focused4.tap` 9/9、`V6-P3/probe-cache-live.tap` 6/6、全量 559/556/0/3、D-173 closed、defect digest `124f957ea3ef79da`；`PHASE1/v6-real-probe.json`。
- **边界**：`jail.checks.renderer=false` 是探针内部非 V6 判据子项，不据此宣称 renderer 级隔离已认证。

### V7 — 运行可观测性与双 run 对比（DONE-REAL-STAGE：生产 `runs:start` 已执行一个真实脚本阶段）

- **目标**：以统一 trace 关联计划、执行、检查、审计和 MCP；本地 JSONL 默认；双 run 阶段/事件/资源 diff。
- **现状差距**：G-07 的技术路径已出证；真实 plan/run 执行路径已接入 traceId/spanId/parentSpanId，`runs:start` span 来自真实的 `wf-runner` script stage；但整条 workflow 多阶段仍未统一执行，`runs:ledger` 读取 span 仍不能替代整条 workflow。
- **优先级/依赖**：P1；V3、V5。
- **分步实施**：
  - P1 定义 traceId/spanId/parentSpanId 与 run/plan/operation 关联；在现有事件链增加幂等 span 包装；建脱敏、采样、失败状态 fixture（已做）。
  - P2 写平台本地 JSONL exporter；可选 OTLP 适配器默认关闭、仅主进程经明确授权连接；测取消、异常、重启、缺父 span（已做）。
  - P3 建双 run 选择与阶段/事件/资源 diff；只读 trace 瀑布和时间/状态筛选；大数据量性能与 GUI 截图复核（已做）。
  - P4 新增 `runs:start` 通道、handler、preload、UI、真实 run 执行器；把 run 执行接入 trace；**本轮已执行一个真实 `repo-lint` script stage，run 在首 stage 后 stop**。
- **验收标准**：同一 plan/run/MCP 决策由 traceId 串联；取消/失败 span 有终态；无令牌/正文泄露；离线全本地可用；双 run diff 不推测业务成功；**本轮 `runs:start` 已执行一个真实 script stage，run span 带 runId/stageId/stageStatus；仍不得写成整条 workflow 已完成**。
- **可行性/风险**：中高；风险是重复包装导致事件翻倍、trace 过大；用幂等键、上限、本地轮换，OTLP 失败不阻断业务。P4 已以 doubao 平台真实 `repo-lint@0.7.0` 执行一个 script stage，耗时约 237 秒，exit 0；`runStatus=stopped` 是首 stage 后主动收口，不是 workflow 全阶段完成。
- **模块替换**：A001 `domain-audit`、A010 `domain-runs`、A007 `domain-plans`、A047/A048 面板；自写 JSONL 默认，OTLP Collector 为可选软件接入，renderer 不直接联网。
- **已执行证据**：P1 `test/trace.test.mjs` 先红灯 0/7，实现后 7/7；`V7-P1/green.tap`、`trace.schema.json`、`association.json`、`schema-check.stdout.txt` 显示 `SCHEMA_OK spans=7 terminal=true`。P2 `test/trace-exporter.test.mjs` 先红灯 0/5，实现后 5/5；`V7-P2/green.tap`。P3 `test/run-diff.test.mjs`、`test/trace-waterfall.test.mjs` 先红灯（两个模块均缺失），实现后 7/7；`real-run-diff.json` 使用真实 `workbuddy/20261027-executor-adoption-run-01` 与 `run-03`：阶段差异 1、事件 6→11、事件链均 ok、坏行 0，且 `businessSuccess=null`；5000 个合成 span 的瀑布构建实测约 23ms、显示上限 200；`runs-diff.png` 与 `cockpit-trace.png` 为真实源码版 Electron CDP 截图。
- **最终回归**：`V7-P3/npm-test-v7-p3-r4.tap` 578 tests / 575 pass / 0 fail / 3 skipped；`V7-P3/build-ui-final.stdout.txt` 退出码 0。中间两次全量失败分别暴露契约旧字节与应用边界白名单漏项，均已修订并保留原始 TAP。
- **边界**：P3 只读复用 `runs:ledger` / `runs:detail`；P4 新增 `runs:start`，只执行第一个已领取的 script stage，prompt stage 拒绝执行；run 在 stage 完成观测后主动 stop。trace 只读 `architecture-manager/runtime/traces`，renderer 不能指定任意目录。真实 run 证据：`<workspace-root>\doubao\runtime\runs\v7-20261115134430`（exit 0、`elapsedMilliseconds≈237712`）与 `<workspace-root>\doubao\runtime\runs\v7-trace-1794752053609`（exit 0、271681ms、`landlockAbi=3`、`stopRequested=true`）；生产 trace 见 `PHASE4/v7-trace.json`。
- **本轮生产 trace 增补**：`src/electron/operation-trace.mjs` 仅纳入 `plan:`、`runs:`、`gate:`、`transaction:`、`native-mcp:`、`onboarding:capability-probe`、`audit:`；trace 包装点已从 `registerOperations` 的 handler 移到 `ipc-router` 的统一 dispatch，否则 `runs:start` 这类声明了 backend 的操作会被 `runTask` 分流绕过。真实 Electron + 生产 `registerOperations` + 生产 preload 下，`traceId=0123456789abcdef0123456789abcdef` 产生 3 spans：`plan:defect-book-edit`、`runs:start`、`gate:cockpit`，`ok=true`、`sameTrace=true`、`statuses=["ok","ok","ok"]`；`runs:start` span 的 `runId=v7-trace-1794752053609`、`stageId=inspect`、`stageStatus=executed` 与返回结果 `run.value` 逐字一致。证据 `PHASE4/v7-trace.json`、`PHASE4/traces-v7-final/spans.jsonl`、`test/ipc-router-trace.test.mjs`（5/5，含 backend dispatch trace 回归）。
- **运行时组件重排**：`npm run build:ui` 重生成 `src/runtime/platform_defaults.mjs`（含 fast-uri 安全修补），使七平台 `bridge/manager-client/platform_defaults.mjs` 出现 1 文件/平台的 drift。用管理台既有 `node src/cli.mjs relayout --root <workspace-root>` 真实重排，`changes=7`、`backups=7`、`mismatches=[]`、`ok=true`；旧副本在 `inbox/backup/<platform>/runtime-components/2026-11-15/`，新副本 SHA-256 前 12 位 `98af37ba5ebf`。重排后 `check-runtime-drift` 的 `drifted=[]`、`ok=true`。证据 `PHASE4/v7-relayout.json`。
- **一次未成功的平台探针**：qoder 平台手动 `wf-runner 0.13.1` 的 `v7-manual-20261115-1` 已完成 `prepare`、`next` 领取 `inspect` script，但 `execute` 返回 `ENVIRONMENT_VERIFY_TIMEOUT`（qoder backend `verifyTimeoutSeconds=120`），真实 stage 未执行；随后已 stop（status stopped、stateRevision 3）。因此 V7 的成功证据只来自 doubao 平台，不是“两个平台都通过”。
- **V7 未证边界**：MCP span 是 manager `gate:cockpit` 审计读取，不是外部 MCP server 进程；plan span 是计划生成，不是 apply；run 只执行第一个 script stage 后 stop，不是整条 workflow；未覆盖全部 119 通道；本地 JSONL，不是 OTLP collector；`runs.jsx` 的启动表单只过 `build:ui`/preload 编译，未做人工 GUI 点击，生产 trace 走 Electron harness 的 IPC 调用，不是点击表单。

### V8 — UI 信息层级、a11y、计划中心与文档 IA（DONE，边界保留）

- **目标**：复杂治理信息可扫描、可键盘操作、可追踪证据；文档分类入口清晰。
- **现状差距**：G-08 的既定技术判据已闭合；仍不把自动检查夸大为完整 WCAG 或屏幕阅读器认证；shareable 档 `/reference/platforms` 实测 404，保留为边界。
- **优先级/依赖**：P1；V3；P3/P4 依赖 V7；P5 可独立。
- **分步实施**：
  - P1 统一标题层级、状态色、密度、空/错/加载态；12 视图应用同一信息层级；保存前后截图与视觉回归清单。
  - P2 键盘/焦点/label/对比度人工清单；opt-in axe；自动与人工分栏，禁止互相替代。
  - P3 PlanCenter 状态/平台/时间筛选与依赖摘要；审计锚、trace、原文链接；偏好本地保存不写回原文。
  - P4 模块组合/替换影响预览；依赖闭包、通道、写权限、回退与 trace；override 变更仍走计划确认。
  - P5 docs/reference generated-index 与 landing；保留 autogenerated 与源锁；重跑双档 C1–C11 与浏览器复核。
- **验收标准**：12 视图标题/状态层级一致；命名视图 axe critical 0；键盘/焦点人工清单全过；普通文本对比度 ≥4.5:1、关键 UI ≥3:1；计划状态忠实原文；docs 双档 PASS 11/0/0 且源锁一致。
- **可行性/风险**：中高；自动 a11y 不能证明完整 WCAG；视觉变化分视图提交、可单独回退。
- **P1 证据**：`V8-P1/green.tap` 2/2；12/12 标题和说明一致，after loading=0、after alerts=0；前后各 12 张截图、联系表和 `visual-regression.json` 已保存并人工查看。
- **P2 证据**：`axe-final-isolated.tap` 1/1，axe-core 4.14.0 的 12 视图 critical=0、serious=0；`contrast-check.json` 17 checks / 0 failures。最终 `manual-review.json` 为 12 视图、unnamedControls=0、overflowFocusFailures=0、36/36 focusVisible、Ctrl+K/Esc 正常。
- **P3 证据**：`green-final.tap` 4/4；实际读取 55 份实施表，状态只信原文、平台仅为文本提及、依赖不按顺序推断。严格 GUI 的审计锚为 `P1 -> P1`，当前过滤 0 条只证明过滤生效；trace 查询导航成功。`preferences-restart.json` 在独立 userData、正常关闭后再次启动仍为 `__missing__` / 7 行，证明偏好跨重启保持。
- **P4 证据**：`green-final.tap` 3/3；`capture-final-isolated.stdout.txt` 为 pass=true。受保护 `mech-infrastructure` 返回 PROTECTED_CORE；domain-audit 软件接入预览显示 SQLite/sql.js、`defects:verify` 写权限、118 通道和 `mutationPerformed=false`。没有应用按钮，没有实际 adapter 切换或生产 trace。
- **P5 证据**：分类测试先 0/5 红、后 5/5 绿。internal 233 HTML 页，C1–C11 PASS 11 / FAIL 0 / SKIP 0，build/source-lock/conform digest 分别为 `49b0518d3c6d` / `87fe279eec28` / `03a9c742f817`；shareable 174 HTML 页，同为 11/0/0，digest 为 `0131ed58f824` / `687199d5c691` / `39ea2bbfa310`。保留 52 项工作流详细表，shareable 的 `/reference/platforms` 实测“找不到页面”。
- **最终回归**：`V8-P5/npm-test-v8-final.tap` 为 589 tests / 585 pass / 0 fail / 4 skipped，退出码 0；`build-ui-final-r3.stdout.txt` 退出码 0、93 modules transformed。V5 后最终全量 conform 为 614 tests / 609 pass / 0 fail / 5 skipped（`PHASE4/conform-v5/conform.json`）。
- **过程与边界**：`/index` 路由冲突、误重复 internal 构建、旧 dist、测试导航/选择器、共享默认 userData 和强杀 Chromium 的失败证据均保留；最终采用 `/catalog`、独立 `--user-data-dir`、显式工作区和正常关闭复核。V8 不宣称屏幕阅读器或完整 WCAG 认证；P4 只读预览不证明真实替换；V7 的生产 trace 接入缺口不因 trace 查询入口而关闭。

### V9 — 备份、链接与文件治理（REGISTERED-DONE-LIMIT：qoder 74193 文件候选已恢复，qoder 726MB drill 已回收，全局清理未执行）

- **目标**：只读盘点、内容寻址备份、保留策略预览、真实恢复闭环；默认不删除任何现有文件。
- **现状差距**：G-09 的技术主路径已闭合；qoder 74193 个普通文件已完成内容寻址快照与隔离恢复（源/恢复 0 mismatch）；qoder 备份内三组 drill 已按“逐文件 SHA-256 重复/子集、uniqueBytes=0”回收 726,105,692 字节并清零 9 个 python 链接；阶段 6 全局删除 11 个非 registered 目录内 33 个 python 链接，删除后 nonRegistered=0；D-175/D-176 按声明范围 closed。全局 prune/delete、`manager-resources/restore-drill` 删除仍未执行。
- **优先级/依赖**：P2；无；清理另需逐项授权。
- **分步实施**：
  - P1 只读盘点备份、pyc、LX 链接、重复内容与可重建件；解析真实路径，阻断越界目标；按平台分类，不删除。
  - P2 自写快照或 restic 适配器候选；重复内容内容寻址与原子写入；保留策略 dry-run 与容量对比，不执行 prune/clean。
  - P3 隔离目录真实恢复、逐文件 SHA256 复核；仅在逐项确认后分批处理逻辑回收站候选；D-175/D-176 最终按声明范围 closed，未授权删除不执行。
- **验收标准**：默认 report-only 零删除；快照/索引/清单原子生成；已恢复范围的文件数与 SHA256 全一致；链接失败关闭；无当次授权不得清理或关闭缺陷。
- **可行性/风险**：候选与隔离恢复可行；凭据入仓、链接误判、恢复覆盖原文件由敏感扫描、失败关闭和隔离目录控制。**全局 prune 和 `manager-resources/restore-drill` 删除标记 `RETAIN-BY-POLICY`：后者是唯一恢复副本且缺 `REBUILD.json`/`wheels`，按 BP-7 保留；如将来要删，必须另立政策例外并明确接受不能按配方重建。**
- **P1 真实盘点**：七个 `inbox/backup/<平台>` 共 74,684 文件、3,893,459,077 字节、13,151 个重复组、2,054,327,431 个重复候选字节；`inventory-summary.json` 与逐平台报告/dry-run 已保存，`deletePerformed=false`。qoder 为 74,460 文件、3,393,045,477 字节、40,792 个重复候选，含 9 个指向 `/usr/bin/python3.10` 的 broken LX 链接；`qoder-links.json` 保存真实路径，单元越界链接另有负例。
- **P2 真实候选**：dsh 11 文件 / 6 对象、qoder-cn 78 文件 / 66 对象的内容寻址候选已原子生成，原件未改。完整 qoder 候选返回 `FILE_GOVERNANCE_LINK_UNSUPPORTED`，`snapshotCreated=false`，未生成半成品。合成 fixture 的 3 文件 / 2 对象只作功能证据，未冒称生产备份。
- **P3 真实恢复**：dsh 11 文件与 qoder-cn 78 文件分别恢复到隔离目录，所有 source/restored/manifest SHA-256 一致、mismatches=0；没有覆盖原目录、没有 prune/clean/delete；D-175/D-176 当时尚未关闭，最终按声明范围 closed（见下）。
- **本轮 qoder 备份清理**：`host-restore-drill` 2,853 文件、`restore-drill` 2,442 文件、`registered-restore-drill`（host 2,853 + sealed 2,428）全部与规范 `host`/`sealed` 逐相对路径、逐大小、逐 SHA-256 一致（`registered/sealed` 缺 14 个规范侧文件，uniqueBytes=0）；三树合计 726,105,692 字节已删除，规范 host/sealed 未动。qoder 备份从 3,393,045,477 降至 2,666,939,785 字节（63,884 文件）；9 个 `bin/python*` 链接清零，`wsl find -type l` 返回 0。阶段 6 又对 11 个非 registered `restore-drill` 目录删除 33 条 python 链接，`d176-after-links.txt` 0 行；全平台复扫 TOTAL=33/REGISTERED=33/PHASE2=0/NONREGISTERED=0。全备份实测 64,112 文件/3,167,402,044 字节。`manager-resources/restore-drill` 9,131 文件/364,301,949 字节按 RESTORE-VERIFIED + 缺 REBUILD/wheels 保留（uniqueRightBytes=1,736,648）。D-175/D-176 均按声明范围 closed。证据 `PHASE6/d175-final.json`、`d176-final.json`、`PHASE6/ACCEPTANCE.md`。
- **最终回归**：`V9-P3/npm-test-v9-final.tap` 为 593 tests / 589 pass / 0 fail / 4 skipped、退出码 0；`build-ui-final.stdout.txt` 退出码 0。首轮 593/586/3/4 的三项 manifest/registry/MCP 新鲜度失败已刷新生成物并聚焦 29/29，最终通过。最新模块图 78 modules / 83 DAG edges / 44 runtimeCoupling / 118 channels / 1 SCC；manager 405 exports 绑定无漂移。
- **MCP 边界**：新增 4 个 domain 导出只更新静态绑定基线；3.1.0 候选 20 个文件逐项 SHA-256 一致、未引用新函数、未切 current、未发布新配方。本轮未执行 live MCP r3 probe，不把静态基线通过写成 live probe。
- **V9 登记（2026-11-15）**：用户指定“V9 登记”，不再执行删除。最终只读 `v9-final-audit.json`：`inbox/backup` 64,112 文件/3,167,402,044 字节；唯一 `restore-drill` 9,131 文件/364,301,949 字节、`RESTORE-VERIFIED.json` 在、`REBUILD.json`/`wheels` 缺、`RETAIN-BY-POLICY`；`deletePerformed=false`、`prunePerformed=false`。登记文件 `V-TABLE-v5-V9-V10-REGISTER.md`。

### V10 — 平台原生入口与现行 11 步补证（REGISTERED-BLOCKED-AUTH）

- **目标**：按平台分别处理开放项并补齐现行 11 步证据；不能把其他平台或 CLI 自测当作原生客户端结果。
- **现状差距**：G-10；七平台独立只读差距包已生成，但本轮没有完成七台现行 11 步重跑，原生 GUI 和业务模型调用均为 0 条新鲜通过证据。
- **优先级/依赖**：P1；V5、V6；每平台还需自己的账号、客户端、登录和必要 UAC。
- **分步实施与本轮结果**：
  - P1 以真实 `readOnboardingState` / `readOnboardingThreeLayer` 逐平台回读，并按 configuration/backend/environment/providers/client/capabilities/l1-dual-cell/native/certification/governance/git 统一模板落包；保存 automatic journal 独立 SHA-256，不写平台状态。
  - P2 核对 CLI 业务模型证据：client-tool-loop 不能代替真实业务请求/响应；本轮未发起付费或真实模型调用，七台均 `PENDING-AUTH`。
  - P3 核对厂商原生界面：本轮未登录、未 UAC、未操作厂商 GUI；native auxiliary/native-pending、旧口径或缺失均不映射为 verified。
  - P4 仅在逐平台授权后重验缺失/变化项；qoder 的 `qoder/bridge/client-adapter.json` 在途修改继续排除，不覆盖。
- **真实读数**：doubao、qoder-cn 为 current-criteria 11 步且 administrative complete；native 均为 auxiliary/native-pending。dsh、zcode、qoder 为 9 步旧口径；workbuddy 为 configured-pending、10 步旧口径且 native pending；codex 无 automatic journal。七台 nativeVerified=0、cliBusinessVerified=0，所有 readback `writePerformed=false`。
- **验收标准**：每台独立 11 步包；步骤只能 passed 或如实 auxiliary；conform 0 declaredAbsent/0 unverified、矩阵 0 FAIL；native 未验证不得写 verified；业务阶段未执行不得写业务成功；缺账号/客户端时该平台 pending，V10 不得宣称七台全完成。
- **证据**：`V10-P1/<platform>.json` 七份、`V10-P1/summary.json`、`V10-P2/business-model-gap.json`、`V10-P3/native-gap.json`。
- **可行性/风险**：共享侧只读盘点已完成；真实补证受逐平台账号、厂商界面、UAC、模型额度与当次授权约束，因此整项保留 `BLOCKED-AUTH`，不能把现有 administrative complete 写成七台原生/业务验证完成。
- **V10 登记（2026-11-15）**：用户指定“V10 登记”，不再尝试登录/UAC/GUI。`V10-P1/summary.json`：7 平台、`nativeVerifiedCount=0`、`cliBusinessVerifiedCount=0`、`allReadbacksWriteFree=true`、`status=BLOCKED-AUTH`；`V10-P2`/`V10-P3` 仍 `PENDING-AUTH`。登记文件 `V-TABLE-v5-V9-V10-REGISTER.md`。

### V11 — 更新检查与自动更新（EXCLUDED）

- **目标**：检查新版本并可选自动更新。
- **现状差距**：无自动更新链、无受信签名/更新元数据/更新源。
- **优先级/依赖**：P2；V1、V4；签名与源。
- **分步实施**：P1 只读版本检查；P2 受信签名与更新元数据；P3 可选自动安装（仅签名验证通过时）。
- **验收标准**：无签名/无元数据时只读检查；自动安装失败可回滚；不把“能下载”写成“可安全更新”。
- **可行性/风险**：条件性中；本版默认排除。没有受信签名、更新元数据和更新源时，最多交付只读版本检查，不交付自动安装。

---

## 6. 模块化、替换与重组

### 6.1 总量与口径

| 指标 | 当前值 | 说明 |
|---|---:|---|
| 注册模块 | 78 | `module-registry.json` |
| 可替换候选 | 74 | `replaceable=true` |
| 受保护核心 | 4 | `entry-preload`、`mech-infrastructure`、`mech-transactions`、`packaging-config` |
| composeMode | startup 38 / ui-lazy 37 / external-adapter 3 | 启动期、UI 懒加载、外部适配器 |
| IPC 通道 | 119 | 所有通道统一 sender guard |
| DAG 边 / 环 | 83 / 0 | 装载 DAG 零环 |
| runtime coupling / SCC | 44 / 1 | 运行期耦合显式登记，不等于物理独立 |
| 面板 / 视图 | 25 / 12 | UI 组合 |
| 契约测试 | 74 contract-tested | 不等于 74 real replacement |
| pilot 替换 | 3 | `domain-runs`/`panel-runs`/`domain-git`，显式注入、生产不开启 |
| 真实替换 | 0 | `module-replacement-status.json` |

### 6.2 统一替换契约

每个替换必须同时满足：

1. **同契约适配器**：输入/输出与默认实现逐字段等价；读域用共享 fixture 对比，写域走 `plan/apply/verify/revert`。
2. **依赖闭包**：`closure` 内模块必须可装载；被依赖模块不能静默丢失。
3. **健康检查**：`health()` 返回 `{ok, code}`；失败时回退到 baseline，不把失败当成功。
4. **权限**：`permissions.write` 非空必须走事务计划、确认、应用、验证、回滚；不得通过删除依赖或放宽权限消错。
5. **回退**：替换失败只回退本批 `overrides`；默认 `overrides={}` 与基线逐字节一致。
6. **不远程加载**：`remoteLoad=false`；renderer 不从网络拉代码；CSP `connect-src none` 不放宽。
7. **可观测**：替换产生审计/证据/trace 关联；不能只改 UI 不留证据。

### 6.3 选项总表

| 类别 | 默认 | 自写实现 | 软件接入 | 影响范围 |
|---|---|---|---|---|
| 只读 domain | 保持现实现 | 本地适配器 + 同契约测试 | 本地钉版库，禁远程代码 | 查询结果、审计/证据读取、依赖闭包 |
| 写 domain | 保持事务内核 | 自写 startup adapter，必须走 plan/apply/verify | 仅在本地进程内适配，需权限与回滚 | 写入目标、权限、审计、回滚、失败关闭 |
| UI panel | 现有 panelLoader | 清单驱动 lazy loader | 本地组件包，构建时打入 | 12 视图导航、空态、面板替换、截图回归 |
| external surface | JSON/MCP/文档面 | 本地 JSON/SQLite/文件 | 版本化外部工具，只读优先 | 数据格式、哈希、导出、恢复 |
| protected core | 4 个核心不可替换 | 仅研究选项 | 不开放默认接入 | 入口、preload、打包、事务内核；默认拒绝拆卸 |

### 6.4 4 个受保护核心

| 模块 | 为什么保护 | 默认验收 | 替换选项 |
|---|---|---|---|
| `entry-preload` | preload 是 IPC 白名单与上下文隔离边界 | 拆卸/替换失败关闭；119 通道仍绑定 | 不推荐；`electron-trpc` 会重写 117 通道模型 |
| `mech-infrastructure` | 恢复语义是安全核心 | 拆卸/替换失败关闭 | 无等价；不开放默认接入 |
| `mech-transactions` | 事务/回滚是写入安全核心 | 拆卸/替换失败关闭 | 无等价；不开放默认接入 |
| `packaging-config` | 打包/签名/发布边界 | 拆卸/替换失败关闭 | Tauri 整体重写不可行；electron-forge 收益低 |

### 6.5 78 行逐模块矩阵

逐模块的“默认路径 / 自写实现 / 软件接入 / 闭包 / 通道 / 写权限 / 健康检查 / 回退”见：

- `V-TABLE-v5-MODULE-MATRIX.md`（78 行，按 8 类分组）
- `V-TABLE-v5-MODULE-MATRIX.csv`（同数据，便于筛选）

**读法**：`闭包` 越大，替换/拆卸影响越广；`写权限` 非空必须走事务计划；`external-adapter` 只能接本地钉版软件或本地文件；4 个 protected 行即使 `replaceable=false` 也必须保留健康检查和拒绝测试。

---

## 7. 多轮可行性校验

### R1：技术可行性

| 检查 | 结论 | 修订 |
|---|---|---|
| V1 fast-uri 可升级且不引入 high/critical | 可行；已用 3.1.9 锁替换并通过 release gate | 无 |
| V2 78 manifest + DAG | 可行；V9 后 83 边、44 runtime coupling、DAG 0 环、1 SCC | 不把 runtime coupling 当 DAG 环 |
| V3 74 个真实替换 | 2–3 小时/模块不现实；只能契约测试 + 分批真实替换 | 标记 `INFEASIBLE-WITHIN-BUDGET` 的“逐模块真实实现”版本；本版改为分级 |
| V4 sender guard | 可行；已修对象 guard 集成缺陷 | 不把单元证据冒称窗口级 |
| V5 持久 plan/哈希链 | 可行；候选测试通过；nmap 3 条只能靠新 checker 解 | 已发 `repo-lint 0.8.0`；不改 1.0.1、不发 1.0.2；真实 jail `errorCount=0` |
| V6 六键复用 | 可行；真实入口第二次不跑 probe | 真实 probe 生产读数另记 |
| V7 本地 JSONL + 可选 OTLP | 可行；默认离线；真实 run 执行是独立代码波次 | P4 标记 `INFEASIBLE-WITHIN-BUDGET`，不把 trace 读取当执行 |
| V8 axe + 人工 | 可行；自动不能替代人工 | 双栏保存 |
| V9 真实恢复 | dsh 11 文件、qoder-cn 78 文件隔离恢复全一致；qoder 74193 文件候选恢复 0 mismatch；726MB drill 回收；33 条非 registered 链接清零；D-175/D-176 按声明范围 closed | 默认 report-only；全局 prune 与 `manager-resources/restore-drill` 删除仍未执行 |
| V10 原生 | 七平台只读包完成；nativeVerified=0、cliBusinessVerified=0 | `BLOCKED-AUTH`；不把 administrative complete 当原生通过 |

### R2：契约/验收语义

| 冲突 | 裁定 | 复审结论 |
|---|---|---|
| V2 “依赖缺失和循环为 0” vs 44 runtime coupling / 1 SCC | 改为“装载 DAG 零环 + 运行期耦合显式登记”；不宣称原始静态导入零环 | 通过；若要求 runtime 也零环，另立解耦 P 表 |
| V3 “78 模块均可独立拆卸替换” vs 4 protected + 44 coupling | 78 模块有 composeMode/闭包/健康/回退；74 可替换只承诺契约测试；4 核心只承诺拒绝 | 通过；全量真实替换不在本预算 |
| V5 “current 不动” vs `available` 已追加候选 | 两处 `version` 未切；available 改动保留并登记为指针口径待审计 | 本版改为“0.8.0 只作证据版本，不切共享 current”，避免七平台 `VERSION_CONFLICT` |
| V6 “索引接入” vs probe cache 是独立文件 | D-173 关闭按 probe cache 六键路径；cockpit evidence-index 仍是独立只读面 | 通过；报告显式标注不是同一文件 |
| V8 “DONE” vs shareable `/reference/platforms` 404 | 不把 docs 双档 C1–C11 通过写成全站完整；保留 404 边界 | 通过；不新增判据 |

### R3：授权/环境

| 项 | 阻断 | 处理 |
|---|---|---|
| V1 push | 已由 push #1/#2/#3/#4 闭合；远端 `07fbd9d1` 与本地一致 | 关闭 `BLOCKED-NETWORK` |
| V5 live repo-lint | 旧 3 条 nmap `SW5`；不是环境 jail 缺失，而是检查器 schema 不接受 `note` | 已发 `repo-lint 0.8.0` 隔离版本；真实 jail `errorCount=0`；不切共享 current |
| V9 清理/prune/删除 | 用户“执行全部阶段”指令覆盖三组重复 drill 与 33 条非 registered 链接；`manager-resources/restore-drill` 按规则保留 | `DONE`（声明范围）；全局 prune 仍 `PENDING-AUTH`；只做有证据的精确删除 |
| V10 登录/UAC/厂商界面/真实模型调用 | 无当次授权 | `PENDING-AUTH`；每台独立，不代做 |
| V7 真实 OTLP | 无 collector/端点授权 | 本地 JSONL 先做；OTLP 默认关闭 |
| V3 真实替换 | 生产 `application.mjs` 无 adapters；overrides 空；需要代码波次 | 先做试点/分批；全量标记 `INFEASIBLE-WITHIN-BUDGET` |

### R4：复审结论

1. V1–V6 的技术主路径成立，但五类“证据边界”必须保留：V1 远端已闭合、V2 语义、V4 窗口级负例、V5 共享 current 未切（0.8.0 只作证据版本）、V6 真实生产 probe；V5 主路径已由 0.8.0 live lint + gate + 两个 MCP current 闭合。
2. V3 的“74 个逐项真实替换”若按原字面执行，超出 40 个 P 步预算；本版明确改为“74 个契约候选通过 + 真实 replacement 分批扩展”，不伪造完成。
3. V7-P1/P2/P3 的技术路径已出证，保留生产 trace 未闭环边界；P4 真实 run 执行标记 `INFEASIBLE-WITHIN-BUDGET`，不能把 ledger 读取当执行。
4. V8-P1…P5 已按既定判据完成；自动/人工可访问性不是完整 WCAG 认证，P4 只读预览不等于真实替换；shareable 平台页 404 保留边界。V9 已完成七平台只读盘点、真实候选与 dsh/qoder-cn 隔离恢复；qoder 74193 文件候选恢复 0 mismatch，726MB drill 回收、9 链接清零；阶段 6 全局 11 目录/33 链接清零，D-175/D-176 按声明范围 closed；全局生产清理未执行。V10 的七平台只读包完成，原生/业务补证保持 `BLOCKED-AUTH`。
5. V11 保持排除。
6. 本表通过 R1–R4 后作为执行版；任何新增判据不得在执行期追加，除非另立修订页。

### R5：本版最终收敛（新增）

| 议题 | 收敛结论 | 影响 |
|---|---|---|
| V5 是否切共享 `repo-lint current` | **不切**；0.8.0 仅作为 V5 证据版本，`tool/repo-lint/current.json` 仍 0.7.0 | 避免七平台 `scannerRelease=0.7.0` 触发 `VERSION_CONFLICT`；V5-A2 另立平台采纳波 |
| V5 是否发 nmap 1.0.2 | **不发**；新 recipe 不能消除 1.0.1 的 `SW5` | 不改已发布字节，不伪造绿灯 |
| V9 是否删 `restore-drill` | **不删**；唯一恢复副本，缺 `REBUILD.json`/`wheels`，按 BP-7 保留 | 删除需另立政策例外，不在本表 |
| V3 是否一次性 74 真替换 | **不做**；契约层保留，真实替换分批 | 标记 `INFEASIBLE-WITHIN-BUDGET`，避免几十个 P 步伪装成 7 步 |
| V7 是否补 `runs:start` | **已补**；2026-11-16 另补确认、取消、清理与边界校验 | 保持 `DONE-REAL-STAGE`，只证明首 script stage，不证明整条 workflow |
| V10 是否可由助手代办 | **不可**；需逐平台登录/UAC/GUI/模型授权 | 保持 `BLOCKED-AUTH` |
| V8 是否宣称完整 WCAG | **不宣称**；自动 + 人工只证明检查范围 | 保留边界，不新增“屏幕阅读器认证”判据 |

**不可行项标记汇总**：

| 标记 | 对象 | 理由 |
|---|---|---|
| `INFEASIBLE-WITHIN-BUDGET` | V3 全量 74 真实替换 | 2–3 小时/模块，几十个 P 步，超出本轮预算 |
| `BLOCKED-MODEL-HOST` | V7 整条 workflow 多阶段/prompt 执行 | prompt 归 host，需真实模型/会话；管理台只执行首 script stage |
| `INFEASIBLE-BY-POLICY` | 改 nmap 1.0.1 已发布字节 | 违反“已发布版本只读” |
| `INFEASIBLE-BY-POLICY` | 只发 nmap 1.0.2 消 1.0.1 错误 | 新版本不改变旧版本字节 |
| `RETAIN-BY-POLICY` | V9 全局 prune / 删唯一 restore-drill | BP-7 不可重建件保留；需政策例外 |
| `BLOCKED-AUTH` | V10 原生/业务补证 | 需用户逐平台登录/UAC/GUI/模型授权 |
| `RESOLVED-BY-0.8.0` | V5 旧共享 lint 版本阻断 | `repo-lint 0.8.0` 真实 jail 出 `errorCount=0`；旧阻断已解除；共享 current 未切，保留为边界 |
| `EXCLUDED` | V11 自动更新 | 无受信签名/更新源；只读检查也不在本轮 |

---

## 8. 执行队列

| 顺序 | 项 | 入口 | 完成判据 | 当前状态 |
|---|---|---|---|---|
| 1 | V5-P1 发布 repo-lint 0.8.0 | `tool/repo-lint/versions/0.8.0` 新目录 | 新目录 manifest/workflow/VERSION/SOURCE/SHA256SUMS 一致；不改 0.7.0 字节；不切 current | `DONE`（46 文件、45 sums、0 mismatch） |
| 2 | V5-P2 真实 live lint | `PHASE3/v5-final/live-lint.json` | `exitCode=0`、`errorCount=0`、`checkedFiles>0`、`reportSha256` 可回读 | `DONE`（exit 0 / error 0 / 341 files / sha `231bacd6…`） |
| 3 | V5-P3 v5 gate + MCP current | `PHASE3/v5-final/v5-gate.json`、`mcp-current-final.json` | `ok=true`；r3 6 请求；rollback switch/restore 均 true | `DONE`（ok=true；current 3.1.0/3.2.0） |
| 4 | V5-P4 回归 + 提交 | `npm test`、`npm run conform`、`npm run release-gate` | 0 fail；四读数；HEAD/远端一致 | `DONE`（conform 614/609/0/5；release-gate-v5-postpush ok=true；commit `07fbd9d1`；push #4 `004a4340..07fbd9d1`） |
| 5 | V3 试点/分批 | `docs/module-replacement.md`、`module-overrides.json` | 1 领域 + 1 UI + 1 写域真实 adapter 注入、健康、回退、截图 | `DONE-PILOT`（4 pilot；0 生产整模块替换；全量 `INFEASIBLE-WITHIN-BUDGET`） |
| 6 | V7 P4 真实 run | `register-operations.mjs`、`operations.json`、`runs.jsx` | `runs:start` 真实执行 + 确认/取消/清理 + trace 终态 | `DONE-REAL-STAGE`（首 script stage；多阶段 `BLOCKED-MODEL-HOST`） |
| 7 | V9 全局 prune | `file-governance.mjs` | 需新增删除 API + 逐项授权 + 可回滚快照 | `RETAIN-BY-POLICY` |
| 8 | V10 逐平台补证 | `V10-P1`、七平台 bridge | 每台 11 步 + native + 业务回执 | `BLOCKED-AUTH` |

**执行原则**：V5-P1→P4 已端到端闭合；V3/V7 只做已写明的试点/分批，不把 `DEFERRED` 写成完成；V9 只做 report-only/精确删除；V10 只做只读回读。V5 已完成，后续 V3/V7/V9/V10 的新增动作必须另立 P 表，不追加到本表判据。

---

## 9. 提交与执行边界

- 本文件是 **V5 更新版**；不覆盖 `V-TABLE-v4.md`，不覆盖 `V-TABLE-v2.md`。各阶段真实退出码、TAP、截图、哈希或 JSON 报告见 `execution-v2`。
- 最新全量 conform（V3/V7 后）：`PHASE4/conform-v7-final/conform.json` `ok=true`、`sourceStable=true`，**618 tests / 613 pass / 0 fail / 5 skipped**，Node v24.18.0，digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`；lint/preload/runtime-drift/governance-drift 全 `ok=true`。
- 最终串行 conform（V5 后、文档收口后）：`PHASE4/conform-v5b/conform.json` `ok=true`、`sourceStable=true`，**614 tests / 609 pass / 0 fail / 5 skipped**，Node v24.18.0，digest `1d3f779ba9181243e16b4610752a09dfbf9e83daa44018a92c5289ae96de673c`；`PHASE4/conform-v5/conform.json` 与 `PHASE4/conform-final/conform.json` 同读数作为历史基线。`conform-final-pathfail` 为直接启动 node 时 PATH 缺 Git 的 92 条环境假失败，已保留；`conform-r3`（宿主崩溃）与 `conform-r3b`（提交内存耗尽 16 条假失败）保留为失败现场。
- 旧基线 conform `593 tests / 589 pass / 0 fail / 4 skipped`、digest `0f21db825a08f8b3b027dfb4ee6f42a67dccbeeaba97814458ba987c12975c93` 仅作历史对照。
- V1 本地 commit `0991810f7c2c1eff77156b5608132c75a20f098b` 保留；后续 200 文件已一起提交为 `3a7c1e3bad6508a3ad271b83821752aebf2c0bd8`；阶段 0–4 提交 `2d1b9cfaaa284a70ced492fe8f8cd20514e7ec91`；阶段 6 治理提交 `9de7c4d277f6cc45b29f38e0de760c2120a7589c`；`_connector` 指针修复提交 `004a43405c221cab36360c39eca918963c382bac`（1 file, +2/-1）；V5 证据版本与 V 表提交 `07fbd9d1474250093e206c9214300cc9315bc07c`；第五次收口提交 `0f89eacabc3330d88dab15e92594babf9fac27e2`。未 amend、未跳过 hooks。
- 推送：`3a7c1e3b..2d1b9cfa`、`2d1b9cfa..9de7c4d2`、`9de7c4d2..004a4340`、`004a4340..07fbd9d1`、`07fbd9d1..0f89eaca main -> main`，均经 `127.0.0.1:7897`、HTTP/1.1、`http.sslBackend=openssl`，未强推、未 amend。第五次后 `release-gate-v5-postpush2.json` `ok=true`、HEAD `0f89eaca`、ahead/behind 0、remoteConsistent=true、waiting=[]。
- 工作树现含三组既有排除项（` M qoder/bridge/client-adapter.json`、` M zcode/bridge/software-gateway-config.json`、`?? software/PacketTracer 8.0/`），以及本轮 V3/V7 源码/测试/模块生成物/文档、7 平台 `bridge/manager-client/platform_defaults.mjs`（`relayout` 备份在 `inbox/backup/<platform>/runtime-components/2026-11-15/`）、`qoder-cn/runtime/maintenance/...` 证据；均未暂存、未提交。
- `qoder-cn/runtime/` 被根仓忽略；V5 表、矩阵、CSV、HTML 与 CHECK 已复制并提交到 `architecture-manager/docs/v-tables/`；执行台账与真实恢复证据仍只以本地文件交付，不伪称已进入根 Git。
- V9 最终只读盘点：`PHASE6/v9-final-audit.json`，`inbox/backup` 64,112 文件 / 3,167,402,044 字节；`manager-resources/restore-drill` 9,131 文件 / 364,301,949 字节，`RESTORE-VERIFIED.json` 存在、`REBUILD.json` 与 `wheels` 缺失，`RETAIN-BY-POLICY`；未执行全局 prune、未删除。
- V3 真实层：`module-replacement-status.json` 74 contract-tested / 3 pilot / 0 real replacement / 4 protected；三个显式 pilot adapter（`domain-runs`/`panel-runs`/`domain-git`）已在 `PHASE5/v3-pilot.json` 真实激活、健康、读等价与 git 提交/回退；生产 `application.mjs` 仍不注入 adapters、`module-overrides.json` 仍空，74 个全量真实替换按 `INFEASIBLE-WITHIN-BUDGET` 保留，不冒充。
- 不能在 V7–V10 中顺手修改已发布共享仓字节；候选版本另立目录。
- 任何无法完成项必须保留 `BLOCKED-*` / `INFEASIBLE-*` / `EXCLUDED-*` 与证据路径，不得用绿行替代。
- **执行授权边界**：用户“允许执行代表我同意 V 表上的所有方案”覆盖本表已写明的可行 P 步；不覆盖 `INFEASIBLE-*`、`EXCLUDED-*`、`BLOCKED-AUTH` 项，也不覆盖需要新增政策例外或用户逐平台登录的项。执行期不得把 `DEFERRED` 自动升级为“已完成”。

## 10. V5 执行结果（2026-11-15）

| 项 | 结果 | 证据 |
|---|---|---|
| V5-P1 `repo-lint 0.8.0` | `DONE`：46 文件、45 条 sums、`mismatches=[]`；0.7.0 的 45 条 sums 全部未变；只新增 `verify.files[].note`；版本字段全 0.8.0 | `tool/repo-lint/versions/0.8.0`、`PHASE3/build-v5-final-release.py` |
| V5-P2 真实 jail live lint | `DONE`：`exitCode=0`、`errorCount=0`、`warningCount=19`、`checkedFiles=341`、`reportSha256=231bacd6…`；三根只读、共享写探针 denied；`elapsedMilliseconds=243639` | `PHASE3/v5-final/live-lint.json`、`.../reports/repository-health.json` |
| V5-P3 gate + MCP current | `DONE`：`v5-gate.json ok=true`；两个候选 `exports/liveLint/r3/rollback` 全 PASS；current 切 3.1.0/3.2.0；`switchVerified=true`、`restoreVerified=true` | `PHASE3/v5-final/v5-gate.json`、`PHASE3/mcp-current-final.json` |
| V5-P4 全量回归 | `DONE`：`PHASE4/conform-v5b/conform.json ok=true`、`sourceStable=true`、614 tests / 609 pass / 0 fail / 5 skipped、digest `1d3f779b…`；`release-gate-v5.json ok=true` | `PHASE4/conform-v5b/conform.json`、`PHASE4/release-gate-v5.json` |
| 共享 `tool/repo-lint/current.json` | 保持 0.7.0；0.8.0 仅作 V5 证据版本；V5-A2 平台采纳波未启动 | `tool/repo-lint/current.json` |

**结论**：V5 主路径已闭合，状态由 `BLOCKED-BY-SHARED-LINT-VERSION` 改为 `DONE`；唯一保留边界是“共享 current 未切”，这是 V5-A2 的独立决策，不影响 V5 自身的 live lint / gate / MCP current / 全量回归判据。

---

### 参考来源（本轮检索）

- Electron Security：<https://www.electronjs.org/docs/latest/tutorial/security>
- Electron Context Isolation：<https://www.electronjs.org/docs/latest/tutorial/context-isolation>
- MCP Security Best Practices：<https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices>
- OWASP MCP08:2025：<https://owasp.org/www-project-mcp-top-10/2025/MCP08-2025%E2%80%93Lack-of-Audit-and-Telemetry>
- MCP 审计建议（Sim）：<https://www.sim.ai/library/mcp-security>
- 模块化 monolith 契约边界：<https://developersvoice.com/blog/dotnet/building_plugin_ready_modular_monolith/>
- 模块可替换性白皮书：<https://modular-architectures.com/whitepaper-pt.html>
- OpenTelemetry Trace Context：<https://opentelemetry.io/docs/specs/otel/compatibility/logging_trace_context/>
- 备份 3-2-1：<https://www.breachroad.com/en/blog/backup-strategy-3-2-1/>
- 恢复检查：<https://hometechops.com/guides/backup-restore-check>
- WCAG/axe：<https://developer.chrome.google.cn/docs/devtools/accessibility/reference/>、<https://developer.mozilla.org/zh-CN/docs/Learn_web_development/Core/Accessibility/Tooling>
