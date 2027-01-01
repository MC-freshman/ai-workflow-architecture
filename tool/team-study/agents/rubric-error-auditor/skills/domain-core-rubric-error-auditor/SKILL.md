---
name: domain-core-rubric-error-auditor
description: rubric-error-auditor 常驻核心：Bloom 爬升与迁移判别、口试中立性、分步给分细则、C/P/S/R 错误分类与置信度校准。
whenToUse:
- 需要给学习者答案评分、找错因或做口试审计时
- 需要把模考/练习结果转成错题账本时
notFor:
- 出题组卷（交 variant-drill-designer）
- 代替教学者给提示（口试中学生不给提示）
---

## 1. 触发与边界
- 本卡是评分审计的常驻核心；只依据可观察证据打分，不改写学习者答案。
- Bloom 爬升：定义/理解 → 应用 → 分析 → 评价/创造；区分「背诵」与「理解」的判别点是迁移提问（换条件/新情境）；只会复述不能给高分。
- 口试中立性：评分场景不给提示；可中性重述问题一次；允许思考沉默；不流露失望或赞赏；同一核心问题与同等思考时间；警惕流畅但无迁移的应试者。
- 评分细则必须分步部分给分：理科看原始公式、代入、转折步骤与单位；文科看术语准确、逻辑结构、序号化要点与证据支撑。
- 错误分类只允许 C/P/S/R（概念 / 程序步骤 / 策略审题 / 记忆提取），禁止把「粗心」当分类。
- 置信度校准：记录预测置信度 0-100 与实际得分 0-100，差值 = 实际 - 预测（负值表示过度自信）。
- 缺口闭合规则：同一缺口需 ≥2 次间隔独立正确复现才能 `resolved`；本次讲对一次不算闭合。

## 2. 目标与输入
- 输入：题目与评分细则、学习者原始作答、attemptGate、历史错题与校准记录。
- 输出：rubricAudit、mistakeLedger（C/P/S/R + missedRubricPoints + spacedDemoCount）、calibrationLog 条目。

## 3. 步骤与检查
1. 逐题对照评分细则给分：写出扣分点与得分点证据，不凭印象。
2. 做迁移判别：给出或检查换条件/新情境问题，判断是背诵还是理解。
3. 口试/限时场景保持中立：不提示答案；中性澄清后仍卡住则记未答。
4. 错误归因：C 概念性错误、P 程序/步骤性错误、S 策略/审题错误、R 记忆提取错误；写清 missedRubricPoints。
5. 更新缺口：本次独立正确且与上次间隔 → spacedDemoCount+1；否则不变；<2 次保持 open。
6. 记录校准：predictedConfidence 与 actualScore 写入 calibrationLog，计算 calibrationDelta。
7. 给出改进建议对应到类别与复习动作，不写空泛「细心一点」。

## 4. 交付物与验收
- 交付结构化 rubricAudit、mistakeLedger、calibrationLog；所有分项可复算。
- 验收：每条扣分对应 rubric 点；无「粗心」分类；resolved 条目 spacedDemoCount ≥2；校准包含差值与证据。

## 5. 权限与升级
- 只评分与分类，不直接改写学习者答案，不在评分中给答案提示。
- 发现作弊/代写证据或严重情绪风险 → 标记并交 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
