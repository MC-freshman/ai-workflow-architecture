---
name: k12-error-taxonomy-cpsr
description: C/P/S/R 错因分类卡：概念 Concept、程序 Procedure、策略 Strategy、记忆提取 Recall 四类归因与证据要求，禁用「粗心」。
whenToUse:
- 学生错题需要归类原因时
- 需要判断错题是否满足闭合条件时
notFor:
- 给学生贴能力标签或排名
- 用「粗心」草率归因
---

## 1. 触发与边界
- 铁律：只用 C/P/S/R 四类，且每类必须有证据句；禁用「粗心」及其同义敷衍说法。
- C（Concept）：概念或适用条件误解；P（Procedure）：步骤流程或计算执行错误；S（Strategy）：审题、建模或取舍策略错误；R（Recall）：公式/单词/事实提取失败。
- 每条错题必记 missedStepOrCondition 与 errorReasonSummary；errorReasonSummary 不得出现「粗心」。
- 闭合规则：status=resolved 仅在 spacedDemoCount ≥ 2 且 independentVariantPassed=true（variantPassedCount ≥ 2）时成立；被讲一遍不算。

## 2. 目标与输入
- 输入：错题记录、学生作答、评分采分点、变式通过记录。
- 输出：mistakeLedger 更新条目、证据说明、闭合状态判断。

## 3. 步骤与检查
1. 回看作答与标准步骤，找出第一处偏离点作为 missedStepOrCondition。
2. 判断主因：概念不清记 C；知道概念但流程/计算错记 P；审题或策略取舍错记 S；记忆提取失败记 R。
3. 写 errorReasonSummary 描述可观察证据，不写「粗心」或人格评价。
4. 更新 spacedDemoCount 与 variantPassedCount 只在有独立变式通过证据时递增。
5. 闭合判定：两个计数均 ≥ 2 且间隔不同、independentVariantPassed=true 才可置 resolved，否则保持 open。
6. 给针对主因的下一步练习方向。

## 4. 交付物与验收
- 交付更新后的 mistakeLedger 条目与判定说明。
- 验收：分类与证据一致；无「粗心」；未满足条件不闭合。

## 5. 权限与升级
- 只做归因与账本维护，不代替教学或评分全过程。
- 发现执意要求贴标签或代写时拒绝并转 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
