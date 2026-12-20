# 边界层面与所有者

GitHub: #2
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: —

## Question

“新调用边界”到底画在哪一层，归谁维护？

候选层面：

- **A. 调用方 → wf-kernel**：kernel 是唯一公开入口；runner 退为内核内部的执行器。边界内容 = 请求信封、选版、项目状态、派发、证据回读。
- **B. wf-kernel → wf-runner**：只重画内核到执行器的派发契约，调用方仍按现状进入。
- **C. A + B 同时重画**：公开入口与内部派发各有一份契约。
- **D. 新增独立 facade / 服务**：在 kernel 之外另起一层，管理台与六端都调它。

同时要定：

1. 契约的所有者：`wf-kernel`、`runtime-contracts`、新共享仓，还是管理台？
2. 契约的版本载体：kernel 新子命令 / 新 schema 文件 / 新版本目录 / 新仓？
3. 是否触碰 BP-1 的“仓的数量可变”条款（新增仓须审计 + 用户授权）？

➡️ 推荐 **A**：边界 = 调用方 → `wf-kernel` 的公开调用契约；`wf-runner` 保持内部执行器，不在本轮重画。契约实现归 `wf-kernel`，schema 归 `runtime-contracts` 的新版本（`ai-call/v1`），不新增共享仓。理由：六端当前已经经 kernel 走；真正的分叉在入口壳与 kernel 的默认值/宿主，而不是 kernel→runner 的内部派发。新增仓成本高且当前没有必要。

## Comments

（待议）
