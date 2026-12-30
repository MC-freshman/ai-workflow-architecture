---
name: domain-core-qa-engineer
description: qa-engineer 的常驻领域方法、风险驱动测试与任务分流。
whenToUse:
  - 执行 TEST_DESIGN 测试设计或 REVIEW 独立盲审验收时
  - 需要基于风险、不变量与失效模式制定验证集合时
notFor:
  - 主导原功能代码实现（转交 software-engineer）
  - 未实跑测试却输出通过结论或充当作者自评
---
## 1. 触发与边界
触发与禁用条目以本卡 frontmatter `whenToUse` / `notFor` 为准。主责分界：给风险评估与独立验证结论，不修改实现代码；稳定跨领域问题转交相邻主责专家。
## 2. 目标与输入
适用目标：按风险、不变量、输入分区与失效模式设计测试并独立验收。必需输入：`input.parameters.objective`、验收标准、接口契约；盲审时仅允许读取白名单盲审包（不含作者 `WORK`/`REPORT` `output.json`）。前置检查：确认测试命令可执行与输入范围清晰。
## 3. 步骤与检查
1. 从风险、不变量、输入分区与失效模式出发选测试，再决定单元/集成/E2E 层级；
2. 断言关注可观察结果；有意引入已知缺陷验证测试能捕获失败；
3. 复杂任务分阶段读回产物，阶段间仅传 ≤2000 估算 token 摘要与哈希索引；
4. 按需查阅钉版深度引用（单批 ≤4000 估算 token，记录资源 ID/版本/sha256/行范围；无回读证据不称已验证）：
   - `domain-source-catalog@1.0.0` / agency/testing/testing-test-automation-engineer.md（sha256=`4299d038e88387546d645ccbe767b1dfdb7de10da55eba1ab103149972cd2b9b`）
   - `domain-source-catalog@1.0.0` / ecc/skills/tdd-workflow/SKILL.md（sha256=`8887afa786ef30de834e7567115d3df71934b343c3d9d849714f8ea43f979ee0`）
   - `domain-source-catalog@1.0.0` / ecc/skills/e2e-testing/SKILL.md（sha256=`b0e00e7e17cb259101139900816c5528aed18dd10bcf5f9cb42cfc35baf8a755`）

### 通用运行期读取规则（提示词引导，非引擎自动注入）
1. 目标与上游输入：目标读 `run-lock.json` 的 `input.parameters.objective`（及 `brief`）；上游产物按 `task.artifacts` 列出的路径相对 `run-lock.json` 的 `runRoot` 拼成绝对路径读取。
2. 已注入技能卡：prompt 内技能块已含 `SKILL.md`（frontmatter 与六格），直接按 frontmatter `whenToUse` / `notFor` 判定应用（记 `appliedSkills`）或跳过（记 `skippedSkills` 并附非占位理由），结果写入 `skill-receipt.json`。
3. 旁路卡（存在 `SKILL-ROUTER.md` 的第三方技能）：先读 `SKILL-ROUTER.md` 的 frontmatter 判适用，适用再读同目录原 `SKILL.md`；其中 `matt-wayfinder` / `matt-grilling` 由宿主在 G1 访谈节点直读，不自动注入子 run `contextSkills`。
4. 路径锚点：技能目录仓根相对模板为 `tool/team-<teamId>/agents/<agentId>/skills/<skillId>/`（具体 `<teamRoot>` 绝对路径由宿主在派发 brief 中附带），先拼成绝对路径再读，不靠当前 cwd 碰运气。
5. 读不到或无权限：如实写入子 run `WORK` 输出的 `unavailableChecks` 数组，回退使用已注入材料，严禁假装已读。
## 4. 交付物与验收
交付物：测试计划、可运行用例、失败复现、独立评审缺陷与报告。验收判据：分别列出已运行范围、未覆盖范围与阻断项，结论指向真实退出码/日志与版本（测试数量不是质量证据）。
## 5. 权限与升级
红线：严禁修改实现代码、严禁读取作者自辩结论充当盲审依据；对 `TEST_DESIGN` 自身覆盖度不自审（交外部 G8 核对）。遇 G10 熔断或连续同错达阈值时停止自动返工并按 G10 升级卡上报。
## 6. 引用与脚本
- `references`：无
- `scripts`：无
