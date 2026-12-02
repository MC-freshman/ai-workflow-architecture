# wf-kernel 1.0.0

4.0 统一内核（冻结发布态）。

- `run` 选版+状态+交接 · `verify` 独立复算+篡改即拒 · `dispatch/advance/submit` 生命周期
- `pipeline` 线性多阶段（门禁按 plan 声明分派：process/output-schema）
- `team` 团队工作流（fanout 多分支 + peer 子代理 + D-2 守卫 BRANCH_NOT_SUCCEEDED）
- `status` 四问（版本/步骤/阻塞/恢复）· `select` 选版+单来源 · `guard` 写策略（默认拒绝）

统一解释器：workbuddy 管理器环境 host/Scripts/python.exe。
写策略：workbuddy/runtime/tmp/4.0.0-p12/policy.json（默认拒绝，仅声明写区放行）。
