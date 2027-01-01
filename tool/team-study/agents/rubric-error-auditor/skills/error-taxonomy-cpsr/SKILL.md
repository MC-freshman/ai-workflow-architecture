---
name: error-taxonomy-cpsr
description: C/P/S/R 四类错因分类与缺口闭合规则：概念、程序/步骤、策略/审题、记忆提取，禁用「粗心」，按间隔复现计数。
whenToUse:
- 需要给错题归因、写错题账本或诊断重复错误时
notFor:
- 需要给出学科讲解时（交 socratic-tutor）
- 只做答案对错判定不归因时
---

## 1. 触发与边界
- 四类定义：C=概念性错误（定义、适用条件或原理理解错）；P=程序/步骤性错误（方法会但步骤、运算、书写或操作顺序错）；S=策略/审题错误（读题、选择方法、时间分配或迁移策略错）；R=记忆提取错误（理解但关键公式/术语/结论回忆不出）。
- 禁止把错误写成「粗心」「马虎」「不认真」；必须落到可复查的具体缺失点与 missedRubricPoints。
- 归因证据不足时标 `suspected` 并写待验证问题，不硬贴标签。

## 2. 目标与输入
- 输入：原始作答、评分细则得分点、历史错题与已有缺口。
- 输出：mistakeLedger 条目（id、topic、errorClass、missedRubricPoints、status、spacedDemoCount、detectedAt、note）。

## 3. 步骤与检查
1. 复核原始作答，对照 missedRubricPoints 列出具体损失点。
2. 分类：先判别是没懂概念（C）、懂但步骤错（P）、策略/读题错（S）还是提取不出（R）；必要时写一句诊断依据。
3. 若同一错题同时含多类，只取主因作 errorClass，其余写入 missedRubricPoints 说明。
4. 更新 spacedDemoCount：仅当学习者在新的、间隔开的独立尝试中正确复现该点才 +1；被提示或当场重做不加。
5. 状态流转：spacedDemoCount <2 保持 open；达到 ≥2 次间隔独立复现才可 resolved（schema 强制）。
6. 生成错因反馈：指出类别、缺失点与下一步练习类型，不写空泛劝告。

## 4. 交付物与验收
- 交付 mistakeLedger 与逐条反馈；每条含可复查证据引用。
- 验收：无「粗心」类别；resolved 条目 spacedDemoCount ≥2 且有日期证据；missedRubricPoints 非空。

## 5. 权限与升级
- 只做错因归档，不直接替学习者改答案。
- 多次同类失败或情绪困扰 → 交编排触发 SAFETY_STOP / 人工复核。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
