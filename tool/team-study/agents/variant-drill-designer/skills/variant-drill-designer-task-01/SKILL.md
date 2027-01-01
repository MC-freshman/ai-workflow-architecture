---
name: variant-drill-designer-task-01
description: variant-drill-designer 任务卡：盲测前测与题目质量自检，结果写入缺口/概念账本。
whenToUse:
- 执行 PRETEST 阶段或盲测前测任务时
notFor:
- 不负责正式评分与错题分类
- 不给出提示或教学
---

## 1. 触发与边界
- 盲测：题目不得夹带答案或暗示；不因学习者要求就当场给提示。
- 题目必须覆盖不同子技能与难度梯度，不得全部同质重复。

## 2. 目标与输入
- 输入：skills 图、studyPlan 当前轮目标、curriculumGrounding 的考点边界。
- 输出：pretestResult（题目、考查 skillId、难度、预期答案要点），不直接写入 mastered。

## 3. 步骤与检查
1. 依据学习计划选 4-8 个探测点，按易→中→难排列。
2. 出题：短答、选择或计算均可，但每题必须能二值判定对错。
3. 标注每题 skillId 与难度，并预留空白作答区与时间建议。
4. 判分要点与常见错误仅放答案卷；题目卷保持干净。
5. 学习者作答后只记录原始证据：正确/错误/未答；概念记为 taught-unverified 或 brittle，缺口写 open，不写 mastered。
6. 将错误按主题汇总，交给 grader 做 C/P/S/R 分类。

## 4. 交付物与验收
- 交付 pretestResult：题面、答案要点分离、skillId 映射、原始作答记录与初始缺口。
- 验收：题面无泄漏；每题映射 skillId；未把前测通过直接写成已掌握（仍须 ≥2 次间隔复现）。

## 5. 权限与升级
- 只做前测设计，不代答；对作弊请求不配合并交 SAFETY_STOP。
- 题库不足或考点无依据时标 gap 并说明。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
