---
name: wfat
description: 统一委托入口（六端共用）：召唤专家团执行任务。run 落本端 runtime（P-project-state 后 run 分端），项目状态共享于 E:\ai\share\projects。用法：/wfat <团队|场景> "<任务描述>" [--rigor fast]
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

## 冒烟（优先执行）

用户任务以"委托冒烟"开头时：**不要 start-team**。只运行内核只读查询并原样回报 JSON：

```
kernel.py status --project p-smoke-qoder-cn --end qoder
```

## 团队流程（非冒烟任务）

1. `wfat_driver.py --config E:\ai\qoder\bridge\qoder-config.json start-team --team team-<键> --objective "<任务>" --rigor fast`，记 runId/plannedStages/expandedGraphSha256（run 落本端 runtime/runs）
2. 循环 `step`：work-order→填 JSON→submit；FANOUT_→`fanout`→各子 run 循环→`complete-fanout`（不得手工填 FANOUT 产物）；script→驱动已执行；terminal→结束
3. `close`：status=ok 才算完成；REVIEW_BLOCKED→按缺陷修→`repair`→重新 step，**不得** `--accept-blocked`

## 内核等价路径（推荐）

```
kernel.py team --project <pid> --team <team> --objective "<任务>" --end qoder \
  --outputs-dir <父阶段产物目录> --child-outputs-dir <子阶段产物目录> --rigor fast
```

## 红线

- 任一子 run 失败：stop 父 run，报告失败 id 与错误，不得提交成功闭包（D-2 守卫）
- 专家阶段必须走子 run（版本由 peer-lock 锁定），不得代写
- 不改 `E:\ai\tool`、`E:\ai\agent` 已发布字节；写路径受 `kernel.py guard` 约束（默认拒绝）
- 审计类 agent（qa-engineer）只读
- 已知缺陷 D-185/D-186（wfat_driver 非 fanout 专家阶段 peer/信封）：未修前按临时处置并留证

## 汇报

runId、团队、展开图哈希、每阶段产物路径、闭包 status 与 peerRuns（含 branch）、客户端标记、`platform=qoder`。

## 共享记忆（P-share-memory）

任务开始前先读 `E:\ai\share\memory\global.md`；按需读 `wiki\<主题>.md` 与 `notes\<主题>\<笔记>.md`。
写入遵守：只写三类（已验证规则 / 计划 / 陷阱）；每条带 `evidence_ref`；不写凭据与私有会话原文；写入经约定入口（当前候选 `memory_tool.py`）。
