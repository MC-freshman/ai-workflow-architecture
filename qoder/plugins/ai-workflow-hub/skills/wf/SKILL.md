---
name: wf
description: 统一委托入口（六端共用）：运行一条工作流。所有 run 统一落 workbuddy 宿主 runtime。用法：/wf <workflow-id> [任务描述或目标路径] [--rigor fast]
---

# 统一工作流入口（4.0 六端委托）

**宿主 runtime 只有一个**：`workbuddy`。run 统一落 `E:\ai\workbuddy\runtime\runs`，`platform=workbuddy`。不得另建 runsRoot。任务描述开头加 `[client:<端名>]`。

## 固定路径（不得按端改写）

- 解释器：`E:\ai\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe`
- 内核：`E:\ai\tool\wf-kernel\current.json 的 version 解析 versions\<v>\kernel.py`
- 引擎：按 `E:\ai\workbuddy\bridge\workbuddy-config.json` 的 runner（`cli.py --config <该配置> --request <请求文件>`）
- PowerShell 先设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONDONTWRITEBYTECODE=1`

## 冒烟

任务以"委托冒烟"开头：不建 run，只执行 `kernel.py select --end workbuddy` 并回报 JSON。

## 执行

- 选版+状态+交接：`kernel.py run --project <pid> --ident <workflow-id> --end workbuddy`
- 多阶段执行（阶段产物由调用方提供，放 `--outputs-dir <dir>/<阶段ID>.json`）：`kernel.py pipeline --project <pid> --ident <workflow-id> --outputs-dir <dir> [--stages N]`
- 只查：`kernel.py status --project <pid>` / `select --end workbuddy`
- 引擎生命周期细节（attempt/门禁重算）以 `E:\ai\tool\wf-runner` 现行版本的 `engine.py` 为准，不改其已发布字节

## 红线

- 写路径受 `kernel.py guard` 策略约束（默认拒绝）
- 档位：未写档位=草稿；不过图、不冻结、不扫参
- 任一阶段失败：stop 并报告，不得提交成功闭包

## 汇报

runId、workflow@version、closureSha256、各阶段产物路径、终态、客户端标记。
