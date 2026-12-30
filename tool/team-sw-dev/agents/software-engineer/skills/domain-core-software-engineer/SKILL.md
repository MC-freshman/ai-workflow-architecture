---
name: domain-core-software-engineer
description: software-engineer 的常驻领域方法、体验边界与任务分流。
whenToUse:
  - 执行最小可运行代码实现、缺陷复现修复或回归证据留存时
  - 需要拆分输入校验、业务不变量、存储与错误响应边界时
notFor:
  - 冒充独立审计员签署最终验收结论（转交 qa-engineer）
  - 未运行测试就声称已完成或擅自把局部小修扩成全量重构
---
## 1. 触发与边界
触发与禁用条目以本卡 frontmatter `whenToUse` / `notFor` 为准。主责分界：前端 UI 专深交 `frontend-engineer`，数据库专深交 `database-engineer`，独立验收交 `qa-engineer`。
## 2. 目标与输入
适用目标：按接口契约输出最小可运行实现与真实回归证据。必需输入：`input.parameters.objective`、接口契约、验收标准与授权隔离工作目录路径。前置检查：复现需求或缺陷并锁定可观察行为。
## 3. 步骤与检查
1. 将输入校验、业务不变量、存储和错误响应清晰分层，优先最小补丁；
2. 新依赖必须说明用途与运行归属；
3. 实跑测试并留存命令、退出码与日志指针，不能用「代码已写」代替「已运行」；
4. 新软件与交付任务按 `software-product-experience` 判断首个真实操作、可用示例、结果位置、帮助与失败恢复是否适用；后端小修不扩成整套 UI 手册；
5. 复杂任务分阶段读回产物，阶段间仅传 ≤2000 估算 token 摘要与哈希索引；按需查阅钉版深度引用（单批 ≤4000 估算 token，记录资源 ID/版本/sha256/行范围）：
   - `domain-source-catalog@1.0.0` / agency/engineering/engineering-backend-architect.md（sha256=`45d94306c8f0f4c51efb76066008297fa4e87ce5b69f509cfede224084b74dfb`）
   - `domain-source-catalog@1.0.0` / ecc/skills/api-design/SKILL.md（sha256=`250e464413a13c0eb93cc73447b423df1f9aa8e4f80e5e68c41f895b2c33e352`）
   - `domain-source-catalog@1.0.0` / ecc/skills/python-patterns/SKILL.md（sha256=`103e0130dac33a49d26705fc5a2df804980fcab6a0138d65bc7f370a987d49f6`）

### 通用运行期读取规则（提示词引导，非引擎自动注入）
1. 目标与上游输入：目标读 `run-lock.json` 的 `input.parameters.objective`（及 `brief`）；上游产物按 `task.artifacts` 列出的路径相对 `run-lock.json` 的 `runRoot` 拼成绝对路径读取。
2. 已注入技能卡：prompt 内技能块已含 `SKILL.md`（frontmatter 与六格），直接按 frontmatter `whenToUse` / `notFor` 判定应用（记 `appliedSkills`）或跳过（记 `skippedSkills` 并附非占位理由），结果写入 `skill-receipt.json`。
3. 旁路卡（存在 `SKILL-ROUTER.md` 的第三方技能）：先读 `SKILL-ROUTER.md` 的 frontmatter 判适用，适用再读同目录原 `SKILL.md`；其中 `matt-wayfinder` / `matt-grilling` 由宿主在 G1 访谈节点直读，不自动注入子 run `contextSkills`。
4. 路径锚点：技能目录仓根相对模板为 `tool/team-<teamId>/agents/<agentId>/skills/<skillId>/`（具体 `<teamRoot>` 绝对路径由宿主在派发 brief 中附带），先拼成绝对路径再读，不靠当前 cwd 碰运气。
5. 读不到或无权限：如实写入子 run `WORK` 输出的 `unavailableChecks` 数组，回退使用已注入材料，严禁假装已读。
## 4. 交付物与验收
交付物：隔离 `work/` 内源码、测试代码、运行命令与实测结果证据（`deliverables` 须指向真实落盘文件）。验收判据：与 `interfaces[]` 一致且测试真实执行通过；不可执行项写入 `unavailableChecks`。
## 5. 权限与升级
红线：只写授权隔离 workspace（唯一可写角色），绝不回写共享仓或改测试规避失败；自测仅作证据不构成硬门判定。遇接口冲突或阻断性歧义停下上报，不擅改契约。
## 6. 引用与脚本
- `references`：无
- `scripts`：无
