---
name: wf
description: 统一委托入口（六端共用）：运行一条工作流。run 落本端 runtime（P-project-state 后 run 分端），项目状态共享于 E:\ai\share\projects。用法：/wf <workflow-id> [任务描述或目标路径] [--rigor fast]
---

# 统一委托入口（P-project-state：run 分端 + 状态共享）

**运行落点 = 本端**：run 落 `E:\ai\qoder\runtime\runs`，`platform=qoder`。不得写其他端的 runtime。
**委托关系**：本客户端无自有 runner，委托 qoder（platform=qoder）。
**项目状态 = 共享单一副本**：`E:\ai\share\projects`（所有端读写同一份；多端同项目直接开工由 owners 名册 + 乐观并发裁决，内核 1.0.3 起）。
任务描述开头加客户端标记 `[client:qoder-cn]`。

## 固定路径（不得按端改写解释器）

- 解释器：`E:\ai\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe`（内核宿主）
- 内核：按 `E:\ai\tool\wf-kernel\current.json` 的 version 解析 `versions\<v>\kernel.py`（1.0.3：--state-root/--policy 参数化）
- 本端配置：`E:\ai\qoder\bridge\qoder-config.json`
- PowerShell 先设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONDONTWRITEBYTECODE=1`

## 冒烟

任务以"委托冒烟"开头：不建 run，只执行 `kernel.py select --end qoder` 并回报 JSON。

## 执行

- 选版+状态+交接：`kernel.py run --project <pid> --ident <workflow-id> --end qoder`（状态默认落 `E:\ai\share\projects`，可用 `--state-root` 覆盖）
- 多阶段执行：`kernel.py pipeline --project <pid> --ident <workflow-id> --end qoder --outputs-dir <dir> [--stages N]`
- 只查：`kernel.py status --project <pid> --end qoder` / `kernel.py select --end qoder`
- 引擎生命周期细节以 `E:\ai\tool\wf-runner` 现行版本的 `engine.py` 为准，不改其已发布字节

## 红线

- run 产物、证据、锁只写本端 runtime；项目状态只写共享区 `E:\ai\share\projects`
- 写路径受 `kernel.py guard` 约束（默认拒绝；`--policy` 可换策略文件）
- 档位：未写档位=草稿；不过图、不冻结、不扫参
- 任一阶段失败：stop 并报告，不得提交成功闭包

## 汇报

runId、workflow@version、closureSha256、各阶段产物路径、终态、客户端标记、`platform=qoder`。

## 共享记忆（P-share-memory）

任务开始前先读 `E:\ai\share\memory\global.md`；按需读 `wiki\<主题>.md` 与 `notes\<主题>\<笔记>.md`。
写入遵守：只写三类（已验证规则 / 计划 / 陷阱）；每条带 `evidence_ref`；不写凭据与私有会话原文；写入经约定入口（当前候选 `memory_tool.py`）。
