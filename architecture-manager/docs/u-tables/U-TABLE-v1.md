# U-TABLE-v1（未完成功能表 · 2026-11-16）

## 0. 项目概况（摘要）

- **目标**：多平台共享专家/工作流/技能/软件配方，版本可钉、执行可审计、换平台可续跑。
- **现有架构**：L0 治理文本 + L1 三共享仓（`tool`/`agent`/`software`）+ L2 引擎与判据（wf-runner / contracts / repo-lint / conformance）+ L3 七平台 bridge/runtime + L4 管理台。
- **管理台已具备**：12 视图、78 模块、74 adapter seam、4 protected core、run 台账与双 run diff、受控 `runs:start`、会话内 plan→run→MCP trace、MCP manager 面审计字段、11 步入驻、统一更新、事务化写入、五段 conform。
- **典型场景**：只读盘点、受控执行首 script stage、平台接入、软件接入/恢复、发布/回滚、审计与 trace 复盘。
- **约束**：已发布版本只读；平台隔离；不直读别平台 runtime；不远程加载；CSP `connect-src 'none'`；档位口径统一；删除/登录/UAC/模型调用需明确授权；代理 7897 当前 TLS 握手异常。

## 1. 口径与判定规则

- **未完成项**：对应一个用户会尝试、但当前**点不到、跑不通、看不到**的功能。
- **未优化项**：功能可用，只是覆盖、性能、安全加固、体验或版本采纳还不够好；不列入 U 表。
- 74 真实行为替换、repo-lint 0.8.0 采纳、file:// 迁移、完整 WCAG 等属于未优化，不混入本表。
- 每项都标注外部依据；外部资料只作对照，不自动成为本架构指令。

## 2. 外部依据登记

| 编号 | 来源 | 与本表相关的要点 |
|---|---|---|
| E-01 | [Backstage Frontend System Architecture](http://backstage.io/docs/frontend-system/architecture/index) / [Architecture overview](https://backstage.io/docs/overview/architecture-overview/) | app 只负责接线；extension/extension override 可替换单个扩展；Utility API 支持自定义实现 |
| E-02 | [W3C Trace Context](https://www.w3.org/TR/trace-context-1/) | `traceparent`/`tracestate` 是跨服务传播上下文的标准字段；仅本地 traceId 不构成跨进程因果 |
| E-03 | [OWASP MCP08:2025](https://owasp.github.io/www-project-mcp-top-10/2025/MCP08-2025%E2%80%93Lack-of-Audit-and-Telemetry) | 需要结构化日志、工具/参数/结果、trace id、schema 版本、哈希链与告警；缺审计会失去可见性 |
| E-04 | [MCP Sampling（2026-07-28，已弃用）](https://modelcontextprotocol.io/specification/2026-07-28/client/sampling) | sampling 已弃用，新实现 SHOULD NOT 采用；模型应直接接入 provider API；采样流程 SHOULD 有人参与并可拒绝 |
| E-05 | [Microsoft AppContainer isolation](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) | 真正隔离要求最小权限、资源/设备/网络/凭据隔离；进程环境白名单不是 OS 沙箱 |
| E-06 | [IETF RFC 8628](https://www.rfc-editor.org/rfc/rfc8628) | 设备授权流程：用户码、用户代理认证、客户端轮询；适用于输入受限/无浏览器客户端 |
| E-07 | [CISA Back Up Government Data](https://www.cisa.gov/back-government-data) | 备份需安全、离线/异地、经过测试；删除旧副本前必须确认仍可恢复 |
| E-08 | [Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater) / [Updates](https://www.electronjs.org/docs/latest/tutorial/updates) | 更新依赖 feed、平台支持、签名/校验；无受信更新源不能开启自动安装 |
| E-09 | 本仓 V7 实测证据 | run `v6-trace-1794803111861`；trace 3 spans 会话内父子链；serverVersion=null；74 seam/0 real；native=0；current `_gateway`=1.0.1 |

## 3. U 表总览

| 编号 | 功能 | 优先级 | 依赖 | 外部依据 | 本轮判定 |
|---|---|---|---|---|---|
| U-01 | 整条 workflow 多阶段/prompt 执行 | P0 | host model/会话 | E-04 | `BLOCKED-MODEL-HOST` |
| U-02 | 模块货架 UI：拆卸/替换/重组可视化 | P0 | registry/contracts/operations | E-01 | `DONE` |
| U-03 | 跨进程 MCP trace 因果 | P1 | traceparent 注入/协议侧支持 | E-02/E-03 | `BLOCKED-PROTOCOL-INSTRUMENTATION` |
| U-04 | 外部 MCP server 身份/版本审计 | P1 | software pointer/current | E-03 | `DONE` |
| U-05 | 第三方软件 OS 隔离 | P0 | 容器/AppContainer/egress proxy | E-05 | `BLOCKED-REQUIRES-SANDBOX` |
| U-06 | 七平台原生/业务验证 | P0 | 登录/UAC/真实模型 | E-06 | `BLOCKED-AUTH` |
| U-07 | 全局备份回收/清理 | P1 | 删除授权+恢复演练 | E-07 | `BLOCKED-DELETE-POLICY` |
| U-08 | 自动更新 | P2 | 签名+更新源+feed | E-08 | `BLOCKED-TRUST-SOURCE` |

## 4. 逐项 U 表

### U-01 整条 workflow 多阶段/prompt 执行

- **目标**：用户可让一个 run 连续跑到多个 stage，并在 prompt stage 由 host 会话执行后回传，最终完成整条 workflow。
- **现状差距**：只能执行首个 script stage 后 stop；prompt stage 明确拒绝并清理；trace 只到首 script stage。
- **优先级**：P0。**依赖**：host 模型/会话、prompt 回传协议、每阶段门禁与续跑证据。
- **分步**：
  - 1a 定义 host prompt 执行回执（stageId/sessionId/modelPin/inputSha/outputSha）。
  - 1b 实现 next→prompt→submit→next 循环与 stop 边界；prompt 不调用模型，只提供 task。
  - 1c 多阶段 trace/门禁/失败路径与真机演练。
- **验收**：至少一条 workflow 从首 stage 跑到终态；每 prompt 有 host 回执；中断可续；不伪造模型调用。
- **可行性与风险**：`BLOCKED-MODEL-HOST`。E-04 表明 sampling 已弃用且必须有人参与；本环境没有可代办的 host 模型会话，批准预算不能替代模型。风险是把真模型回执写成引擎自答。
- **自写替换选项**：本仓实现 stage sequencer + host adapter。**影响范围**：`execute.mjs`、协议、`runs.jsx`、trace、run-lock。
- **第三方选项**：直接接 LLM provider API 或 workflow engine。**影响范围**：新增凭据/网络/计费面，需重新评估 CSP 与档位。
- **修订/复审**：从“实现 sampling”改为“host adapter + 人工确认”，避免采用 E-04 已弃用路径。

### U-02 模块货架 UI：拆卸/替换/重组可视化

- **目标**：在管理台里按模块查看 enabled/replacement/health/closure/write/impact，并能预览拆卸/替换/重组计划。
- **现状差距**：74 seam、composition root、fail-closed 和 78 manifest 已存在；但用户没有界面入口，只能在 registry/测试里看。
- **优先级**：P0。**依赖**：module-registry、module-contracts、replacement-status、operations IPC。
- **分步**：
  - 2a 新增只读 `resources:module-shelf` 查询：汇总 78 模块的 kind/composeMode/seam/replacement/health/write/protected。
  - 2b 在“资源”视图接入模块化货架：搜索、按 kind/status 过滤、表格层级、空态和状态消息。
  - 2c 提供“拆卸/替换预览”只读计划卡；默认不启用 override，不绕过事务写入。
- **验收**：资源视图可见 78 模块；74 adapterSlot、4 protected 分色；筛选/键盘/焦点可用；查询不改盘上状态；registry 计数不变。
- **可行性与风险**：`EXECUTE`，高可行。E-01 的 extension override 证明单个扩展可替换是成熟模式；本轮只做只读货架与预览，避免把 UI 变成绕过事务的旁路。
- **自写替换选项**：React + 现有 registry。**影响范围**：operations.json、query-api、panel-resources、生成 preload/registry；不改默认模块行为。
- **第三方选项**：Backstage 式前端框架/模块联邦。**影响范围**：CSP `connect-src 'none'` 不允许远程加载；需整体重写前端，收益低。
- **修订/复审**：R1 发现新增注册模块会把 78/74 变成 79/75；修订为“复用 panel-resources 内的货架区”，不改模块计数。

### U-03 跨进程 MCP trace 因果

- **目标**：外部 MCP/软件网关进程的 span 能挂到 manager 的 plan→run→MCP 链下，形成跨进程因果。
- **现状差距**：当前 3 span 父子链只在 manager 会话内；外部进程没有 `traceparent` 注入/提取；serverVersion 为空。
- **优先级**：P1。**依赖**：W3C traceparent 注入、外部 server 合作、trace 字段映射。
- **分步**：
  - 3a 定义 `traceparent` / `tracestate` 在 manager IPC、runner env、MCP stdio 请求中的传递规则。
  - 3b 外部 server 提取并创建子 span，回传 spanId。
  - 3c trace 瀑布显示跨进程边并校验孤儿节点。
- **验收**：至少 1 个外部 MCP 进程 span 的 parentSpanId 等于 manager run span；trace 跨进程不断链；字段脱敏。
- **可行性与风险**：`BLOCKED-PROTOCOL-INSTRUMENTATION`。E-02 要求标准传播字段，E-03 要求 trace id；当前外部 server 未实现提取，不能靠 UI 画箭头伪造。
- **自写替换选项**：本仓传播器 + 外部 server patch。**影响范围**：所有外部进程启动参数、MCP 协议消息、审计/证据。
- **第三方选项**：OTel SDK/Collector。**影响范围**：新增本地端点/网络权限，与 `connect-src 'none'`、平台隔离需重新裁定。
- **修订/复审**：从“补几个 attribute”修订为“协议侧传播”；manager 面已完成的字段不重复宣称。

### U-04 外部 MCP server 身份/版本审计

- **目标**：trace/审计能回答“哪个 server、什么版本、哪个工具、什么结果”。
- **现状差距**：gate span 有 serverId/tool/sessionId/schemaVersion/resultCode，但 serverVersion=null；版本来自 `software/architecture-manager-mcp/current.json` 未接线。
- **优先级**：P1。**依赖**：`software/architecture-manager-mcp/current.json`、manager trace 入口。
- **分步**：
  - 4a 启动时读取 architecture-manager-mcp current 版本并提供给 trace 容器。
  - 4b gate/native-mcp span 用 serverCatalog 填 serverVersion；读不到则 null，不猜。
  - 4c 测试：真实 current=3.1.0；缺文件/坏 JSON 降级为 null。
- **验收**：真实 trace 的 gate span `serverVersion=3.1.0`；缺源时仍 fail-soft 为 null；不改变 run 执行语义。
- **可行性与风险**：`EXECUTE`，高可行。E-03 的审计字段要求直接支持；这只补 manager 面元数据，不冒充外部 MCP 进程已插桩。
- **自写替换选项**：本地 current 指针解析。**影响范围**：application/register-operations/operation-trace 与 trace 测试。
- **第三方选项**：MCP registry/服务发现。**影响范围**：新增网络/信任源；当前不采用。
- **修订/复审**：与 U-03 分离；U-04 只做“身份/版本”，不承诺跨进程因果。

### U-05 第三方软件 OS 隔离

- **目标**：第三方 CLI/MCP 本体在受限执行环境中运行，文件、网络、凭据、设备按最小权限授予。
- **现状差距**：`_gateway 1.0.2` 只做最小环境/cwd/审计；profile 是协作式边界；无容器/独立账户/网络拦截。
- **优先级**：P0。**依赖**：容器/AppContainer/egress proxy、平台安装权限、恢复演练。
- **分步**：
  - 5a 选 Windows AppContainer 或受管容器；列清可写目录、网络目标、凭据策略。
  - 5b 新发 gateway/connector 版本，按 profile 启动隔离体；保留非隔离旧路径为拒绝态。
  - 5c 平台采纳与真机恶意/越界负例。
- **验收**：第三方本体不能读未授权文件/环境/网络；越界尝试有审计；性能可接受。
- **可行性与风险**：`BLOCKED-REQUIRES-SANDBOX`。E-05 表明真正隔离要 OS 级资源控制；当前无容器基础设施，环境白名单不能冒充沙箱。
- **自写替换选项**：Windows Job Object + AppContainer 包装器。**影响范围**：软件网关、平台 runtime、所有第三方本体。
- **第三方选项**：Docker/Podman/沙箱服务。**影响范围**：本体安装、网络、备份、平台隔离与凭据模型重写。
- **修订/复审**：保持 blocked；不得因发布 1.0.2 而改成 done。

### U-06 七平台原生/业务验证

- **目标**：每个平台拿到原生客户端/业务模型的真实回执，而不是只做管理台只读检查。
- **现状差距**：nativeVerified=0、cliBusinessVerified=0；V10 保持 BLOCKED-AUTH。
- **优先级**：P0。**依赖**：逐平台登录、UAC、GUI、真实模型调用、凭据隔离。
- **分步**：
  - 6a 每平台走授权向导（设备码/浏览器认证），凭据引用化。
  - 6b 真实 MCP CLI/原生工具调用一次并留回执。
  - 6c 证据绑定与负例（错误平台、重放、漂移）。
- **验收**：每平台完整 journal；每步 passed|auxiliary；无管理员提权常驻；凭据不出平台。
- **可行性与风险**：`BLOCKED-AUTH`。E-06 要求用户代理参与认证；助手不能代用户输入凭据或点 UAC。
- **自写替换选项**：设备码向导 + 平台 provider。**影响范围**：平台配置、凭据、bridge、审计。
- **第三方选项**：MSAL/Auth0 SDK。**影响范围**：引入依赖与网络信任源；需重审平台隔离。
- **修订/复审**：保持逐平台自证，结论不互抄；不在管理台代做。

### U-07 全局备份回收/清理

- **目标**：在确认可恢复后，按平台/日期/策略回收旧备份与重复副本。
- **现状差距**：v9 只登记 qoder 恢复结果和 726MB 重复；唯一 restore-drill 保留；没有全局 prune 功能。
- **优先级**：P1。**依赖**：删除授权、逐平台恢复演练、保留策略、回滚点。
- **分步**：
  - 7a 只读盘点所有 backup 条目、哈希、最后恢复演练、引用。
  - 7b 生成 prune 计划：候选、保留原因、回收字节、恢复验证要求。
  - 7c 用户逐项确认后 apply；verify 复算剩余备份；失败可回滚。
- **验收**：被删项均有先前成功恢复演练；未演练/不可重建/凭据件保留；逐文件哈希可回读。
- **可行性与风险**：`BLOCKED-DELETE-POLICY`。E-07 要求备份经测试；当前唯一 restore-drill 按 BP-7 保留，未获删除授权。
- **自写替换选项**：本仓 prune planner + 事务删除。**影响范围**：inbox/backup、平台 runtime、备份台账。
- **第三方选项**：备份软件保留策略。**影响范围**：跨仓格式/哈希链重接，风险高。
- **修订/复审**：保持 blocked；“清理”与“登记”分开，不把登记写成清理完成。

### U-08 自动更新

- **目标**：管理台可在用户确认后安全下载、校验、安装新版本。
- **现状差距**：V11 EXCLUDED；无受信 feed、签名元数据与回滚安装器。
- **优先级**：P2。**依赖**：代码签名、HTTPS feed、sha256/size、平台更新器、用户同意。
- **分步**：
  - 8a 建立签名/时间戳与 update feed。
  - 8b 只读检查更新并展示来源/版本/哈希；确认后下载。
  - 8c 安装、重启、回滚与负例。
- **验收**：签名与 feed 受控；下载前校验 sha256/size；拒绝篡改/不匹配；用户可回滚。
- **可行性与风险**：`BLOCKED-TRUST-SOURCE`。E-08 明确更新依赖签名/平台支持；当前无可信更新源，开启会把供应链风险带进管理台。
- **自写替换选项**：Electron autoUpdater + 内部 feed。**影响范围**：打包、签名、发行、用户终端。
- **第三方选项**：update.electronjs.org / 企业 MDM。**影响范围**：公开发布或托管策略，需重审隐私与凭据。
- **修订/复审**：保持 excluded；只读版本提示也不能冒充安全更新。

## 5. 多轮可行性校验

### R1：功能边界

| 检查 | 修订 |
|---|---|
| 74 行为替换不是用户缺失功能 | 移出 U 表，列未优化 |
| `repo-lint 0.8.0` 采纳、file://、WCAG 不是缺失功能 | 移出 U 表，列未优化 |
| 8 项均对应一个用户动作：跑完整流程、点货架、看外部 trace、看 server 版本、隔离软件、原生验证、清备份、自动更新 | 通过 |

### R2：外部依据与事实

| 检查 | 结论 |
|---|---|
| sampling 已弃用（E-04） | U-01 改为 host adapter，不能实现 sampling |
| trace context 标准字段（E-02） | U-03 必须协议侧传播，不能只补 UI |
| OWASP MCP08（E-03） | U-04 的 serverVersion 与 trace id 是必要审计字段 |
| AppContainer（E-05） | U-05 保持 blocked，环境白名单不是沙箱 |
| RFC 8628（E-06） | U-06 需用户代理，助手不能代做 |
| CISA（E-07） | U-07 删除前必须恢复验证 |
| Electron（E-08） | U-08 需签名/feed，保持 excluded |

### R3：执行边界

| 检查 | 修订 |
|---|---|
| U-02 新增注册模块会改 78/74 计数 | 修订为 panel-resources 内货架区，channel 归属既有模块 |
| U-04 读不到 current 时不能猜版本 | fail-soft 为 null |
| U-01/U-03/U-05/U-06/U-07/U-08 没有本环境资源或授权 | 标不可行，不执行 |
| 所有写操作仍需 plan/apply/verify | U-02 只读+预览；U-04 只读 trace 元数据 |

### R4：收敛结论

U 表达到可执行最优形态：**8 个功能未完成项**；本轮可执行 **U-02、U-04**；其余 6 项有明确阻断标记与补齐路径。执行期不追加判据，新增非阻断缺陷只登记。

## 6. 不可行项标记

| 编号 | 标记 | 原因 |
|---|---|---|
| U-01 | `BLOCKED-MODEL-HOST` | prompt 需 host 模型/会话；sampling 已弃用 |
| U-03 | `BLOCKED-PROTOCOL-INSTRUMENTATION` | 外部 MCP server 未接受 traceparent |
| U-05 | `BLOCKED-REQUIRES-SANDBOX` | 无容器/AppContainer/egress proxy 基础设施 |
| U-06 | `BLOCKED-AUTH` | 需逐平台登录/UAC/真实模型 |
| U-07 | `BLOCKED-DELETE-POLICY` | 删除需逐项授权与恢复演练 |
| U-08 | `BLOCKED-TRUST-SOURCE` | 无签名/更新源/feed |

## 7. 执行计划

| 波次 | 项目 | 结果 |
|---|---|---|
| E1 | U-02 模块货架 UI（只读+预览） | `DONE`：resources 视图模块货架；`resources:module-shelf` 只读通道；120 通道；截图/键盘/焦点可用 |
| E2 | U-04 MCP serverVersion 接线 | `DONE`：application 从 `software/architecture-manager-mcp/current.json` 读 3.1.0；trace 缺失时 fail-soft 为 null |
| E3 | U-01/U-03/U-05/U-06/U-07/U-08 | 保持阻断，另立授权/基础设施后执行 |

## 7.1 本轮执行证据

| 项 | 证据 |
|---|---|
| 全量测试 | 634 tests / 629 pass / 0 fail / 5 skipped |
| UI 构建 | `npm run build:ui` exit 0；94 modules transformed；`resources` chunk 含模块货架 |
| 模块货架 | `src/renderer/features/resources/ModuleShelf.jsx`；`resources:module-shelf` 只读通道；`test/module-shelf.test.mjs` 通过 |
| 生成器一致性 | registry 78 modules / 120 channels；manifest/contracts/preload fresh |
| MCP 版本 | `application.mjs` 读 current 3.1.0；`operation-trace.mjs` 按 serverCatalog 填 serverVersion；`test/trace-causality-v6.test.mjs` 通过 |
| 未触碰 | module-overrides 仍 `{}`；真实行为替换仍 0；blocked 项未执行 |

## 8. 本表边界

- 本表是经多轮修订后的执行依据；不是“所有功能已完成”的声明。
- 外部资料只作对照；实施以本仓证据和用户授权为准。
- 不得把“未优化”回灌为“未完成”，也不得把 blocked 写成 done。
