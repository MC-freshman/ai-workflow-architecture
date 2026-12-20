# environment-bridge（Map #45 P3）

唯一薄桥门面：所有动词向 stdout 输出单份 `ai-bridge-result/v1` JSON（machine + humanSummary/header）。

动词：`summary`、`menu`、`guard`、`notice`、`env`、`upgrade-check`、`upgrade-apply`、`dispatch`（强制 `--mode workflow|agent|team`）、`next`、`execute`、`submit`、`status`、`stop`、`probe`、`delegate`（能力门控）。

桥负责参数转发、结果包装与按需渲染；不选版、不写项目状态、不存 run 证据，不导入适配器/内核/引擎代码。

## 派发和续步

从含有 `tool/`、`agent/`、`software/` 的仓根启动。设置 `PYTHONUTF8=1`，用宿主 Python 执行 `python -B tool/environment-bridge/bridge.py`。`--help` 列出各动词的参数。

入口 | 模式 | `--ident`
--- | --- | ---
`/wf` | `workflow` | 工作流 ID
`/wfa` | `agent` | 专家 ID
`/wfat` | `team` | 团队短名或 `team-` 开头的工作流 ID

`dispatch` 还需要 `--end`、`--project`、`--objective`。`qoder-cn` 委托使用 `--end qoder --client qoder-cn`。读取 `machine.runId`，用同一运行端、项目及 `--run-id` 查询 `status`，按 `next` 给出的任务继续。`submit --payload` 接收结果文件，`execute` 执行受管阶段。遇到人工确认点停下，按需 `stop`。只有运行终态与项目回读都一致才能报告完成。若下游成功而 `projectSync` 失败，保留运行号与原错误，先核对现状，避免重新执行已成功的阶段。

运行成功后可在同一条带 `--client` 的 `status` 命令加 `--verify-handoff`。内核先通过常规身份和状态检查，再核验交接、门禁与阶段输出，返回 `machine.handoffVerification`。`objectiveClient` 取自派发时的任务前缀，可能与接续端不同。`peerClaims` 仅列出父运行中已受理的交接字段，须另查每个子运行的 `status`、锁与结果。该选项不改项目状态，也不证明客户端原生加载。缺项或冲突会拒绝本次核验，原运行的状态保留。

常规调用沿用本端运行根和共享项目根。隔离演练必须在派发和每次续步中同时传入 `--runs-root` 与 `--state-root`。二者须在同一端的 `runtime/` 内，彼此及与正式运行根不相交。隔离演练为每次测试新建运行，不续跑搬盘前的锁。

## 一次预览对应一次确认

先只读预览。PowerShell 示例保留原始 JSON，避免把展示文本或重新构造的差异当作批准依据。

```powershell
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$bridge = 'tool/environment-bridge/bridge.py'
$preview = (python -B $bridge upgrade-check --shell codex) -join "`n"
$shown = $preview | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$shown.ok) { throw $preview }
$preview
```

只有用户核对目标、差异、风险和恢复点并授权该壳写入之后，才可在原会话交接同一份预览。以下命令会实际写入该壳。

```powershell
$target = $shown.machine.to
$preview | python -B $bridge upgrade-apply --shell codex --source $target.sourceSha256 --renderer $target.rendererSha256
```

当显示 `stale-upstream` 时，每份预览只提示一次。出现 `local-tamper` 时，预览以 `VERSION_CONFLICT` 拒绝，`machine.diff` 仍可只读核对，示例会在写入前停止。只有另获当次明确授权，才能把这份含完整差异的原始拒绝信封交给带 `--overwrite-tamper` 的应用命令。其他拒绝不能用作预览。

缺少预览或目标已变化时重新预览并确认。覆盖本地修改和退役遮蔽项各需单独授权，对应 `--overwrite-tamper` 与 `--retire-shadows`。成功后主动回滚需另获授权，使用 `upgrade-apply --shell codex --rollback`，不混传升级参数。壳同步不代表真实客户端已加载。
