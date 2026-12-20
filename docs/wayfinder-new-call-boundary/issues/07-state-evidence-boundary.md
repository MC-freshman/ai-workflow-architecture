# 项目状态与证据边界

GitHub: #8
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 05

## Question

新调用边界里，哪些写入算“项目状态”、哪些算“平台私有证据”？由谁写、谁只能读？

需要裁定：

1. **写入面**：`share/projects` 是否只允许经新边界写入？现有 kernel `run/pipeline/team`、管理台、脚本直写路径如何收口？
2. **并发语义**：`expectedRev`、`STALE_REVISION`、`LOCK_BUSY`、原子提交是否都保留；新边界是否要在响应里返回 `stateRev` 与冲突详情？
3. **产物归属**：run 产物、`events.jsonl`、`evidence/` 是否继续只写本端 `runtime/runs`；调用方只拿摘要与路径引用，不拿内容？
4. **读面**：管理台/MCP 是否继续直接读盘，还是改为经边界查询？如果继续直读，如何避免出现第二份权威数据？
5. **guard**：写策略是否在边界统一执行；`--policy` 的归属与默认拒绝是否进契约。
6. **错误与幂等**：同一 `idempotencyKey` 重放时，状态如何返回；部分成功如何表达。

➡️ 推荐：`share/projects` 的唯一写入者是经新边界的 kernel；run 产物与证据继续平台私有，响应只返回 `path + sha256 + size` 摘要（P-project-state 已有载体）；管理台与 MCP 保持只读消费，不参与写；gate 写策略在边界统一执行，默认拒绝；`stateRev` 与冲突详情进响应；幂等重放返回同一 `callId/runId` 与当前状态，不重复派发。

## Comments

（待议）
