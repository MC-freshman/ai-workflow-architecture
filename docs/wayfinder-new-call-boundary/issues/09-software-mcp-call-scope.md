# 软件/MCP 调用纳入口径

GitHub: #10
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 05

## Question

软件调用要不要成为新调用边界的一等内容，还是继续作为工作流里的 `software-call` 阶段动作？

现状：

- `software/registry.json` 共 11 条，全部 `invocable:false`、`transports:[]`；软件调用经 `_connector` / `_gateway`，配方含 MCP 类（architecture-manager-mcp、research-workbench-mcp、xmind-mcp、ai-novel-platform-mcp）。盘上 `_connector current 1.0.8`，六端 `softwareGateway` 仍钉 `1.0.7`；`_gateway current 1.0.5`。
- 3.0-R2 已登记方向：软件面走“连接器 / MCP 链接调用”，不再由平台起真 CLI 子进程；D-60 的落差也指向同一裁定。
- 当前 `software-call` 是 runner 的阶段动作，八步固定链（declared → snapshot → profile → boundary → consent → arguments → idempotency → dispatch），幂等靠引擎算键 + 独占锚点。

需要裁定：

1. **v1 是否包含 `kind:"software"`**：调用方能否直接把一次软件调用当顶层请求？
2. **与 `software-call` 的关系**：顶层软件调用是复用八步链，还是绕过阶段直接进 `_gateway`？
3. **MCP 会话归属**：长驻 MCP 会话（`_gateway 1.0.5`）由谁持有、生命周期如何与新边界对齐；调用方是否只能拿到“任务已提交”的句柄？
4. **能力可见性**：`invocable:false` 与“可调用”的判据在新边界里如何表达；`CAPABILITY_UNAVAILABLE` 与 `SOFTWARE_DRIFT` 如何分开。
5. **不做什么**：明确不在本轮统一 CLI 子进程、不假装所有配方都有 `--tools`。

➡️ 推荐：v1 不把软件调用升为顶层 `kind`；`software-call` 继续作为工作流阶段动作，新边界只负责把 run 的 `software` 声明与锁摘要带回响应。在 schema 里保留 `kind:"software"` 的位置但标 `reserved / not implemented`。MCP 长驻会话归 `_gateway`，新边界不持有会话；只把“配方解析 + 快照冻结 + 本体登记”与“可派发”分开报告，避免 D-60 式假绿。若用户要把连接器/MCP 抬为顶层调用，另立一张票重画，不在 v1 顺手扩。

## Comments

（待议）
