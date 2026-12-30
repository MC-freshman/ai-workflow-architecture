# 外部实践对照与差距清单（GAP-ANALYSIS-v6）

- 日期：2026-11-16（Asia/Shanghai）
- 基线：`<workspace-root>`，Git HEAD `0f89eaca`；V3/V7 与 V 表存在未提交在途改动。
- 范围：项目架构 + `architecture-manager` 管理台 + 本地运行/软件调用面。
- 方法：官方文档、标准或权威项目文档优先；每条差距同时给出「外部要求 + 盘上证据 + 对比结论」。
- 边界：外部资料只作对照，不自动成为本架构的实施指令；本文不修改任何代码、配置或共享仓，也不替任何平台申报接入完成。

## 0. 结论速览

共 16 项差距：**P0 4 项、P1 7 项、P2 5 项**；另有 7 项已对齐，不应误判为缺口。

| 优先级 | 差距 | 处理波次 |
|---|---|---|
| P0 | G-01 执行同意、G-02 取消/清理、G-03 执行边界、G-04 软件网关隔离 | 先修，未修前不宜继续扩大真实执行面 |
| P1 | G-05 状态语义、G-06 模块生产替换、G-07 trace 因果、G-08 MCP 审计字段、G-09 供应链来源、G-14 跨平台续跑、G-15 V 表一致性 | 可信度与可维护性 |
| P2 | G-10 `file://`、G-11 新面 a11y、G-12 备份闭环、G-13 安全更新、G-16 扫描器采纳 | 维护期/政策项 |

## 1. 外部来源登记

| 编号 | 来源 | 关键要求 | 版本/状态 |
|---|---|---|---|
| S1 | [Electron Security](https://www.electronjs.org/docs/latest/tutorial/security) | contextIsolation / sandbox；严格 CSP；验证所有 IPC sender；避免 `file://`，优先自定义协议；不向不可信内容暴露 Electron API | Electron 官方文档 |
| S2 | [MCP Security Best Practices](https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices) | 本地 MCP server 可执行任意代码；一键配置前必须展示确切命令、说明风险并取得明确同意；运行在受限文件系统/网络的沙箱中 | Version 2026-07-28 |
| S3 | [MCP Local Server Security](https://modelcontextprotocol.io/docs/tutorials/security/local-server-security) | 本地 server 是普通 OS 进程，不是协议沙箱；stdio 是同一信任域；同意只解决“装什么”，隔离决定“做错时的代价”；按 server 发窄凭据、限制 FS/egress、保留审计 | 2026-07-28；最后修改 2026-10-05 |
| S4 | [MCP Logging](https://modelcontextprotocol.io/specification/draft/server/utilities/logging) | Logging 自 2026-07-28（SEP-2577）弃用；新实现 SHOULD NOT 采用；stdio 改用 stderr，结构化可观测性转 OpenTelemetry | Draft，已弃用 |
| S5 | [OWASP MCP08:2025 – Lack of Audit and Telemetry](https://owasp.github.io/www-project-mcp-top-10/2025/MCP08-2025%E2%80%93Lack-of-Audit-and-Telemetry) | 结构化、集中化日志；记录 timestamp / agent_id / session_id / tool_invoked / parameters / schema 版本；trace 全链路关联；HMAC/SHA-256 + append-only；异常告警 | OWASP 2025 |
| S6 | [OpenTelemetry Traces](https://opentelemetry.io/docs/concepts/signals/traces/) | Trace 由共享 `trace_id` **加上** `parent_id` 层级构成；仅共享 traceId 只能归组，不能证明父子因果；跨进程需传播 Span Context | 官方文档，最后修改 2026-01-14 |
| S7 | [Node.js child_process v26.13.1](https://nodejs.org/api/child_process.html) | `signal` 约等于对直接子进程 `kill`；`timeout` 只作用于直接子进程；孙进程不保证终止；Windows 无统一进程树回收，需 Job Object / `taskkill /T`；`shell:false` 更安全 | v26.13.1 |
| S8 | [Backstage Frontend System Architecture](https://backstage.io/docs/frontend-system/architecture/index) | 应用只负责接线；功能由 extensions/plugins 提供；extension overrides 以高优先级替换单个扩展；Utility API 实现本身也可被覆盖 | Backstage 官方 |
| S9 | [Backstage Architecture Overview](https://backstage.io/docs/overview/architecture-overview/) | 插件提供实际功能；extension overrides 可替换插件中的单个扩展或新增扩展；插件间通过扩展、Utility API、路由组合 | Backstage 官方 |
| S10 | [WCAG 2.2](https://www.w3.org/TR/WCAG22/) | 键盘可操作；焦点可见；状态消息可被辅助技术程序化感知；颜色不能是唯一信息手段；自动化工具不能替代人工验收 | W3C Recommendation 2024-12-12 |
| S11 | [CISA – Back Up Government Data](https://www.cisa.gov/audiences/state-local-tribal-and-territorial-government/secure-us-sltt/back-government-data) | 3-2-1 备份；至少 1 份离线；加密；定期测试完整/部分恢复；至少可回滚 7 天 | CISA 官方 |
| S12 | [SLSA v1.2 Build Provenance](https://slsa.dev/spec/v1.2/build-provenance) | `builder.id` 标识可信构建平台；`externalParameters` 不可信、下游必须验证；`resolvedDependencies` 记录依赖摘要；消费者只接受特定 signer–builder 配对 | Approved，2026 |
| S13 | [Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater) | 更新源需 `setFeedURL`；macOS 强制签名；可用 `sha256` + `size` 在解包前拒绝篡改/不完整下载；Windows 按 MSIX/Squirrel 选择更新器 | Electron 官方文档 |

## 2. 已对齐、不应误判为差距

| 外部要求 | 盘上证据 | 结论 |
|---|---|---|
| Electron contextIsolation / sandbox / nodeIntegration=false | `src/electron/window.mjs:8-10` 三项均正确开启 | 已对齐 S1 #3/#4 |
| 严格 CSP、禁止远程内容 | `src/electron/security-policy.mjs:3`：`default-src 'none'; script-src 'self'; connect-src 'none'`；`window.mjs:23` 拒绝新窗口并限制导航 | 已对齐 S1 #7/#13/#14 |
| 验证所有 IPC sender，不暴露原始 `ipcRenderer` | `sender-guard.mjs:18-36` 校验窗口、sender、主 frame、URL；`preload.cjs` 只暴露具名函数 | 已对齐 S1 #17/#20；已有真实第二窗口/销毁 frame 负例 |
| 内容完整性与逐文件哈希 | 三仓 `SHA256SUMS`、`run-lock.resources[].manifestSha256/contentManifestSha256`、`SOURCE.json` | 内容寻址强于普通“有哈希”；不等于 SLSA 构建来源证明 |
| 审计链不可静默篡改 | `events.jsonl` 的 `sequence/previousRevision/previousEventSha256/eventSha256`；审计 `open→append→fsync→close` | 与 OWASP append-only + 哈希链方向一致；字段覆盖不足（G-08） |
| UI 模块懒加载、统一空态 | `ViewRenderer.jsx:10-16` 动态 import；`:39-58` Suspense/错误边界；`panel-loaders.mjs` 全本地 loader | 与“按需加载、本地组件”一致；不等于生产可替换（G-06） |
| 备份先证明重复再删除 | V9 的 qoder 74,193 文件恢复 0 mismatch、726MB 逐文件哈希重复回收、唯一 `restore-drill` 保留 | 与 CISA 测试恢复/离线副本方向一致；覆盖范围有限（G-12） |

## 3. P0：继续执行前必须先修

### G-01 真实执行缺少显式同意与危险动作分层

- **外部要求**：S2 要求本地 server 一键配置前展示确切命令、说明这是在本机执行代码、取得明确批准、允许取消；S3 指出本地进程以用户权限运行，同意只是第一道门。
- **盘上现状**：
  - `architecture-manager/src/renderer/panels/runs.jsx:69-96` 的 `start()` 直接调用 `api.startRun`，没有确认对话框，也没有展示 runner、命令、隔离档位或影响范围。
  - `runs.jsx:98` 面板标题仍写“运行台账（只读）”，`:103` 同一面板提供“启动真实运行（写入平台 runtime）”。
  - `src/app/command-api.mjs:1` 声明“Mutating operations always return a plan or pass through plan → apply → verify”，但 `:48` 的 `startRun` 是直接命令；`src/app/operations.json:319-324` 的 phase 是 `command`。
- **对比结论**：sender guard 只能证明“消息来自主窗口”，不能证明“用户知道自己在执行什么”。当前是单击即执行，目标、版本、参数由 renderer 自由填写。
- **影响**：误触即写入平台 runtime；被攻陷的 renderer 可借合法通道触发任意已声明 workflow 的脚本阶段。
- **处置**：P0。独立“危险写操作”区域 + 明确确认 + 展示 runner/平台/版本/首阶段/写入位置；确认不能替代路径与权限校验。

### G-02 取消、超时、停止失败与进程树回收语义不足

- **外部要求**：S7 说明 `signal` 的 abort 约等于对直接子进程发 `killSignal`；`timeout` 只针对直接子进程；Linux 孙进程不会随父进程被杀，Windows 没有统一进程树回收承诺，需要 Job Object / `taskkill /T`；`shell:false` 是避免注入的基本面。
- **盘上现状**：
  - `src/domains/runs/execute.mjs:55-65` 用 `execFile`；`:125-137` 声明了 `signal`，但从未创建 `AbortController`，`registerCancel` 的 `signal?.abort()` 实际是空操作。
  - `src/runtime/task_worker.mjs:23-30` 只给 `runPlatformCheck`、onboarding、software health 注入 `onProgress/registerCancel`，没有给 `startRun` 注入；`:16-18` 的通用取消还会按 `platformId` 调 `cancelOnboarding`，可能误停同平台无关任务。
  - `execute.mjs:171-198` stop 失败仍可能返回 `ok:true`；`:199-200` 异常路径没有 best-effort stop。
  - `runs.jsx:110` 把所有失败统一显示为“未执行”，但 prepare/next 可能已写入，脚本也可能已运行但非零退出。
- **对比结论**：当前没有可靠的“整体 deadline、取消、进程树回收、stop 成功判定”。
- **影响**：资源泄漏、后续 run 被 `RESOURCE_BUSY`/revision 冲突挡住、审计结果与真实状态不一致。
- **处置**：P0。复用 `runOwnedProcess`/`job_controller.py` 的 Job Object 能力；给 `startRun` 注入取消；全链统一 deadline；只有 `stage exit 0 + processTreeEnded + stop ok + final state=stopped` 才返回成功。

### G-03 执行边界、路径与输入校验不足

- **外部要求**：S3 把本地 server 视为不可信代码：只授予恰好必要的权限；文件系统给最窄根目录、尽量只读；不需要网络就断网；凭据按 server 单独发放，不继承 shell。S7 强调 `shell:false`、参数数组、环境变量大小写与 `PATH` 的坑。
- **盘上现状**：
  - `execute.mjs:21-35` 对 `bridge.json` 的 `python/release/config` 只做 `existsSync`，不校验是否位于平台 runtime / 共享 tool 的允许根，也不校验文件类型；`runner.enabled` 缺失时视为启用。
  - `execute.mjs:98-105` 的 `runsRoot` fallback 存在重复拼 `runId` 的路径 bug；`:121-123` 的 `assertNotPathEscaped` 是死代码，且仅检查 `..`，不足以处理 junction/symlink。
  - `execute.mjs:51-53` 把完整 `process.env` 交给 runner；`:46` 自动 runId 只有秒级时间戳，同秒并发可能碰撞。
  - `execute.mjs:159-160` 遇到 prompt stage 直接返回，没有 stop 已 prepare/claim 的 run。
- **对比结论**：当前执行器把“工作区配置”当作可信输入。一旦工作区或 bridge 被篡改，执行器会按配置启动任意 Python/CLI，并继承主机凭据。
- **影响**：命令执行面扩大、凭据可能进入子进程、路径逃逸、同秒 run 冲突、prompt 阶段留下活动 run。
- **处置**：P0。补 realpath/允许根校验、`runner.enabled===true` 强制、固定 `runsRoot`、runId 用 UUID、最小环境白名单、stageId 校验、prompt/非 script 一律 best-effort stop。

### G-04 本地软件网关/连接器缺少 OS 级隔离

- **外部要求**：S3 将容器/沙箱/VM列为最高杠杆缓解措施；stdio 不是沙箱；配置级 allowlist 只是“协作式边界”，真正强制来自隔离层；S2 同样要求本地 server 在受限文件系统、网络和权限下运行。
- **盘上现状**：
  - `software/_gateway/versions/1.0.1/manifest.json:28-34` 明确并发锁作用域是 `platform-internal`，没有声明 OS 级沙箱。
  - `software/_gateway/versions/1.0.1/gateway.py:119-140` 对 cli-wrapper/mcp-stdio 直接 `subprocess.run([interpreter, body, '--tools'], ...)`，没有指定隔离环境、文件系统根或网络限制；子进程默认继承父进程环境。
  - `software/_connector/versions/1.0.8/manifest.json:48-51` 的 attestation 是 `snapshot-only`：只证明“声明 + 快照冻结 + 本体存在且哈希匹配”，不证明本体真的宣告过该能力。
- **对比结论**：当前软件面主要是“配方解析 + 哈希校验 + 协作式 profile 限制”，不是 OS 隔离。对于第三方 CLI/MCP 本体，这属于“信任来源 + 用用户权限运行”。
- **影响**：恶意或被投毒的本体可读取用户环境、文件、网络；profile 的 `hosts/pathRoots/ports` 不能阻止直接 `open()`/`requests`。
- **处置**：P0/P1。短期至少做子进程环境白名单、工作目录/文件根限制、无网络声明与 egress 记录；中期将第三方本体放入容器/独立账户/沙箱，或明确只接受已审核来源并在平台侧登记为“无 OS 隔离”的例外。

## 4. P1：影响可信度与可维护性

| 编号 | 差距 | 外部依据与要求 | 盘上证据 | 对比结论 / 影响 |
|---|---|---|---|---|
| G-05 | 运行状态文案与真实结果不一致 | S10：4.1.3 状态消息必须可程序化感知；1.4.1 颜色不能是唯一信息手段。S5：审计需记录尝试与结果 | `runs.jsx:98` 标题“只读”、`:103` 提供真实写入；`:110` 所有失败统一“未执行”；成功不检查 `stopped` | 用户会把“已 prepare / 脚本已跑但失败 / stop 失败”误读为“未执行”；状态不能只靠绿/红 pill |
| G-06 | 78 模块“可独立拆卸/替换/重组”仍停留在契约与试点 | S8/S9：extension overrides 是一等机制，可替换单个扩展；应用只负责接线；插件可独立组合 | `src/app/module-replacement-status.json:4-17`：74 contract-tested / 3 pilot / 0 real；`src/electron/application.mjs:35` 未传 adapters；`src/app/module-overrides.json:4` 为空；`src/app/command-api.mjs:48` 与 `src/runtime/task_worker.mjs:11-12` 仍是静态调用 | 当前是“注册表 + 本地 lazy loader + 契约候选”，不是生产可替换；写域/领域调用不会因 override 改变 |
| G-07 | trace 只有同一 traceId，没有父子因果与跨进程传播 | S6：trace 由 `trace_id` 和 `parent_id` 构成；仅 traceId 不能证明调用链；跨进程要传播 Span Context | `src/electron/operation-trace.mjs:39-52` 创建 span 不设 parent；V7 的 3 个 span `parentSpanId` 全为 null；`trace.mjs` 没有上下文注入/提取 | 只能证明“同一会话发生过这些操作”，不能证明 plan → run → MCP 的因果链；MCP 进程侧完全未关联 |
| G-08 | MCP/审计遥测未达到结构化最低契约 | S5：必备 timestamp / agent_id / session_id / tool_invoked / parameters / schema；S4：MCP Logging 已弃用，改 stderr 或 OTel；S2/S3：记录 server 身份、工具、结果 | `events.jsonl` 有 seq/prev/hash，强于普通日志；但 MCP facade 没有统一 agent/session/tool/schema 字段；`audit` 只覆盖 manager 读取，不是外部 MCP server 全链路 | 审计链“可验篡改”但“不可完整回答谁在何时调用了哪个 server 的哪个工具”；不满足 S5 的最小字段集 |
| G-09 | 内容哈希不等于构建来源证明 | S12：需要 `builder.id`、`buildType`、`externalParameters`、`resolvedDependencies`、signer–builder 配对；消费者必须验证 | 三仓 `SHA256SUMS`、`SOURCE.json`、run-lock 双哈希很强；但无签名 attestation、无 builder 身份、无持续 SBOM；`release-gate` 的 SBOM/audit 是可选步 | 可证明“字节没变”，不能证明“由谁在什么环境构建”；供应链攻击面仍靠人工审计 |
| G-14 | 跨平台续跑未实测，handoff 机制缺少运行证据 | 内部 BP-4；S6 仅辅助说明“跨进程关联不能只靠 traceId”，不能替代 handoff | `wf-runner` 已有 `handoff.py` 与 `handoff-bundle/v1`；但盘上没有 A 平台导出→B 平台导入的完整 run 证据；七平台配置/能力也不完全对齐 | 机制存在，但“换客户端几乎无痛继续”仍是设计声明；没有跨平台演练就不能写成已满足 |
| G-15 | V 表与盘上事实不一致，影响最终交付可信度 | 内部治理；无直接外部标准（这是本项目自己的“单一事实源”要求） | 复审发现 `V-TABLE-v5.md:121/156` 仍写“没有 runs:start”，与 `src/electron/register-operations.mjs:209-211` 冲突；V9/V10 状态多处混用；HTML 与 MD 的 `domain-runs` 通道数不一致（2 vs 3） | 最终 V 表必须重写/校订；否则“完成”声明不可审计，属于治理缺陷而非功能缺陷 |

## 5. P2：维护期/政策项

| 编号 | 差距 | 外部依据 | 盘上证据 | 结论 |
|---|---|---|---|---|
| G-10 | 仍使用 `file://` 加载应用页面 | S1 #18：避免 `file://`，优先自定义协议；file:// 页面拥有更宽的本机文件访问 | `src/electron/window.mjs:16-18` 使用 `loadFile`；sender guard 也要求 `file://` | 有 CSP + sandbox + 本地内容缓解，但不是官方首选；迁移到自定义协议需同步 sender guard/构建/CSP，P2 |
| G-11 | 新增运行执行面未重新做可达性验收 | S10：键盘、焦点、状态消息、对比度；自动工具不能替代人工 | V8 的 a11y 证据在 `runs:start` 写入面加入之前；当前 `runs.jsx` 新增表单、按钮、状态 pill，未看到对应的键盘/焦点/状态消息复核 | 不是“已失败”，而是“新面未覆盖”；P2，随 UI 修复一起补 |
| G-12 | 备份恢复只覆盖声明范围，不是全平台闭环 | S11：3-2-1、离线、定期完整/部分恢复、至少 7 天回滚 | V9 已做 qoder 74,193 文件恢复 0 mismatch、726MB 重复回收；唯一 `restore-drill` 9,131 文件/364MB 缺 `REBUILD.json`/`wheels`，按 BP-7 保留；未做七平台全量恢复 | 当前是“部分演练 + 明确保留”，不能写成“所有备份已可恢复”；P2/政策项 |
| G-13 | 无安全自动更新链 | S13：feed URL、签名、sha256/size、平台更新器 | V11 明确 `EXCLUDED`；无受信更新源/签名元数据 | 保持排除是正确的；只读版本检查也要先有可信元数据，P2 |
| G-16 | `repo-lint 0.8.0` 只是证据版本，未抬共享指针 | 内部发布/采纳规则（BP-1/BP-3），无直接外部标准 | `tool/repo-lint/current.json` 仍 0.7.0；七平台 `scannerRelease` 仍 0.7.0；V5-A2 未启动 | 发布≠采纳；需要单独的共享仓发布与七平台配对改动 P 表，不并入本轮执行 |

## 6. 跨项结论

1. **Electron 壳层不是主要风险面**：contextIsolation、sandbox、CSP、sender guard、preload 白名单都已对齐官方清单；风险已转移到“管理台启动本地 runner / 本地软件本体”这一执行面。
2. **本地执行是本轮最大的差距簇**：G-01～G-04 都指向同一件事——当前把“本机工作区/配方”当成可信输入，缺少用户同意、最小权限、进程树回收和 OS 隔离。官方 MCP 本地安全文档的结论很直接：stdio 不是沙箱，同意不等于隔离。
3. **模块化已有骨架，但生产替换未完成**：Backstage 的 extension override 说明“替换单个扩展”是成熟做法；本项目已有 registry、manifest、lazy loader、组合根，但生产 `application.mjs` 不注入 adapters，领域调用仍静态绑定。差距在“接线与契约语义”，不是缺少设计。
4. **可观测性当前是“强审计链 + 弱因果链”**：events 的 seq/prev/hash 很好，但 trace 只有同一 traceId 的 root spans，MCP 没有进程级关联；按 OTel 定义，这不能证明 plan→run→MCP 的父子关系。
5. **供应链是“内容可验证”，不是“来源可验证”**：SHA256SUMS 能防止字节被改，但不能证明构建者/构建环境；SLSA 的 `builder.id`、签名 attestation、持续 SBOM 仍缺。
6. **备份/更新/跨平台续跑属于“有机制、缺演练/缺授权”**：不应为了凑绿而删除唯一恢复副本或上线未签名更新；应保留 `RETAIN-BY-POLICY` / `EXCLUDED` / `BLOCKED-AUTH` 的如实状态。

## 7. 对 P 表的输入

| 波次 | 覆盖差距 | 目标 |
|---|---|---|
| P0 执行安全 | G-01、G-02、G-03、G-04 | 先让 `runs:start` 与本地软件调用“可同意、可取消、可清理、可边界校验” |
| P1 可信度 | G-05、G-06、G-07、G-08、G-09、G-14、G-15 | 修 UI 状态语义、模块生产接线、trace 因果、MCP 审计字段、供应链证据、跨平台演练、V 表一致性 |
| P2 维护期 | G-10、G-11、G-12、G-13、G-16 | 自定义协议、可达性复验、备份闭环、安全更新、共享扫描器采纳；不阻塞当前交付 |

## 8. 本轮边界

- 本文只做外部对照与差距判断，不修改任何代码、配置、共享仓或平台状态。
- 未重新执行 `npm test`、`conform` 或真实 run；文中“盘上证据”指当前文件内容与已存在证据，不代表本轮重新实测。
- 外部资料只作对照；是否实施、何时实施由后续 P 表与用户授权决定。
