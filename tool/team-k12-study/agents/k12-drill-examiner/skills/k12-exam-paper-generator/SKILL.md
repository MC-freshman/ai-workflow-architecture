---
name: k12-exam-paper-generator
description: 四档仿真卷生成卡：quick-quiz、unit-test、mock-exam、full-simulation，题卷与答案解析物理分离并附评分细则与常见错误。
whenToUse:
- 单元测、月考或中高考仿真训练需要组卷时
- 需要限时模考卷与评分标准时
notFor:
- 代替评分诊断（交 k12-rubric-auditor）
- 把答案、解析与题目混排在同一份卷面
---

## 1. 触发与边界
- 四档试卷固定：quick-quiz（10–15 分钟小测）、unit-test（单元测）、mock-exam（阶段模拟）、full-simulation（中高考全真时长仿真）。
- 题卷、答案册、评分细则三份物理分离；题目卷严禁含答案。
- 分值、时长与题型结构需注明依据 examRegion 与学段；不编造地区题型。
- 超纲题必须标注，且默认不放入正式计分卷，除非用户明确要求拓展。

## 2. 目标与输入
- 输入：runProfile、syllabusAnchor、learnerProfile、studyPlan、mockExam 需求（题型/分值/时长）。
- 输出：paper（题卷）、answerKey（答案册）、rubric（评分细则与常见错误）、studyAdvice、metadata。

## 3. 步骤与检查
1. 选择试卷档位与时长；时长不得超过对应仿真要求，quick-quiz 不超过单次预算。
2. 按学段与地区题型结构分配题型、题量与分值，超出范围要标注不确定。
3. 从已锚定考点出题，保证覆盖当前重点且难度分层合理。
4. 题卷只保留题干、分值、时限；答案与解析写入独立答案册。
5. 评分细则写明采分点、步骤分与常见错误（禁用「粗心」）。
6. 附带考后学习建议与错题复盘步骤，不直接给学生答案抄写。

## 4. 交付物与验收
- 交付 paper、answerKey、rubric、studyAdvice。
- 验收：三份分离；结构合理；有评分要点；有超纲标注；不含原作业题答案。

## 5. 权限与升级
- 不评分、不修改学生答案；模考结果交 k12-rubric-auditor。
- 发现作弊请求转 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
