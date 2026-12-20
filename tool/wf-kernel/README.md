# wf-kernel

工作流的选取、派发、状态与交接。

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

**1.0.3 基线**：`--state-root`（默认 `<仓根>/share/projects`）、owner 自助名册（project-state/v0.1）、`--policy`、memory-check 留位。

使用当前运行端登记的宿主解释器。
写入前运行 `guard --policy <本端策略> --path <目标路径>`，仅允许策略列出的写区。

## 运行入口

使用 `dispatch` 派发新运行。`pipeline` 与 `team` 保留各自独立的参数和执行入口。运行前用相应子命令的 `--help` 核对参数，并明确指定本端。

## 终态交接复核

`run-status --run-id <id> --end <platform> --client <client> --verify-handoff` 在常规状态成功返回后，用该平台钉住的运行器和契约核验已成功运行的锁、交接身份、终态、阶段产物与门禁字节。可传 `--project` 核对共享项目的派发记录。结果仅含摘要与引用，不返回任务或报告正文。缺失、未闭合或不一致会拒绝核验。该操作不生成或修复交接。
