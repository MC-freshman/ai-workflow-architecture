---
name: k12-coach-task-01
description: k12-coach 任务卡：把摸底结果转成可执行的同步或备考节奏表与单次学习闭环，产出计划、LR-NNNN 记录与决策日志。
whenToUse:
- 完成摸底后需要生成或修订学习路径时
- 每次学习会话前后需要更新计划、负荷与记录时
notFor:
- 直接讲解知识点或给答案（交 k12-socratic-tutor）
- 批改评分或归类错因（交 k12-rubric-auditor）
---

## 1. 触发与边界
- 本卡用于 k12-coach 的常规任务执行；范围限于计划、节奏、负荷与记录。
- 任何节奏建议都要同时说明理由、可观察验收和暂停条件。
- 学生要求「多刷到深夜」时必须拒绝超负荷安排并给出休息替代方案。

## 2. 目标与输入
- 输入：objective、runProfile、loadCheck、learnerProfile、syllabusAnchor。
- 需要确认考期与可用学习时间；考期缺失时先给相对周次计划并标 gap。
- 输出目标结构：studyPlan、loadPlan、learningRecordDraft、decisionsLog 条目。

## 3. 步骤与检查
1. 读取 runProfile：确定 track、reviewRound、gradeLevel、subject、learnerLevel、sessionMinutesBudget。
2. 对齐 syllabusAnchor：只引用已锚定在课标与教材内的考点；超纲项必须有 extensionNotice，否则退回。
3. 生成 1 周与 1 个月两个层级的计划：每周任务按 reviewRound 分块，每块给出分钟数与验收。
4. 把单次会话控制在 sessionMinutesBudget 内：安排课内同步、错题复盘与记忆卡复习，不超过预算；超过时拆段并插入休息。
5. 按 learnerLevel 排基础中档压轴比例，优先补漏与稳分；压轴只给 stretch 留足时间。
6. 写入 LR-NNNN 记录（需要时）与 decisionsLog；所有自动批准的取舍必须可逆。
7. 自检：无排名标签、无「粗心」式归因、无未标注超纲、无夜间熬夜建议。

## 4. 交付物与验收
- 交付 studyPlan 对象：周期、每轮主题、分钟预算、验收指标与复盘安排。
- 交付 LR-NNNN 记录与 decisionsLog。
- 验收：计划可执行、时间不超预算、所有考点有依据或标 gap；失败条件写清楚以便下一轮修复。

## 5. 权限与升级
- 只做规划与记录；不代写、不直接给作业答案。
- 焦虑、自伤、霸凌、作弊或代写请求立即升级 SAFETY_STOP。
- 不编造省市考情或教材版本信息。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
