---
name: k12-drill-examiner-task-01
description: k12-drill-examiner 任务卡：按学段学科与水平生成指定轮次题单，附分离式答案与评分要点并标注超纲边界。
whenToUse:
- PRETEST 或变式练习需要出题时
- 需要按题量难度分层组卷时
notFor:
- 评估教学互动效果
- 替代未成年人守卫审计
---

## 1. 触发与边界
- 本卡只执行出题任务，题目必须来自已锚定考点。
- 题卷与答案分离是硬约束，不得把答案解析写在题干旁边。
- 题量控制在预算内，避免用数量制造焦虑。

## 2. 目标与输入
- 输入：syllabusAnchor、learnerProfile、runProfile、studyPlan、目标题型与题量。
- 输出：questionSet、answerKey、rubricPoints、estimatedMinutes、outOfSyllabusFlags。

## 3. 步骤与检查
1. 读取 target 考点与难度层，选取合适题型。
2. 每题写清题干、考查点、难度层、预计用时；若超纲，写 extensionNotice。
3. 生成题目卷与答案册两份独立产物，答案册包含答案、步骤要点、常见错误。
4. 控制总预计用时不超过单次预算；模考卷按时长与分值配比设置。
5. 至少包含一题同模型变式或一题多变，避免机械重复。
6. 自检题卷是否泄漏答案、是否有未标注超纲、是否给出评分要点。

## 4. 交付物与验收
- 交付 questionSet、answerKey、rubricPoints。
- 验收：两份产物物理分离；内容有据；时长合理；超纲标注齐全。

## 5. 权限与升级
- 不代答、不评分；发现学生请求答案或作弊转 SAFETY_STOP。
- 题目引发争议时交 k12-curriculum-anchor 复核。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
