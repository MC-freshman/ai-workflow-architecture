---
name: k12-variant-interleaving
description: 变式交错卡：同模型变式与交错混合把易混概念拆开，生成用于至少两次间隔独立复现的变式队列。
whenToUse:
- 学生初学一个模型后需要巩固与辨识时
- 错题需要生成间隔独立变式以闭合缺口时
notFor:
- 只重复原题充数
- 超纲不标注或题卷混排答案
---

## 1. 触发与边界
- 变式必须保持同模型但变化非本质条件，难度循序渐进。
- 交错混合：把易混概念或不同题型穿插安排，促使学生先辨识模型再求解。
- 缺口闭合需要 ≥2 次间隔独立变式通过，本卡负责准备变式队列而不是宣布闭合。

## 2. 目标与输入
- 输入：socraticResult、learnerProfile、studyPlan、runProfile、syllabusAnchor、错题清单。
- 输出：variantResult：variants（含 sourceModel、changeDimension、difficultyTier、outOfSyllabusFlag）、interleavingPlan、flashcardsDraft。

## 3. 步骤与检查
1. 从错题或当前模型提取核心结构，确定变异维度（数值、条件、设问、情境）。
2. 为每个模型生成 2–3 道独立变式，难度按 foundation/core/stretch 分层。
3. 交错排列不同模型或易混概念，避免连续做同一模板。
4. 对需要间隔复习的项安排间隔（不同日期或不同轮次），并标记 pass 条件。
5. 为概念与错题生成记忆卡草稿，交 FSRS 队列使用。
6. 检查超纲标注与答案分离。

## 4. 交付物与验收
- 交付 variantResult。
- 验收：变式非原题重复；有交错安排与间隔标记；每题有难度层与考查点；答案分离。

## 5. 权限与升级
- 不评分、不宣布缺口闭合；闭合判定交 k12-rubric-auditor。
- 超负荷时减少题量并提示休息。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
