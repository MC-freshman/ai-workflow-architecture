# V-TABLE-v7（2026-11-16 批准项执行定稿）

- 授权：用户 2026-11-16 批准 `_gateway` 新版本发布、全量 74 生产可替换能力、trace 因果与 MCP 审计字段，并要求全部完成后一次性推送。
- 口径：**74 生产可替换能力**（adapter seam + fail-closed，默认 baseline 不变）；**真实行为替换仍为 0**，不作为本次完成项。
- 基线：V6 提交 `5cc461f7`；共享 `wf-runner 0.13.1 / runtime-contracts 1.6.0 / repo-lint 0.7.0`；`_gateway/current` 仍 1.0.1。
- 结论：P9/P10/P11 完成；P12 完成 manager 面 MCP 字段；P13 门禁完成，提交/推送在收口步骤完成。

## 1. P9–P13 结果

| P | 状态 | 读数 |
|---|---|---|
| P9 `_gateway 1.0.2` | `DONE` | 新目录发布；1.0.1 四文件未变；current 仍 1.0.1；available 含 1.0.2 |
| P10 74 adapter seam | `DONE` | 74/74 `adapterSlot=true`；4 protected=false/protected；动态 method→module 路由；74 missing adapter 全 fail-closed |
| P11 trace 父子链 | `DONE` | 真实 qoder-cn trace 3 spans：`plan` root → `run` → `mcp`；`parentChainOk=true` |
| P12 MCP 审计字段 | `DONE-MANAGER` | gate span 有 `serverId=architecture-manager-mcp`、`tool=gate:cockpit`、sessionId、schemaVersion、resultCode；serverVersion 未接线为 null |
| P13 最终门禁/推送 | `DONE-GATE/PUSH-PENDING` | 632 tests / 627 pass / 0 fail / 5 skipped；conform digest `c3a7a0da…`；提交/推送见 CHECK |

## 2. `_gateway 1.0.2` 发布读数

| 项 | 读数 |
|---|---|
| 目录 | `software/_gateway/versions/1.0.2` |
| 文件 | `gateway.py` / `manifest.json` / `README.md` / `SOURCE.json` / `SHA256SUMS` |
| 变更 | `child_env()` 最小环境 + `environmentAllow`；`cwd=body.parent`；request 增 gatewayVersion/requestId/runId/traceId/platform；response 增 gatewayVersion/requestSha256 |
| manifest/gateway hash | `3e1c3692…` / `4bc01f22…`（完整值见 `SHA256SUMS`） |
| 1.0.1 | 四文件逐字节未变；`current.json` 仍 1.0.1 |
| 边界 | 不宣称 OS 沙箱/网络强制隔离；容器/独立账户仍 `CONDITIONAL-REQUIRES-CONTAINER` |

## 3. 74 模块生产可替换能力

| 指标 | 读数 |
|---|---|
| 可替换模块 | 74 |
| adapter slot | 74/74 |
| runtime seam | composition / ui-loader / gate-script / external / runtime 五类 |
| 默认 behavior | baseline，`module-overrides.json` 为空 |
| 缺 adapter | 74/74 `REPLACEMENT_ADAPTER_MISSING` fail-closed |
| 受保护核心 | 4/4 拒绝替换/拆卸 |
| 真实行为替换 | **0**（按用户选择的“可替换能力”口径，不冒充） |
| 证据 | `test/module-seam-v7.test.mjs` 3/3；`test/module-dispatch-v6.test.mjs` 4/4；`module-registry --check`、manifest/contracts fresh |

## 4. Trace 与 MCP 字段

真实 qoder-cn run：`v6-trace-1794803111861`（`repo-lint@0.7.0` / `inspect`）。

| 项 | 读数 |
|---|---|
| state | `stopped`、stateRevision 5、stopRequested true |
| process | exitCode 0、processTreeEnded true、elapsedMilliseconds 248961 |
| trace | 3 spans、同 traceId、statuses ok/ok/ok |
| spanIds | `9b876071cc587027` → `12639b31bbf5b52d` → `04cfb1f03072a556` |
| parentSpanIds | `[null, 9b876071cc587027, 12639b31bbf5b52d]` |
| parentChainOk | true |
| gate span | serverId `architecture-manager-mcp`、tool `gate:cockpit`、sessionId traceId、schemaVersion `ai-manager-trace/v1`、resultCode ok |
| serverVersion | null（外部 MCP 进程身份/版本未接入，保留 `MCP-AUDIT-PARTIAL`） |
| 边界 | 会话内父子链，非跨进程 OTel context propagation；`TRACE-CROSS-PROCESS-PARTIAL` 保留 |

证据：`qoder-cn/runtime/maintenance/20261116-v6/trace/v6-trace.json`、`.../traces-v6-final/spans.jsonl`、run 目录 `qoder-cn/runtime/runs/v6-trace-1794803111861`。

## 5. 最终 V 表状态

| 编号 | 状态 | 依据 | 边界 |
|---|---|---|---|
| V1 | `DONE` | fast-uri 生产命中 0；D-178 closed | 不持续宣称无新漏洞 |
| V2 | `DONE` | 78 modules / 83 edges / 44 coupling / 1 SCC；v2 seam 字段 | runtime coupling 非 DAG 环 |
| V3 | `DONE-PILOT` | 74 contract-tested + 74 adapter slot + 4 pilot + 0 真实行为替换 | 全量行为实现 `OUT-OF-SCOPE-BY-USER` |
| V4 | `DONE` | 真实第二窗口/销毁 sender/child frame 负例 | 未覆盖任意远端网页 |
| V5 | `DONE` | repo-lint 0.8.0 证据版本；live lint exit 0/error 0；MCP current 3.1.0/3.2.0 | 共享 current 仍 0.7.0 |
| V6 | `DONE` | 生产 probe 二次复用；六键绑定 | renderer 子项不认证 |
| V7 | `DONE-TRACE-CHAIN` | 真实首 script stage + plan→run→MCP 父子链 | 整条 workflow `BLOCKED-MODEL-HOST` |
| V8 | `DONE` | 12 视图 smoke；axe/人工/对比度历史证据；docs 11/0/0 | 不宣称完整 WCAG；runs 专项截图未单独出证 |
| V9 | `REGISTERED-DONE-LIMIT` | qoder 74,193 文件恢复 0 mismatch；726MB 回收；restore-drill 保留 | 全局 prune `RETAIN-BY-POLICY` |
| V10 | `REGISTERED-BLOCKED-AUTH` | 七平台只读包；native=0、cliBusiness=0 | 需逐平台登录/UAC/GUI/模型授权 |
| V11 | `EXCLUDED` | 无受信签名/更新源 | 不交付自动安装 |

## 6. 门禁与证据

- `npm test`：**632 tests / 627 pass / 0 fail / 5 skipped / 0 cancelled**。
- `npm run conform -- --out .../20261116-v7/conform`：五段全绿，`sourceStable=true`，digest `c3a7a0da21d6500f6970b6f07c16080bbb7bf80903d2bd64dd034c4f34383bd6`。
- `npm run build:ui`：93 modules transformed；`runs` 面板构建通过。
- 真实 qoder-cn run：见 §4；失败路径（密封清单 HASH_MISMATCH）曾正确返回 `ok:false`、`stopped:true`，未假成功。
- `_gateway 1.0.2`：`python -m py_compile` 通过；SHA256SUMS 四项可复算；1.0.1 未改。
- 说明：digest 为本次执行环境读数；用户终端权威 digest 在最终收口登记。

## 7. 保留边界

| 标记 | 对象 | 说明 |
|---|---|---|
| `OUT-OF-SCOPE-BY-USER` | 74 个真实行为替换 | 用户选择生产可替换能力；行为实现另立分批 P 表 |
| `CONDITIONAL-REQUIRES-CONTAINER` | 完整 OS/网络隔离 | `_gateway 1.0.2` 只做最小环境/cwd/审计 |
| `MCP-AUDIT-PARTIAL` | 外部 MCP server 进程身份/版本 | manager 面字段已做；协议侧未接线 |
| `TRACE-CROSS-PROCESS-PARTIAL` | 跨进程 OTel 传播 | 会话内父子链已做；跨进程未做 |
| `RETAIN-BY-POLICY` | V9 全局 prune/唯一 restore-drill | 不删除 |
| `BLOCKED-AUTH` | V10 原生/业务补证 | 不代办 |
| `EXCLUDED` | V11 自动更新 | 不交付 |
| `PUSH-PENDING` | 远端同步 | 最终一次性推送，见 CHECK |

## 8. 证据索引

- `architecture-manager/docs/v-tables/P-TABLE-v7.md`
- `architecture-manager/docs/v-tables/V-TABLE-v7-CHECK.json`
- `software/_gateway/versions/1.0.2/{gateway.py,manifest.json,README.md,SOURCE.json,SHA256SUMS}`
- `qoder-cn/runtime/maintenance/20261116-v6/trace/v6-trace.json`
- `qoder-cn/runtime/maintenance/20261116-v6/trace/traces-v6-final/spans.jsonl`
- `qoder-cn/runtime/maintenance/20261116-v7/conform/conform.json`
- `qoder-cn/runtime/runs/v6-trace-1794803111861/{run-lock.json,state.json,processes/inspect/stage/result.json}`
- `inbox/backup/qoder-cn/manifest-backup-20261116/script-environment.before.json`
