# `docs/v-tables` 目录说明

本目录只放 V 表、模块矩阵、收尾核对与机检记录。历史版本保留，不覆盖、不删除。

## 现行入口（先看这些）

| 文件 | 说明 |
|---|---|
| `V-TABLE-v7.md` | **2026-11-16 最终执行 V 表**；P9–P13、74 adapter seam、trace 父子链、MCP 字段、gateway 1.0.2、conform 读数 |
| `PROJECT-CLOSEOUT-v7.md` | 收尾记录；用户终端权威 digest、未完成项（每项对应功能）与未优化项 |
| `V-TABLE-v7-CHECK.json` | V7 机检记录；表哈希、run、trace、conform、release-gate 与 Git 读数 |
| `P-TABLE-v7.md` | 2026-11-16 批准执行 P 表；P9–P13、gateway/74 seam/trace/MCP 与推送边界 |
| `V-TABLE-v6.md` | 2026-11-16 上一版执行 V 表（P1–P8；历史对照） |
| `V-TABLE-v6-CHECK.json` | V6 机检记录（历史） |
| `P-TABLE-v6.md` | 更新版 P 表（P1–P8；历史对照） |
| `GAP-ANALYSIS-v6.md` | 2026-11-16 外部实践对照与差距清单；16 项差距（P0 4 / P1 7 / P2 5）与来源登记 |
| `MODULAR-OPT-v6.md` | 2026-11-16 模块化优化项与自写/第三方替换影响面；M-01～M-10、七维影响面、78 模块分组矩阵与例外模块 |
| `V-TABLE-v5-MODULE-MATRIX.md` | 78 行模块矩阵；自写 / 软件接入 / 闭包 / 通道 / 写权限 / 健康 / 回退 |
| `V-TABLE-v5-MODULE-MATRIX.csv` | 与矩阵同数据的 CSV |

## 2026-11-15 V5 基线（保留，对照）

| 文件 | 说明 |
|---|---|
| `V-TABLE-v5.md` | 2026-11-15 执行 V 表；关键旧段落已按 2026-11-16 事实更正，最终以 V6 为准 |
| `V-TABLE-v5-view.html` | V5 自包含可视化页面；`domain-runs` 通道数已按 3 修正 |
| `V-TABLE-v5-REMAINING.md` | V5 剩余项路径；V7 现状已更正为“已执行首 script stage” |
| `V-TABLE-v5-PHASE-STATUS.md` | 阶段 0–6 状态与历史边界 |
| `V-TABLE-v5-CHECK.json` | V5 机检记录（历史） |
| `V-TABLE-v5-V9-V10-REGISTER.md` | V9/V10 按用户指令登记；明确不删除、不登录 |
| `PROJECT-CLOSEOUT.md` | V5 轮收尾核对与未完成项边界 |

## 更早历史基线（保留，不删）

| 文件 | 说明 |
|---|---|
| `V-TABLE.md`、`V-TABLE-view.html` | 更早的 V 表与视图 |
| `V-TABLE-v2.md` | V2 基线 |
| `V-TABLE-v3.md`、`V-TABLE-v3-MODULE-MATRIX.md` | V3 基线 |
| `V-TABLE-v4.md`、`V-TABLE-v4-MODULE-MATRIX.md` | V4 基线 |

历史文件是证据与对照，不是当前入口；不要用它们覆盖最终版。

## 当前状态一句话

V7 已执行：`_gateway 1.0.2` 发布（current 仍 1.0.1）；74 个可替换模块全部有 adapter slot/runtime seam，4 个 protected 拒绝替换，真实行为替换仍 0；真实 qoder-cn run `v6-trace-1794803111861` 成功（exit 0、stopped、248961ms），trace 3 spans 形成 plan→run→MCP 父子链；最终 conform **632 tests / 627 pass / 0 fail / 5 skipped**、digest `c3a7a0da21d6500f6970b6f07c16080bbb7bf80903d2bd64dd034c4f34383bd6`（本次执行环境，权威以用户终端复跑为准）。V9 全局 prune 仍 `RETAIN-BY-POLICY`；V10 `BLOCKED-AUTH`；V11 `EXCLUDED`。Git 推送在最终收口执行。
