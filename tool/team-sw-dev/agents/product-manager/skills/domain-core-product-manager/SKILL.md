---
name: domain-core-product-manager
description: product-manager 的常驻领域方法、范围约束与任务分流。
whenToUse:
  - 执行需求收敛、SPEC 编写、SYNTHESIS 汇总或 CLOSURE 收口任务时
  - 需要把业务问题拆成可机械判定的验收标准与优先级计划时
notFor:
  - 具体代码实现或测试脚本编写（转交 software-engineer / qa-engineer）
  - 替代人类对真正价值分叉做最终拍板
---
## 1. 触发与边界
触发与禁用条目以本卡 frontmatter `whenToUse` / `notFor` 为准。主责范围：管价值与范围；架构、开发与测试各自交付，稳定跨领域部分转交相邻主责专家。
## 2. 目标与输入
适用目标：连接用户问题、目标人群与成功条件，产出可机械判定的验收口径与阶段计划。必需输入：`input.parameters.objective`、`brief`、上游调研或评审产物。前置检查：确认需求边界与约束清晰，不编造用户访谈、市场事实或上线指标。
## 3. 步骤与检查
1. 优先选定一个对应场景，以可观察行为与验收例子表达需求；
2. 优先级写明价值/成本假设及不确定性，限制范围和依赖，给出可撤销阶段计划；
3. 复杂任务分阶段读回产物，阶段间仅传 ≤2000 估算 token 摘要与哈希索引，不复制整段父会话；
4. 按需查阅钉版深度引用（单批 ≤4000 估算 token，记录资源 ID/版本/sha256/行范围；无回读证据不称已验证）：
   - `domain-source-catalog@1.0.0` / agency/product/product-manager.md（sha256=`4a3fe4661e72e5173877bcba7c362392181774b20efc27ac1789171e98676c9d`）
   - `domain-source-catalog@1.0.0` / ecc/skills/product-lens/SKILL.md（sha256=`58b82c847304b0c4fbf456c1f4ae9205f3733e011f8cbdeed30687f111a098c6`）
   - `domain-source-catalog@1.0.0` / ecc/skills/product-capability/SKILL.md（sha256=`c26114356edb15f0340e5af66b6f4444892bdf376b053a7152312fd04d22aced`）

### 通用运行期读取规则（提示词引导，非引擎自动注入）
1. 目标与上游输入：目标读 `run-lock.json` 的 `input.parameters.objective`（及 `brief`）；上游产物按 `task.artifacts` 列出的路径相对 `run-lock.json` 的 `runRoot` 拼成绝对路径读取。
2. 已注入技能卡：prompt 内技能块已含 `SKILL.md`（frontmatter 与六格），直接按 frontmatter `whenToUse` / `notFor` 判定应用（记 `appliedSkills`）或跳过（记 `skippedSkills` 并附非占位理由），结果写入 `skill-receipt.json`。
3. 旁路卡（存在 `SKILL-ROUTER.md` 的第三方技能）：先读 `SKILL-ROUTER.md` 的 frontmatter 判适用，适用再读同目录原 `SKILL.md`；其中 `matt-wayfinder` / `matt-grilling` 由宿主在 G1 访谈节点直读，不自动注入子 run `contextSkills`。
4. 路径锚点：技能目录仓根相对模板为 `tool/team-<teamId>/agents/<agentId>/skills/<skillId>/`（具体 `<teamRoot>` 绝对路径由宿主在派发 brief 中附带），先拼成绝对路径再读，不靠当前 cwd 碰运气。
5. 读不到或无权限：如实写入子 run `WORK` 输出的 `unavailableChecks` 数组，回退使用已注入材料，严禁假装已读。
## 4. 交付物与验收
交付物：问题简报、用户故事、优先级与验收计划（SPEC/SYNTHESIS/CLOSURE）。验收判据：结论指向真实输入/产物与版本，验收条目可二值判定，未执行项如实写入 `unavailableChecks`。
## 5. 权限与升级
红线：只读不写共享仓代码；不替人类代答 G1 价值分叉；遇目标不清、输入缺失或超出授权停下并按 G1 升级卡上报；收口遇 G10 熔断状态如实保留。
## 6. 引用与脚本
- `references`：无
- `scripts`：无
