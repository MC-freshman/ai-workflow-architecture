# V9 / V10 登记（2026-11-15）

## 登记结论

| 项 | 登记状态 | 本轮动作 | 不再是本轮动作 |
|---|---|---|---|
| V9 文件治理 | `REGISTERED-DONE-LIMIT` | 只读盘点、保留边界、证据登记 | 全局 prune、删除唯一 `restore-drill` |
| V10 平台原生补证 | `REGISTERED-BLOCKED-AUTH` | 七平台只读包与缺口登记 | 逐平台登录、UAC、厂商 GUI、真实模型调用 |

用户 2026-11-15 明确指令为“V9、V10 登记，剩下的继续完成”。本文件是该指令的落盘记录；未执行任何删除、清理、登录、UAC 或真实模型调用。

## V9 登记读数

- 只读范围：`inbox/backup`。
- 备份总量：64,112 文件 / 3,167,402,044 字节。
- 唯一恢复副本：`<workspace-root>\inbox\backup\qoder\runtime\manager-resources\6b088d89-39c0-482e-9faa-261403425166\restore-drill`，9,131 文件 / 364,301,949 字节。
- 证据文件：`RESTORE-VERIFIED.json` 存在；`REBUILD.json`、`wheels` 缺失。
- 决策：`RETAIN-BY-POLICY`（BP-7 不可重建件；删除需要用户明确政策例外）。
- 读取：`deletePerformed=false`、`prunePerformed=false`。
- 证据：`qoder-cn/runtime/maintenance/20261113-v-round/execution-v2/CLOSURE/PHASE6/v9-final-audit.json`。
- 已关闭的声明范围：D-175 三组重复 drill 回收 726,105,692 字节；D-176 33 条非 registered 链接清零。两者不扩展到全局 prune 或唯一恢复副本删除。

## V10 登记读数

- 范围：七平台只读包（codex / dsh / workbuddy / zcode / doubao / qoder / qoder-cn）。
- `nativeVerifiedCount=0`。
- `cliBusinessVerifiedCount=0`。
- `allReadbacksWriteFree=true`。
- `status=BLOCKED-AUTH`。
- `currentCriteriaElevenStepComplete=[doubao, qoder-cn]` 只表示行政步骤完成，不表示原生入口或业务模型已验证。
- `V10-P2` / `V10-P3` 仍为 `PENDING-AUTH`。
- 证据：`qoder-cn/runtime/maintenance/20261113-v-round/execution-v2/V10-P1/summary.json`、同目录七份平台 JSON、`V10-P2`、`V10-P3`。

## 为什么不能写成 DONE

- V9 的唯一 `restore-drill` 缺重建配方，按 BP-7 是“不可重建件”；删除它需要用户单独给出政策例外，当前没有。
- V10 的原生入口和业务模型调用必须逐平台由用户完成登录/UAC/厂商界面，并在当次授权下执行；只读盘点、行政 11 步完成、CLI 回读都不能替代。
- 把上述任一项写成“已完成”，就是拿只读、行政或候选证据冒称生产/业务完成，违反用户设定的验收红线。

## 后续若要做成 DONE，需要的最小输入

| 项 | 需要用户提供 | 完成后才能改写的状态 |
|---|---|---|
| V9 全局清理 | 明确的 BP-7 政策例外，指定允许删除的目录与保留目录 | `prunePerformed=true` 且有删除前后逐文件证据 |
| V10 单平台 | 该平台的登录态、UAC 同意、厂商 GUI 操作、模型额度与当次授权 | 该平台 `nativeVerified=true` / `cliBusinessVerified=true`；七台逐台登记，结论不互抄 |
