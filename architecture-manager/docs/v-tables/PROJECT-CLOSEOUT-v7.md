# PROJECT-CLOSEOUT-v7（2026-11-16）

- 收尾对象：V7 / P9–P13（`_gateway 1.0.2`、74 生产可替换能力、trace 父子链、MCP 审计字段）。
- 用户终端复跑：`npm test` → 632 / 627 pass / 0 fail / 5 skipped；`npm run conform` → 五段全绿，digest `c3a7a0da21d6500f6970b6f07c16080bbb7bf80903d2bd64dd034c4f34383bd6`。
- 结果：该 digest 与发版登记**逐字一致**，记为本次用户终端权威 digest。
- Git：实现/文档已推送；最终读数见 `V-TABLE-v7-CHECK.json` 与 `release-gate-final.json`。
- 工作树仅剩 5 个既有排除项：`qoder/bridge/client-adapter.json`、`zcode/bridge/client-adapter.json`、`zcode/bridge/software-gateway-config.json`、`zcode/bridge/zcode-config.json`、`software/PacketTracer 8.0/`。

## 1. 交付清单

| 交付物 | 状态 |
|---|---|
| `_gateway 1.0.2` | 已发布；1.0.1 未改；current 仍 1.0.1；available 含 1.0.2 |
| 74 模块生产可替换能力 | 74/74 adapter slot；默认 baseline；缺 adapter 全 fail-closed；真实行为替换 0 |
| 运行执行器 | 确认绑定、realpath、最小环境、协议校验、Job Object 取消、stop 失败不报成功 |
| 运行 UI | 只读台账 / 只读差异 / 危险写操作分离；二次确认；失败分态 |
| trace | 真实 qoder-cn run；plan→run→MCP 会话内父子链 |
| MCP 审计字段 | manager 面 record：serverId/tool/sessionId/schemaVersion/resultCode；serverVersion 未接线 |
| 文档 | V7/P7/GAP/MODULAR/CLOSEOUT/CHECK 可回读 |
| 门禁 | 用户终端 `npm test` + `npm run conform` 全绿 |

## 2. 功能口径

- **未完成项**：对应一个用户会尝试、但当前**点不到、跑不通、看不到**的功能。
- **未优化项**：功能可用，但覆盖、性能、安全加固、体验或版本采纳还不够好；用户仍能完成目标。

## 3. 未完成项（每项一个功能）

| 编号 | 功能 | 用户会怎样遇到 | 当前断点 | 标记 |
|---|---|---|---|---|
| U-01 | 跑完整 workflow 的多阶段/prompt | 想接着跑第二个 stage 时只能停 | 只执行首个 script stage | `BLOCKED-MODEL-HOST` |
| U-02 | GUI 模块货架：拆卸/替换/重组 | 想点按钮换模块，找不到入口 | 只有 registry/契约/测试，没有货架 UI | `MODULE-SHELF-UI-MISSING` |
| U-03 | 跨进程 MCP trace | 想看外部 MCP 进程的 span | 只有 manager 会话内 plan→run→mcp | `TRACE-CROSS-PROCESS-MISSING` |
| U-04 | 外部 MCP server 身份/版本审计 | 想确认调的是哪个 server/版本 | serverId/tool 有，serverVersion 为 null | `MCP-SERVER-IDENTITY-MISSING` |
| U-05 | 第三方软件 OS 隔离 | 想隔离不可信 CLI/MCP | 1.0.2 只做最小环境/cwd，无容器/网络强制 | `OS-SANDBOX-MISSING` |
| U-06 | 七平台原生/业务验证 | 想拿某平台的原生回执 | nativeVerified=0、cliBusinessVerified=0 | `NATIVE-AUTH-MISSING` |
| U-07 | 全局备份回收/清理 | 想一键清理旧备份 | 只有登记/保留，没有 prune 功能 | `GLOBAL-PRUNE-MISSING` |
| U-08 | 自动更新 | 想从应用内升级 | 无受信签名/更新源，功能未开 | `AUTO-UPDATE-MISSING` |

## 4. 未优化项（功能可用，但还可更好）

| 编号 | 优化项 | 现在为什么仍可用 |
|---|---|---|
| O-01 | 74 个真实行为替换（0 个） | seam/路由/回退已可用；换不换行为不影响现有功能 |
| O-02 | `_gateway 1.0.2` 平台生效 | 1.0.1 仍能跑；1.0.2 只是候选发布 |
| O-03 | `repo-lint 0.8.0` 七平台采纳 | 0.7.0 扫描仍可用 |
| O-04 | `file://` → 自定义协议 | 当前 CSP/sandbox/sender guard 仍可用，只是不是官方首选 |
| O-05 | 运行面板完整 WCAG | 基本键盘/状态可用，未做完整认证 |
| O-06 | 全平台恢复演练 | qoder 已演练；其他平台仍可手工恢复，但未逐台出证 |

## 5. 形象化说明

把管理台想成一栋已经通电的楼：

- **已交付的楼层**：门禁（sender guard）、总闸（conform）、电梯（run 执行器）、监控（会话 trace）、配电图（74 adapter seam）。
- **未完成 = 房间还没有门，进不去**：
  - 二楼没楼梯（只能跑首 stage）；
  - 配电房有图没开关面板（模块货架 UI 未做）；
  - 隔壁 MCP 房间没接摄像头（跨进程 trace）；
  - 门卫知道来人是谁但不知道版本（serverVersion）；
  - 有名单没有防爆间（OS 隔离）；
  - 七把钥匙没逐把试锁（原生验证）；
  - 仓库没有清运车（全局 prune）；
  - 没有签名送货车（自动更新）。
- **未优化 = 能走，但绕路/旧设备**：
  - 新网关样机在仓库没上墙（1.0.2 未采纳）；
  - 旧扫描器还能用（repo-lint 0.7.0）；
  - 插座都能换，但没买新电器（0 个真实行为替换）；
  - 后门能走但不是正门（file://）；
  - 无障碍/恢复演练还没逐间验收。

## 6. 下一步建议

1. 先做 **U-02 模块货架 UI**：它能让 74 seam 从“机制”变成“可操作功能”。
2. 再做 **U-01 多阶段**：需要 host 模型/会话，单独 P 表。
3. **U-03/U-04** 一起做：MCP 协议侧注入 serverVersion 与 traceparent。
4. **U-05** 单独走容器/独立账户，不与日常 run 混在一起。
5. **U-06/U-07/U-08** 需要登录/UAC、删除策略、签名更新源，分别授权。
6. O-01～O-06 按价值排，不阻塞当前可用性。
