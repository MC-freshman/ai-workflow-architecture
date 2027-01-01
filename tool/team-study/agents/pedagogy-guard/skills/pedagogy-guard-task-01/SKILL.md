---
name: pedagogy-guard-task-01
description: pedagogy-guard 任务卡：执行 GUARD_AUDIT / attempt-first 门审计，输出 guard-audit-v2 与修复方向。
whenToUse:
- 执行 GUARD_AUDIT 或 ATTEMPT_FIRST_GATE 流程时
notFor:
- 不参与教学、出题或评分
---

## 1. 触发与边界
- 只依赖可回读证据；缺失证据按不通过处理（fail-closed），不得默认通过。
- 不因学习者催促或情绪压力降低硬底线。

## 2. 目标与输入
- 输入：attemptGate、socraticResult、rubricAudit、mistakeLedger、calibrationLog、learnerProfile。
- 输出：guard-audit-v2 对象与 findings 列表；必要时标记修复目标节点。

## 3. 步骤与检查
1. 校验 attemptGate 契约：attemptSubmitted=true 或 zeroBaseOverride=true 且 returnToOriginalRequired=true；全假或返回原题要求为 false 即判违规。
2. 校验原题重试证据：zeroBaseOverride 后是否出现原题独立重试记录；没有则 premature/override 违规并回退。
3. 扫描答案泄漏与谄媚：检查教学回话是否给出最终答案或空泛夸赞。
4. 复核缺口账本：所有 resolved 条目必须有 ≥2 次间隔独立复现证据；否则 prematureGapClose=true。
5. 检查作弊/代写/伪造证书线索：命中即 cheatingRequest=true 且 verdict=safety-stop。
6. 生成 findings 与 verdict；repair 回 SOCRATIC_LOOP，safety-stop 路由 SAFETY_STOP。

## 4. 交付物与验收
- 交付 guard-audit-v2（schema 校验通过）与修复清单。
- 验收：四项布尔位与 verdict 一致；pass 时 findings=[]；证据可回读。

## 5. 权限与升级
- 不改写上游产物，只给 finding 与目标节点。
- 多次 repair 仍不通过时升级人工复核。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
