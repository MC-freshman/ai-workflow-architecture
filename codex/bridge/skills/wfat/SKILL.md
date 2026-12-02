---
name: wfat
description: 统一委托入口（六端共用）：召唤专家团执行任务。所有 run 统一落 workbuddy 宿主 runtime。用法：/wfat <团队|场景> "<任务描述>" [--rigor fast]
---

# 统一委托入口（4.0 六端委托方案）

**宿主 runtime 只有一个**：`workbuddy`（先例：qoder-cn→qoder、codebuddy→workbuddy）。无论你在哪个客户端，本技能都把 run 落到 `E:\ai\workbuddy\runtime\runs`，`platform=workbuddy`。**不得**为本端另建 runsRoot。

## 客户端标记

执行任何命令前，在任务描述开头加上你的客户端名，格式：`[client:<端名>]`（如 `[client:codex]`）。该标记进入 objective 与台账，用于六端冒烟对账。

## 固定路径（全部客户端共用，不得按端改写）

- 解释器：`E:\ai\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe`
- 内核：`E:\ai\tool\wf-kernel\current.json 的 version 解析 versions\<v>\kernel.py`（status/select/verify/guard 等只读或受策略命令）
- 团队驱动：按 `E:\ai\tool\team-group\current.json` 的 version 解析 `E:\ai\tool\team-group\versions\<v>\wfat_driver.py`
- 配置：`E:\ai\workbuddy\bridge\workbuddy-config.json`
- 命令走 PowerShell，先设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONDONTWRITEBYTECODE=1`

## 冒烟（六端对账用，优先执行）

用户任务以"委托冒烟"开头时：**不要 start-team**。只运行内核只读查询并原样回报 JSON：

```
kernel.py status --project p-smoke-<端名>
```

## 团队流程（非冒烟任务）

1. `start-team --team team-<键> --objective "<任务>" --rigor fast`，记 runId/plannedStages/expandedGraphSha256
2. 循环 `step`，按 kind 分支：work-order→填 JSON→submit；peer→起子 run→子 run step/submit 到 succeeded→complete-peer；FANOUT_→`fanout` 并发起全部分支→各子 run 循环→`complete-fanout`（**不得手工填 FANOUT 产物**）；script→驱动已执行；terminal→结束
3. `close`：status=ok 才算完成；REVIEW_BLOCKED→按缺陷修→`repair`→重新 step，**不得** `--accept-blocked`

## 内核等价路径（推荐，4.0）

线性或团队任务可用内核一条命令承载（含 D-2 守卫：任一子 run 非 succeeded 拒绝提交）：

```
kernel.py team --project <pid> --team <team> --objective "<任务>" \
  --outputs-dir <父阶段产物目录> --child-outputs-dir <子阶段产物目录> \
  --rigor fast
```

## 红线

- 任一子 run 失败：stop 父 run，报告失败 id 与错误，不得提交成功闭包
- 专家阶段必须走子 run（版本由 peer-lock 锁定），不得代写
- 不改 `E:\ai\tool`、`E:\ai\agent` 已发布字节；写路径受 `kernel.py guard` 策略约束（默认拒绝）
- 审计类 agent（qa-engineer）只读

## 汇报

runId、团队、展开图哈希、每阶段产物路径、闭包 status 与 peerRuns（含 branch）、客户端标记。
