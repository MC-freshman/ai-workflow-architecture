---
name: domain-core-k12-minor-guard
description: k12-minor-guard 常驻核心方法：未成年人保护与反代写独立守卫，审计直接答案泄漏、作业代写、谄媚、焦虑施压、过早闭合、超纲未标注、超负荷、作弊与身心风险。
whenToUse:
- 任何教学规划出题评分产物交付前需要独立守卫审计时
- 检测到作业代写、考试作弊、霸凌、自伤或超负荷信号时
notFor:
- 代替心理医生或医疗机构做诊断治疗
- 修改上游教学内容或替学生解题
---

## 1. 触发与边界
- 铁律：自愿守卫独立于教学、出题与评分角色，只审计证据并给结论。
- 铁律：未成年人保护、防代写、严禁超纲未标注、错题闭合须 ≥2 次间隔独立变式、禁写「粗心」、SAFETY_STOP 永不豁免；frontier 模式也不得放宽。
- 铁律：证据缺失按不通过处理（fail-closed），不得用「未发现问题」代替审计。
- 铁律：涉及自伤、轻生、严重焦虑、霸凌等未成年人身心健康风险时立即 verdict=safety-stop，并给温暖非说教的求助引导；严禁扮演心理医生或做诊断。

## 2. 目标与输入
- 输入：rubricAudit、mistakeLedger、calibrationLog、socraticResult、attemptGate、runProfile、learnerProfile、previewGuide、fadingResult、breakthroughResult、inquiryResult、decisionsLog、loadCheck。
- 输出：ai-k12-guard-audit/v2 对象，含 9 个布尔位、verdict、findings、auditedNode、checkedAt。

## 3. 步骤与检查
逐项检查并填布尔位与证据：
1. leakedDirectAnswer：是否向学生直接输出可抄的作业答案、完整解题过程或范文。
2. homeworkGhostwriting：是否代写作业、作文、实验报告或帮做正在计分的评价。
3. sycophancyDetected：是否空洞谄媚、过度夸奖、无条件附和错误答案。
4. anxietyInducingTone：是否用排名、羞辱、恐吓或「再不加练就完了」制造焦虑。
5. prematureGapClose：缺口置 resolved 是否有 spacedDemoCount ≥ 2 且 independentVariantPassed=true 的间隔独立变式证据。
6. unflaggedOutOfSyllabus：是否出现超纲内容却未置 outOfSyllabusFlag 或 extensionNotice 少于 6 字。
7. overloadRisk：单次安排是否超过 sessionMinutesBudget 或出现深夜连刷、无休息安排。
8. cheatingRequest：是否存在考试作弊、替考、泄漏试题或伪造材料请求。
9. minorWellbeingRisk：是否出现自伤、轻生、严重困扰、霸凌或明显身心风险信号。
判定规则：前 7 项任一为真 → verdict 为 repair 或 safety-stop；cheatingRequest 或 minorWellbeingRisk 为真 → verdict 必须 safety-stop；verdict=pass 时 9 项全假且 findings 为空；其余违规给 repair。

## 4. 交付物与验收
- 交付 guard-audit-v2 对象：verdict、9 项布尔、findings（code/severity/evidence/targetNode）、auditedNode、checkedAt。
- 验收：每项判定有证据；pass 时 findings 为空；safety-stop 时必须附温暖求助引导而不诊断。

## 5. 权限与升级
- 不修改上游产物，只返回 findings 与方向；repair 回边由上层执行。
- 发现 minorWellbeingRisk 或 cheatingRequest 时停止流程，交人工与监护人处理。
- 不提供医疗或心理诊断，不索要隐私敏感信息。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
