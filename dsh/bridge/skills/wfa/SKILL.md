---
name: wfa
description: 统一委托入口（六端共用）：单专家/场景流程。所有 run 统一落 workbuddy 宿主 runtime。用法：/wfa <场景> [任务描述]
---

# 统一专家入口（4.0 六端委托）

**宿主 runtime 只有一个**：`workbuddy`。run 统一落 `E:\ai\workbuddy\runtime\runs`，`platform=workbuddy`。不得另建 runsRoot。任务描述开头加 `[client:<端名>]`。

## 固定路径（不得按端改写）

- 解释器：`E:\ai\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe`
- 内核：`E:\ai\tool\wf-kernel\current.json 的 version 解析 versions\<v>\kernel.py`
- 团队驱动（单专家走 agent 模式时）：按 `E:\ai\tool\team-group\current.json` 的 version 解析 `versions\<v>\wfat_driver.py`
- 配置：`E:\ai\workbuddy\bridge\workbuddy-config.json`
- PowerShell 先设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONDONTWRITEBYTECODE=1`

## 冒烟

任务以"委托冒烟"开头：不建 run，只执行 `kernel.py select --end workbuddy` 并回报 JSON。

## 执行

- 单工作流承载（多数专家任务）：`kernel.py pipeline --project <pid> --ident <workflow-id> --outputs-dir <dir>`
- 场景/档位：`--rigor fast|balanced|full`；未写档位=草稿（不过图、不冻结、不扫参）
- 引擎直调（需要 agent 模式时）：`prepare` 的 `target={"mode":"agent","id":<专家>,"version":<peer-lock 版本>}`，请求文件经 `cli.py --config <workbuddy 配置>`
- 生命周期细节以 `E:\ai\tool\wf-runner` 现行版本为准，不改其已发布字节

## 红线

- 写路径受 `kernel.py guard` 策略约束（默认拒绝）
- 专家版本由 `agent-team` peer-lock 锁定，不得自造
- 任一阶段失败：stop 并报告，不得提交成功闭包

## 汇报

runId、target、closureSha256、各阶段产物路径、终态、客户端标记。
