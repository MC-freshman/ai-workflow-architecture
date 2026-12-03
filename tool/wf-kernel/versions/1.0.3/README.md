# wf-kernel 1.0.3（P-project-state P2）

4.0 统一内核（冻结发布态）。

- `run` 选版+状态+交接 · `verify` 独立复算+篡改即拒 · `dispatch/advance/submit` 生命周期
- `pipeline` 线性多阶段（门禁按 plan 声明分派：process/output-schema）
- `team` 团队工作流（fanout 多分支 + peer 子代理 + D-2 守卫 BRANCH_NOT_SUCCEEDED）
- `status` 四问（版本/步骤/阻塞/恢复）· `select` 选版+单来源 · `guard` 写策略（默认拒绝）

**1.0.3 新增（P-project-state）**：

- `--state-root`（run/verify/dispatch/advance/submitprobe/status/team/pipeline）：项目状态根参数化，默认 `E:\ai\share\projects`（共享侧单一副本，BP-4 用户指定共享路径）
- owner 单端 → **自助名册**（project-state/v0.1）：`owners` 名册内多端可写；名册外合法端首次写入自动加入并记 `roster` 事件；非法端名拒 `ROSTER_INVALID`；旧 `owner` 字段保留兼容
- `--policy`（guard）：写策略文件参数化
- `memory-check`：只读校验 `E:\ai\share\memory\index.json` 与盘面 sha（P-share-memory 留位，不写任何内容）

统一解释器：workbuddy 管理器环境 host/Scripts/python.exe。
写策略：workbuddy/runtime/tmp/4.0.0-p12/policy.json（默认拒绝，仅声明写区放行）。
