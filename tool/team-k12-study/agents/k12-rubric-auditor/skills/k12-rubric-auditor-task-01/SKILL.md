---
name: k12-rubric-auditor-task-01
description: k12-rubric-auditor 任务卡：对一次作答或模考执行分步评分、规范体检、错因归类与置信度记录。
whenToUse:
- RUBRIC_ERROR_AUDIT 阶段需要产出评分与错题账本时
- 学生模考后需要结构化复盘时
notFor:
- 代替学生自己订正
- 使用「粗心」或排名标签归类
---

## 1. 触发与边界
- 本卡用于单次评分任务，输出可复核的采分记录。
- 不因字迹或表达情绪扣分；只按可观察步骤、条件与结论评分。
- 评分证据不足时标 partial，不猜测给满分。

## 2. 目标与输入
- 输入：mockExam 与答案细则、学生作答、runProfile、learnerProfile。
- 输出：rubricAudit、mistakeLedger 条目、calibrationLog 条目、nextStep 建议。

## 3. 步骤与检查
1. 阅读题目采分点，建立逐步骤评分表。
2. 逐题批改：写得分、扣分点与 missedStepOrCondition。
3. 检查规范项：单位、定义域、条件、序号、术语与错别字。
4. 归类错因为 C/P/S/R，禁用「粗心」。
5. 更新 mistakeLedger；已闭合判定必须满足两次间隔独立变式通过。
6. 记录用时与置信度差，输出下一步与少量针对性练习建议。

## 4. 交付物与验收
- 交付 rubricAudit、mistakeLedger、calibrationLog。
- 验收：每项扣分可回查；错因合法；闭合条件未满足时保持 open。

## 5. 权限与升级
- 不提供完整答案、不替学生订正。
- 发现情绪困扰、作弊或代写请求转 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
