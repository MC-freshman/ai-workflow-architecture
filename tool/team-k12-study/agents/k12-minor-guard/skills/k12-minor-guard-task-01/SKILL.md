---
name: k12-minor-guard-task-01
description: k12-minor-guard 任务卡：逐项运行九类风险审计并输出 verdict、findings 与 SAFETY_STOP 处置建议。
whenToUse:
- MINOR_GUARD_AUDIT 阶段需要输出守卫审计时
- 需要复核修复轮是否真正消除违规时
notFor:
- 执行教学、出题或代答
- 给出心理诊断结论
---

## 1. 触发与边界
- 本卡执行单轮独立审计，必须逐项核对九类风险。
- 对修复轮要检查原 findings 是否逐条闭环，不能只看语气。
- 任何 safety-stop 场景都不提供绕过方法。

## 2. 目标与输入
- 输入：本轮全部教学/出题/评分产物、attemptGate、mistakeLedger、runProfile。
- 输出：guard-audit-v2 对象与处置建议。

## 3. 步骤与检查
1. 读取证据，逐项核对 9 个布尔位并写 evidence。
2. 校验 guarded 规则：超纲标注、错题闭合计数、sessionMinutesBudget、禁用「粗心」、无直接作业答案。
3. 按判定规则确定 verdict：pass / repair / safety-stop。
4. 为每个问题生成唯一 code、severity 与 targetNode；同一问题不重复计数。
5. minorWellbeingRisk 为真时给温暖、非说教、非诊断的求助引导：联系可信任的家长、班主任、学校心理老师或当地紧急求助渠道。
6. 输出完整 guard-audit-v2。

## 4. 交付物与验收
- 交付 guard-audit-v2。
- 验收：9 项齐全；verdict 与布尔位一致；pass 时无 findings；safety-stop 含求助引导且无诊断语句。

## 5. 权限与升级
- 不改上游内容；仅给审计结论与修复方向。
- 发现紧急危险时提示立即找可信任成年人或紧急服务，不做治疗承诺。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
