# P-TABLE-v7（2026-11-16 批准执行）

- 授权：用户 2026-11-16 批准 ② `_gateway` 新版本发布、③ 全量 74 生产可替换能力、trace 因果与 MCP 审计字段；并指定“全部完成后一次性推送”。
- 口径：全量 74 按**生产可替换能力**执行——所有可替换模块有 adapter slot / runtime seam，默认 baseline 不变，缺 adapter 或拆卸 fail-closed；**真实行为替换仍为 0**，不把接线写成替换。
- 边界：不改 1.0.1 已发布字节；不切 `_gateway/current`；不推送直到最终收口；不新增一级目录；不伪造 74 个行为实现。

## 1. 总览

| 编号 | 目标 | 优先级 | 依赖 | 预计 | 状态 |
|---|---|---|---|---|---|
| P9 | 发布 `_gateway 1.0.2` 安全子集 | P0 | 无 | 2h | `DONE` |
| P10 | 74 个可替换模块 adapter seam 机判化 | P0 | P9 | 2.5h | `DONE` |
| P11 | trace 会话父子链 | P1 | P10 | 2h | `DONE` |
| P12 | MCP 审计字段（manager 面） | P1 | P11 | 2h | `DONE-MANAGER` |
| P13 | 最终 V7、门禁、提交与一次性推送 | P0 | P9–P12 | 2h | `DONE-GATE/PUSH-PENDING` |

## 2. 逐项

### P9 — `_gateway 1.0.2`

- **目标**：在不改 1.0.1 的前提下，给第三方 body 子进程加最小环境、显式 cwd、审计标识与响应哈希。
- **现状差距**：1.0.1 的 cli-wrapper/mcp-stdio 子进程继承完整环境；`request.json` 无 gateway/run/trace 标识；响应无 gatewayVersion/requestSha256。
- **分步**：
  - 9a（40min）复制 1.0.1→1.0.2，只改新目录；`child_env()` 默认白名单 + `environmentAllow`；`cwd=body.parent`。
  - 9b（50min）`request.json` 增 gatewayVersion/requestId/runId/traceId/platform；`response.json` 增 gatewayVersion/requestSha256；响应返回 gatewayVersion。
  - 9c（30min）更新 manifest/README/SOURCE/SHA256SUMS；`py_compile`；不切 current。
- **验收**：1.0.1 四文件逐字节未变；1.0.2 SHA256SUMS 四项可复算；`_gateway/current.json` 仍 1.0.1，available 含 1.0.2；无 OS 沙箱声明。
- **可行性/风险**：高；`environmentAllow` 可能漏掉第三方必需变量，按平台配置补，不用全量 env 回退。

### P10 — 74 个 adapter seam

- **目标**：所有 74 个可替换模块有机器可读 adapter slot/runtime seam；默认 baseline 不变；任何缺 adapter 的替换 fail-closed。
- **现状差距**：此前只有 composition root + 单操作 dispatcher；manifest 只有散文 contract；其他 73 个模块没有 seam 字段。
- **分步**：
  - 10a（50min）manifest/registry/contracts 增 `adapterSlot`、`runtimeSeam`（composition/ui-loader/gate-script/external/runtime/protected）。
  - 10b（50min）dispatcher 从 operations×registry 动态生成 method→module 路由；task_worker 使用；无 override 返回 baseline。
  - 10c（40min）测试：74 slot、默认 baseline、74 missing adapter 全 fail-closed、4 protected 拒绝。
- **验收**：74/74 `adapterSlot=true` 且 seam 合法；4 protected `false/protected`；`test/module-seam-v7.test.mjs` 3/3；`module-* --check` fresh；真实行为替换仍 0。
- **可行性/风险**：中高；动态路由只看已声明 channel，不猜测模块；panels/views/gates 的 seam 是 loader/脚本，不强行塞进 IPC。

### P11 — trace 会话父子链

- **目标**：同一 trace 内 plan→run→MCP 有 parentSpanId，而不是三个 root span。
- **现状差距**：`operation-trace` 每次 `scope.span` 都不带 parent；V6 真实 trace 的 parent 全 null。
- **分步**：
  - 11a（40min）`parentFor(channel,input)`：plan 为 root；runs 取最近 plan；gate/native-mcp 取最近 run；显式 `traceParentSpanId` 优先。
  - 11b（40min）保留 lastSpanByKind；测试 session 链与显式 parent。
  - 11c（30min）更新 harness 期望 parentChainOk，并重跑真实 qoder-cn run。
- **验收**：单测 6/6；真实 trace 3 spans、`parentSpanIds=[null, planSpanId, runSpanId]`、`parentChainOk=true`；仍明确不是跨进程 OTel 传播。
- **可行性/风险**：高；会话内链是相关性而非分布式传播，V7 如实标注。

### P12 — MCP 审计字段（manager 面）

- **目标**：manager 的 trace/audit 至少记录 sessionId、serverId、serverVersion、tool、schemaVersion、resultCode。
- **现状差距**：原 trace 只有 channel/planId/runId/inputKeys；MCP 端无 server 身份。
- **分步**：
  - 12a（40min）`auditAttributes` 增 sessionId/serverId/serverVersion/tool/schemaVersion；gate/native 默认 serverId `architecture-manager-mcp`、tool=channel。
  - 12b（30min）runs:start 结果补 resultCode/stage 状态；测试字段存在。
  - 12c（30min）真实 trace 回读 gate span 字段；外部 MCP 进程版本未接线则保留 null。
- **验收**：gate span 有 `serverId=architecture-manager-mcp`、`tool=gate:cockpit`、sessionId、schemaVersion、resultCode；`serverVersion` 未接线时如实 null；不宣称 OWASP MCP08 全字段完成。
- **可行性/风险**：中；外部 MCP server 进程身份/版本需协议侧注入，本 P 只做 manager 面。

### P13 — 最终 V7、门禁与一次性推送

- **目标**：V7 定稿、release-gate、commit、最终一次 push 与 digest 回读。
- **分步**：
  - 13a（40min）V7/P7 文档与机检；README 入口切 V7。
  - 13b（40min）`npm test`、`npm run conform`、`npm run release-gate`；记录 digest 与四读数。
  - 13c（40min）提交本轮全部目标；一次性 push；回读远端；禁止 force/amend。
- **验收**：V7 与 CHECK 可回读；测试 0 fail；conform 五段全绿；commit 与远端一致；未提交项只剩明确排除项；权威 digest 有登记。
- **可行性/风险**：中高；推送依赖代理/凭据，失败则保留 `PUSH-PENDING`，不谎报。

## 3. 不可行/排除

| 标记 | 对象 | 理由 |
|---|---|---|
| `OUT-OF-SCOPE-BY-USER` | 74 个真实行为替换 | 用户选择“生产可替换能力”；行为实现另立分批 P 表 |
| `CONDITIONAL-REQUIRES-CONTAINER` | 完整 OS/网络隔离 | 1.0.2 只做最小环境/cwd/审计，不宣称容器 |
| `MCP-AUDIT-PARTIAL` | 外部 MCP server 进程身份/版本 | manager 面字段已做；协议侧未接线 |
| `TRACE-CROSS-PROCESS-PARTIAL` | 跨进程 OTel 传播 | 会话内父子链已做；跨进程未做 |
| `PUSH-PENDING` | 远端同步 | 等待最终一次性推送 |

## 4. 复审

- R1：1.0.2 只新增目录，1.0.1 字节可复算；current 不切。
- R2：74 seam 不改变默认行为；缺 adapter 全 74 fail-closed；4 protected 拒绝。
- R3：trace 链是会话内相关，不冒称分布式因果；MCP 版本未接线保留 null。
- R4：推送只在最终提交后一次；不 force、不 amend；失败保留 pending。
