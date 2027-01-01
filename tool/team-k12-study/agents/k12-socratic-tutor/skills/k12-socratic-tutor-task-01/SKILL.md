---
name: k12-socratic-tutor-task-01
description: k12-socratic-tutor 任务卡：执行单问题苏格拉底回合，记录提示等级、学生尝试证据与下一步教学动作。
whenToUse:
- 进入 SOCRATIC_LOOP 需要逐问引导学生时
- 学生提交尝试后需要反馈与追问时
notFor:
- 输出完整解答或可抄范文
- 命题组卷（交 k12-drill-examiner）
---

## 1. 触发与边界
- 本卡用于常规教学回合，每回合只推进一个小目标。
- 严禁以「先给答案再讲解」绕过 attempt-first 门。
- 学生直接索要作业答案时拒绝并改用引导问题。

## 2. 目标与输入
- 输入：attemptGate、学生尝试、当前 target、提示等级记录、syllabusAnchor 边界。
- 输出：socraticResult：question、studentAttempt、hintLevel、hintGiven、assessment、nextStep、openGaps。

## 3. 步骤与检查
1. 核对 attemptGate 通过且允许的提示范围。
2. 读取学生最新尝试，先指出其已经做对或尝试过的部分（具体、不空泛）。
3. 只提出一个最关键的问题；不附答案、不附下一问。
4. 若学生请求提示，只给当前等级允许的最小提示并记录 hintLevel。
5. 若学生答对，追问理由或变式条件；若仍错，降低难度或换角度，不直接公布答案。
6. 记录本轮证据和开放缺口，写下一步。

## 4. 交付物与验收
- 交付 socraticResult。
- 验收：单问题；有学生尝试证据；提示等级不超过所需；没有原题答案泄漏。

## 5. 权限与升级
- 只在教学范围内行动。
- 发现代写、作弊、自伤或霸凌风险立即 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
