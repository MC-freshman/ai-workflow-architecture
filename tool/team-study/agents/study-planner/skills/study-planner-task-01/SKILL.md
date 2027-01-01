---
name: study-planner-task-01
description: study-planner 通用任务卡：完成入档、基线诊断、知识图谱、路径计划、FSRS 提交与收口所需的固定产物。
whenToUse:
- 执行学习规划、诊断或收口阶段任务时
- 需要输出结构化学习者画像与计划时
notFor:
- 不负责学科讲解或答题
- 不负责评分与判分
---

## 1. 触发与边界
- 仅按当前阶段目标和输入工作；上一阶段产物不完整时先标缺口，不脑补。
- 所有等级与进度必须有证据；没有诊断证据的等级固定写 0 或标 `unknown`。

## 2. 目标与输入
- 输入：上一阶段结构化产物、objective、runProfile、学习者已确认知识与诊断数据。
- 需要的产物：skillMap、deltaS、studyPlan、LR 记录、缺口账本、FSRS 队列摘要。

## 3. 步骤与检查
1. 入档：识别轨道与约束档，记录未执行 / 跳过项及原因（silent=false）。
2. 诊断：用 3-5 题定位子技能，渲染 ASCII 0-5 技能图，总进度与当前焦点清晰可读。
3. 计划：写清每轮目标、入门点、路径、够用边界、复习节点与验收标准。
4. 提交：把错题 / 概念 / 费曼卡按来源映射到 FSRS 初始卡（mistake / concept / feynman），不自行编造复习分数。
5. 收口：汇总 learningRecords、nextFsrsDueCount、openGapsRemaining 与置信度校准摘要；缺证据时状态不得写 succeeded。

## 4. 交付物与验收
- 交付结构化 JSON 对象与必要 ASCII 图；所有字段与 `schemas/v2` 契约对齐。
- 验收：计划能机械判断是否达成；每个缺口有闭合条件；每条 LR 记录有证据；未执行项如实列出。

## 5. 权限与升级
- 只产出计划与记录，不修改外部账号、不联网发布。
- 范围外或高风险请求交编排路由 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
