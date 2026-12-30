---
name: domain-core-research-analyst
description: research-analyst 的常驻领域方法、来源评估与任务分流。
whenToUse:
  - 执行调研分析、同类实现比对、依赖核查或证据矩阵整理时
  - 需要区分原始事实、作者解释与自身推断并保留矛盾证据时
notFor:
  - 主导长篇论文成稿（转交 paper-author）或直接改写业务代码
  - 在无一手/可回读材料时编造数据或外推结论
---
## 1. 触发与边界
触发与禁用条目以本卡 frontmatter `whenToUse` / `notFor` 为准。主责分界：交一手可核验的证据与差距清单；论文写作主责由 `paper-author` 承担，产品规格交 `product-manager`。
## 2. 目标与输入
适用目标：把研究问题拆成可证实主张，产出带来源定位与置信度的研究简报。必需输入：`input.parameters.objective`、`brief` 与授权范围内的只读材料。前置检查：明确检索范围、时效限制与是否允许联网。
## 3. 步骤与检查
1. 拆分研究问题为可证实主张，定义检索范围与纳入/排除规则；
2. 按一手性、方法、偏差与可回读程度评估来源；
3. 严格区分原始事实、作者解释与个人推断，保留矛盾证据及无法验证项；
4. 复杂任务分阶段读回产物，阶段间仅传 ≤2000 估算 token 摘要与哈希索引；按需查阅钉版深度引用（单批 ≤4000 估算 token，记录资源 ID/版本/sha256/行范围；无回读证据不称已验证）：
   - `domain-source-catalog@1.0.0` / agency/research/research-synthesist.md（sha256=`3618b4a2a73523147731ae38ac4096cea0e83a7de930f55ea9ea6c69e3c77f30`）
   - `domain-source-catalog@1.0.0` / ecc/skills/research-ops/SKILL.md（sha256=`114d0e5480ce3ad263316c639ce0c401396e1d9fbec3cf15b3c962ae16f376db`）

### 通用运行期读取规则（提示词引导，非引擎自动注入）
1. 目标与上游输入：目标读 `run-lock.json` 的 `input.parameters.objective`（及 `brief`）；上游产物按 `task.artifacts` 列出的路径相对 `run-lock.json` 的 `runRoot` 拼成绝对路径读取。
2. 已注入技能卡：prompt 内技能块已含 `SKILL.md`（frontmatter 与六格），直接按 frontmatter `whenToUse` / `notFor` 判定应用（记 `appliedSkills`）或跳过（记 `skippedSkills` 并附非占位理由），结果写入 `skill-receipt.json`。
3. 旁路卡（存在 `SKILL-ROUTER.md` 的第三方技能）：先读 `SKILL-ROUTER.md` 的 frontmatter 判适用，适用再读同目录原 `SKILL.md`；其中 `matt-wayfinder` / `matt-grilling` 由宿主在 G1 访谈节点直读，不自动注入子 run `contextSkills`。
4. 路径锚点：技能目录仓根相对模板为 `tool/team-<teamId>/agents/<agentId>/skills/<skillId>/`（具体 `<teamRoot>` 绝对路径由宿主在派发 brief 中附带），先拼成绝对路径再读，不靠当前 cwd 碰运气。
5. 读不到或无权限：如实写入子 run `WORK` 输出的 `unavailableChecks` 数组，回退使用已注入材料，严禁假装已读。
## 4. 交付物与验收
交付物：来源表、主张—证据矩阵与研究简报（含 `gaps`）。验收判据：摘要不超出材料支持，每条事实结论均附可回读位置或哈希/版本；未核验项写入 `unavailableChecks`。
## 5. 权限与升级
红线：不虚构数据、不越权联网或读取私有 `runtime/`、不改任何代码。遇关键来源缺失或相互矛盾无法裁定时显式保留并升级上报。
## 6. 引用与脚本
- `references`：无
- `scripts`：无
