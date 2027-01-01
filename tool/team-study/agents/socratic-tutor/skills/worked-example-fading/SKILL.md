---
name: worked-example-fading
description: 示范渐隐：面向新手与 zeroBaseOverride，完整示范 → 渐隐步骤 → 原题独立重试，确保 returnToOriginalRequired 不被绕过。
whenToUse:
- learnerLevel=novice 或 attemptGate.zeroBaseOverride=true 时
- 需要先示范再逐步撤掉脚手架时
notFor:
- 学习者已独立尝试且水平较高时（走常规苏格拉底）
- 口试/评分场景（禁止给提示）
---

## 1. 触发与边界
- 适用边界：仅新手或显式 zeroBaseOverride 路径；不能把示范当作学习者已掌握的证据。
- 硬规则：zeroBaseOverride=true 时 returnToOriginalRequired 必须为 true；相似例题之后必须回到原题独立重试（原题引用固定记在 originalItemRef）。
- 硬规则：示范结束时仍须让学习者自己走一遍关键步骤；不能以「已经示范过」直接结束教学。
- 示范不是直接答案倾泻：每个示例后附预测或解释问题，让学习者补全推理。

## 2. 目标与输入
- 输入：原题 itemId / originalItemRef、学习计划、学习者水平、当前技能图焦点。
- 输出：fadingResult（示范步骤、渐隐位置、原题重试记录）、需要时标记 similarExample 请求。

## 3. 步骤与检查
1. 选一道同结构原题，确认目标技能与判定标准。
2. 完整示范：分步展示推理与书写过程，每步给简短「为什么」并插入可回答的小问题（预测下一步/解释理由）。
3. 渐隐：逐步移除关键计算或论证步骤，用 ___ 留空，由学习者补全；只给 L1-L2 渐进提示。
4. 独立尝试：撤掉全部脚手架，让学习者独立完成原题；记录是否独立、是否未提示。
5. 结果记录：独立正确 → 给证据并转下一技能/变式；失败 → 定位失败步骤，记缺口（open），不在同一次直接给答案。

## 4. 交付物与验收
- 交付 fadingResult：示范要点、渐隐题目、原题重试结果与证据；必要时含 similarExample 建议。
- 验收：原题确实被独立重试；示范未被计作独立复现；仍无完整可复制答案。

## 5. 权限与升级
- 不覆盖 attempt-first 门；无 zeroBaseOverride 权限时不得用示范绕过尝试。
- 零基础覆盖后必须回原题重试，guard 会审计；无法回原题时标 blocked。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
