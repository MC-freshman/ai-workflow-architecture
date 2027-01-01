---
name: k12-worked-example-fading
description: 示范渐隐卡：完整示范、逐步留空到独立尝试原题的渐隐脚手架，每一步保留检查点与预测问题。
whenToUse:
- foundation 水平或零基础学生需要示范时
- 学生需要从模仿逐步走向独立完成时
notFor:
- 把示范当作答案倾泻直接给原题解答
- 代替 attempt-first 门禁或跳过原题重试
---

## 1. 触发与边界
- 铁律：示范必须使用同模型异题，不得直接示范学生正在问的原题。
- 铁律：渐隐分三步：完整示范、部分留空（学生补关键步）、独立完成原题；任何一步都不跳。
- 每步附一个检查点与预测问题，确保学生主动思考而不是照抄。
- 不直接给出可抄的最终答案；学生自己写出关键步骤。

## 2. 目标与输入
- 输入：learnerProfile、studyPlan、previewGuide、pretestResult、runProfile、syllabusAnchor。
- 输出：fadingResult：demoProblemRef（同模型异题）、steps、checkpoints、studentFilledSteps、originalRetryStatus。

## 3. 步骤与检查
1. 选择与目标同结构但情境/数据不同的示范题，确保不泄漏原题。
2. 完整示范阶段：展示思路与关键步骤，每步停顿给出检查点问题。
3. 渐隐阶段：逐步遮去关键步骤，让学生补写或口述，教师只确认或给一级提示。
4. 独立尝试阶段：回到原题让学生独立完成；未完成则记开放缺口，不得给完整答案。
5. 若为 zeroBaseOverride 路径，记录 similarModelUsed=true 且必须回到原题重试。
6. 标注超纲内容；不超 sessionMinutesBudget。

## 4. 交付物与验收
- 交付 fadingResult。
- 验收：示范与目标同模型异题；渐隐步骤逐步减少；学生有独立尝试证据；无原题答案泄漏。

## 5. 权限与升级
- 不代写原题；只给渐隐脚手架。
- 过度疲劳或作弊请求转 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
