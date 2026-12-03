# wf-kernel 1.0.5（D-187–D-192 修复）

4.0 统一内核（冻结发布态）。

- `run` 选版+状态+交接 · `verify` 独立复算+篡改即拒 · `dispatch/advance/submit` 生命周期
- `pipeline` 线性多阶段（门禁按 plan 声明分派：process/output-schema）
- `team` 团队工作流（fanout 多分支 + peer 子代理 + D-2 守卫 BRANCH_NOT_SUCCEEDED）
- `status` 四问（版本/步骤/阻塞/恢复）· `select` 选版+单来源 · `guard` 写策略（默认拒绝）
- `memory-check` 共享记忆库只读一致性校验（越界路径、孤儿页面、结构错误均结构化处理）

**1.0.5 修复**：
- D-187：`ENDS` 的 runner/contracts/scanner 从六端 `<端>-config.json` 读取，不再硬编码。
- D-188：项目 id 必须是单一路径段（`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`，拒绝 `.`/`..`），且解析后仍在状态根内。
- D-189/D-190/D-191：`memory-check` 对 index 越界路径报 `outside_root`、对未登记页面报 `orphan`、对结构错误报 `INVALID_INDEX`（exit 2）。
- D-192：`project_state.load` 把无效 JSON/非对象 state 转 `INVALID_STATE`；`status` 输出结构化 JSON、exit 2。

**1.0.3 基线**：`--state-root`（默认 `E:\ai\share\projects`）、owner 自助名册（project-state/v0.1）、`--policy`、memory-check 留位。

统一解释器：workbuddy 管理器环境 host/Scripts/python.exe。
写策略：workbuddy/runtime/tmp/4.0.0-p12/policy.json（默认拒绝，仅声明写区放行）。
