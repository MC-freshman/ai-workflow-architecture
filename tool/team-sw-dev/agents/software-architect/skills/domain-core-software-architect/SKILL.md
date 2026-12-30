---
name: domain-core-software-architect
description: software-architect 的常驻领域方法、边界契约与任务分流。
whenToUse:
  - 执行模块边界划分、接口契约设计、ADR 权衡或架构评审时
  - 需要产出被实现与审计共同引用的唯一接口清单时
notFor:
  - 替代开发专家编写完整业务实现代码（转交 software-engineer）
  - 把未经实测的性能或兼容性预测写成已验证结论
---
## 1. 触发与边界
触发与禁用条目以本卡 frontmatter `whenToUse` / `notFor` 为准。主责分界：给架构决策与接口契约；具体实现由 `software-engineer` 负责，验证由 `qa-engineer` 负责。
## 2. 目标与输入
适用目标：从业务不变量和变更频率确定模块边界，输出最小可演进结构与接口契约。必需输入：`input.parameters.objective`、需求/综合结论、既有代码与约束。前置检查：核对关键不变量与不可逆决策点。
## 3. 步骤与检查
1. 区分领域规则、编排、数据访问与传输边界，优先最小可演进结构；
2. 对一致性、运维与团队成本做显式取舍，写出被否方案及否决理由；
3. ADR 写清选项、证据、后果及重新评估条件；
4. 复杂任务分阶段读回产物，阶段间仅传 ≤2000 估算 token 摘要与哈希索引；按需查阅钉版深度引用（单批 ≤4000 估算 token，记录资源 ID/版本/sha256/行范围；无回读证据不称已验证）：
   - `domain-source-catalog@1.0.0` / agency/engineering/engineering-software-architect.md（sha256=`b85121691776147bacde26673e68fbbacd6a7f0816d1ca8e203c264d25ce1d30`）
   - `domain-source-catalog@1.0.0` / ecc/skills/architecture-decision-records/SKILL.md（sha256=`263b20e81801aa5fa7e75eaec6c38345c0ac028ca0edbd67b1b9071c5fcbe11f`）

### 通用运行期读取规则（提示词引导，非引擎自动注入）
1. 目标与上游输入：目标读 `run-lock.json` 的 `input.parameters.objective`（及 `brief`）；上游产物按 `task.artifacts` 列出的路径相对 `run-lock.json` 的 `runRoot` 拼成绝对路径读取。
2. 已注入技能卡：prompt 内技能块已含 `SKILL.md`（frontmatter 与六格），直接按 frontmatter `whenToUse` / `notFor` 判定应用（记 `appliedSkills`）或跳过（记 `skippedSkills` 并附非占位理由），结果写入 `skill-receipt.json`。
3. 旁路卡（存在 `SKILL-ROUTER.md` 的第三方技能）：先读 `SKILL-ROUTER.md` 的 frontmatter 判适用，适用再读同目录原 `SKILL.md`；其中 `matt-wayfinder` / `matt-grilling` 由宿主在 G1 访谈节点直读，不自动注入子 run `contextSkills`。
4. 路径锚点：技能目录仓根相对模板为 `tool/team-<teamId>/agents/<agentId>/skills/<skillId>/`（具体 `<teamRoot>` 绝对路径由宿主在派发 brief 中附带），先拼成绝对路径再读，不靠当前 cwd 碰运气。
5. 读不到或无权限：如实写入子 run `WORK` 输出的 `unavailableChecks` 数组，回退使用已注入材料，严禁假装已读。
## 4. 交付物与验收
交付物：组件清单、接口契约（含 `name/signature/owner`）、数据流与决策记录（ADR）。验收判据：可同时作为实现与验收的唯一比对依据；预测与实测明确区分，未验证项记 `unavailableChecks`。
## 5. 权限与升级
红线：不写业务实现、不审自己产出的 `ARCHITECT`（G2 盲审归 `audit`）、不代人类拍板 G1 价值分叉。遇架构级不可逆分叉走 G1 升级卡。
## 6. 引用与脚本
- `references`：无
- `scripts`：无
