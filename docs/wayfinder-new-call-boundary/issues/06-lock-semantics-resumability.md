# 锁语义与可续跑性

GitHub: #7
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 03, 05

## Question

新调用边界要把哪些东西钉进锁，才能满足 BP-4 的“续跑版本一致性校验，不一致即拒绝、不得静默换版”？

需要裁定：

1. **契约自身是否入锁**：`ai-call/v1` 的 schema 版本是否进 `run-lock`？如果契约升级，旧 run 还能不能续跑？
2. **宿主是否入锁**：解释器路径、环境摘要、runner/contracts/scanner 版本是否都进锁？换宿主算不算换版？
3. **既有字段保留**：`resources[].version`、`contentManifestSha256`、`dependencies[].source.sha256`、`expandedGraphSha256`、`selection`、`execution` 是否原样保留？
4. **校验时机与归属**：只在续跑入口校验，还是每次 `advance` / `submit` 都校验？谁来执行校验？研究事实：资源级校验在 runner 的 `verify/plan`（`engine.py:1211-1232,1255-1277`），`wf-kernel verify` 只比项目状态的选择摘要与交接包（`kernel.py:1029-1048`），**不读 `run-lock.resources`**。新边界是包一层 runner 校验，还是新增一个统一 verifier？
5. **现有空白**：`dependencies[].source.sha256` 记录但不复检；平台 config 字节不入锁（只比 runner/scanner 路径与 contracts 代际）；`selection` 与当前指针/默认值不一致不复检；`SOURCE.json` 的 `snapshot` 字符串从不解析。哪些补进校验、哪些明确“不比”，要逐项裁定。
6. **拒绝形态**：`VERSION_CONFLICT`、`LOCK_DRIFT`、`REVISION_CONFLICT`、`CAPABILITY_UNAVAILABLE` 的边界；错误里要带哪些可操作信息（旧值/新值/来源/恢复入口）。
7. **已接受的哈希漂移**：用户 2026-12-10 明示“六个技能旧哈希已变、旧 run-lock 会显式不一致”。研究实测为六个 `matt-*` 技能的原地重写；现有 run-lock 未检出这些行，首个显式钉点是 `software-architect 1.0.2` 的 tool-lock；同形历史样本是 `team-group@1.0.0`。这应作为负例测试，而不是被静默修复；新边界如何保证这类不一致被看见？

➡️ 推荐：契约版本、目标资源版本、`tool-lock` 源哈希、`contentManifestSha256`、展开图哈希、runner/contracts/scanner 版本、宿主环境摘要，全部入锁。**校验归属写清**：新边界调用 runner 的 `verify/plan` 作为资源级校验（不要在 kernel 里复制一份），kernel 只做项目状态与交接校验；如果要统一入口，就把 runner 校验结果作为边界的结构化字段返回。任何不一致一律拒绝并返回差异，不提供“自动迁移”隐式路径；`CAPABILITY_UNAVAILABLE` 只用于“当前环境确实做不到”，不得用来掩盖版本冲突。`dependencies[].source.sha256` 与平台 config 哈希是否补进校验，必须逐项裁定并在负例里体现；已接受的旧哈希漂移作为固定负例进入验收。

## Comments

（待议）
