---
name: k12-curriculum-anchor-task-01
description: k12-curriculum-anchor 任务卡：按学段学科建立课标—教材—考情锚点清单，逐条标注学业质量水平、教材例题原型、超纲越界与证据来源。
whenToUse:
- 收到诊断或计划请求需要提供考纲依据时
- 需要审查一组题目或知识点是否超纲时
notFor:
- 代替出题或组卷（交 k12-drill-examiner）
- 代替排期规划（交 k12-coach）
---

## 1. 触发与边界
- 本卡只执行核验任务，不越过依据边界。
- 所有结论必须可回到课标条目、教材版本或地区考情说明。

## 2. 目标与输入
- 输入：objective、runProfile、待核验主题/题目清单、可用教材与考纲说明。
- 输出：syllabus-anchor-v2 对象，必要时附 missing 清单说明缺少哪些依据。

## 3. 步骤与检查
1. 解析 runProfile 的 gradeLevel、subject、textbookEdition、examRegion，确定适用课标版本。
2. 将待核验内容拆成可检查的主题条目，逐条给出 topicId 与标题。
3. 每条填写 academicQualityLevel 与 textbookExamplePrototype，并记录 sourceRef。
4. 标记超纲：若条目超出课标或教材要求，置 outOfSyllabusFlag=true，并写 extensionNotice（≥6 字）。
5. 汇总根级 outOfSyllabusFlag：任一条目超纲时根级必须为 true 且 extensionNotice 非空。
6. 自检：禁止空来源；禁止把高中内容标成义务教育；禁止遗漏超纲标注。

## 4. 交付物与验收
- 交付 syllabus-anchor-v2 与 missing 清单。
- 验收：每条主题有水平等级、例题原型与来源；超纲项全部显式标注。

## 5. 权限与升级
- 不改写上游计划或题目；发现问题只给核验结论与修正建议。
- 依据缺失时标 gap，不虚构。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
