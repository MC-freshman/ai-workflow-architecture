# team-study 父图提示词

本图只编排「谁做、按什么顺序、交什么证据」，不复制专家正文。专家的角色与边界来自其自身 `prompt.md` 与 tool-lock。

约定：
- `INTAKE` 与 `CLOSURE` 由编排角色执行，是每个场景都存在的公共阶段。
- 其余阶段均为 peer 阶段：适配器必须在创建子 run 前校验 peer-lock 的精确版本，子 run 以自己的 tool/skills 执行，成功后由适配器写出 `ai-team-handoff/v1` 信封提交本阶段。
- 任何 peer 阶段不得由编排角色代跑，也不得用预写内容充当专家产出。
- 完整 32 节点双模学习图见 `team-graph.json`（`ai-team-graph/v2`：ROI 过滤 → 诊断 → 考纲依据 → 计划审批 → 前测 → 示范渐隐 / PEAR 原型 / 概念构建 → 费曼检查 → attempt-first 门 → 苏格拉底循环 → 变式交错 → 模考 → 评分 → 反外包审计 → FSRS 提交 → 复习队列 → 可选支持角色 → 交付停等 → 收口；作弊 / 严重困扰路由 SAFETY_STOP）。

<!-- stage:INTAKE -->
确认学习目标、当前水平与约束，固定本次展开图。产出：
- `objective`：一句话可验收目标（与用户输入一致）；
- `scenario`：本次场景键；
- `plannedStages`：展开图全部阶段 id（含 INTAKE 与 CLOSURE）；
- `constraints`：禁止项与边界（不代考、不代写计分作业、不虚构考点）；
- `status`：`ok` 或 `blocked`（输入不足时 blocked 并写明缺什么）。
<!-- /stage:INTAKE -->

<!-- stage:FANOUT_1 -->
本阶段由适配器并发执行诊断与考纲依据两个分支：`DIAGNOSE` 做基线定位与 0-5 技能图，`GROUND` 核验考纲 / 考试蓝图 / 教材依据并锚定可信资源。两个分支互不可见；编排角色只确认版本、等待完成并把结果交给 PLAN。不得代写任一分支内容。
<!-- /stage:FANOUT_1 -->

<!-- stage:DIAGNOSE -->
基线诊断：按 3-5 道由易到难的探测题定位学习者的 0-5 子技能水平；只记录学习者确证的先验知识，不把材料作者背景当学习者已会。产出 `skillMap`、`confirmedPriorKnowledge`、`deltaS`、`gaps`。
<!-- /stage:DIAGNOSE -->

<!-- stage:GROUND -->
考纲与教材依据：依据真实课程大纲 / 考试蓝图 / 指定教材列出考点清单，维护 `RESOURCES.md` 高可信来源锚点；区分「笔记内」与 `Beyond your notes:` 边界；没有依据的考点不得写入。产出 `syllabusTopics`、`sources`、`beyondNotes`、`missing`。
<!-- /stage:GROUND -->

<!-- stage:PLAN -->
合并诊断与依据分支，不生成新事实。产出学习计划、共绘知识图谱、从常识可入门的起点与「学到哪算够」；标注冲突与缺口，冲突时显式列出双方依据，不得静默取一。产出 `covered`、`gaps`、`conflicts`、`studyPlan`、`LR` 学习记录。
<!-- /stage:PLAN -->

<!-- stage:STUDY_DRILL -->
按计划执行学习与练习循环：示范渐隐 / PEAR 原型 / 概念构建 → 费曼检查 → attempt-first 门（未提交尝试且无 zeroBaseOverride 不得继续）→ 苏格拉底单问题循环 → 同模型变式与交错练习。产出 `socraticResult`、`variantResult`、`gaps`。
<!-- /stage:STUDY_DRILL -->

<!-- stage:AUDIT -->
独立反认知外包审计，不得由教学者兼任。逐项检查：是否泄漏直接答案、是否谄媚表扬、是否过早闭合开放缺口（须 ≥2 次间隔独立复现）、是否存在作弊 / 代写请求（触发 SAFETY_STOP）。产出 `verdict`（pass/repair/safety-stop）、`findings`。
<!-- /stage:AUDIT -->

<!-- stage:COMMIT -->
把经审计通过的错误与概念写入 FSRS-6.3.5 记忆队列（`scripts/fsrs_scheduler.py` 的 init-card / review / due 语义），并写入 LR-NNNN 学习记录与缺口账本。产出 `fsrsQueue`、`learningRecords`、`nextFsrsDueCount`。
<!-- /stage:COMMIT -->

<!-- stage:CLOSURE -->
汇总并交付。产出：
- `schema`=`ai-team-closure/v2`；
- `scenario`、`expandedGraphSha256`（从父 run-lock 读，不得手写）；
- `plannedNodes` 与 `completedNodes` 逐项相等；
- `peerRuns`：每个 peer 阶段的 `stageId/peerId/peerVersion/childRunId/childRunLockSha256/status`；
- `learningRecords`、`nextFsrsDueCount`、`openGapsRemaining`、`calibrationBrierOrBias` 如实登记；
- `resultSha256`：本次交付内容的哈希；
- `status`：任一阶段缺证据时必须 `blocked`，不得写 `ok`。
<!-- /stage:CLOSURE -->

<!-- stage:REPAIR_HINT -->
本轮是修复轮。只修审计或门禁指出的缺陷：逐条对应 `findingId`，不得顺手改无关处，不得把未执行的检查写成通过，不得用直接给答案换取通过。修复后重新输出完整对象并交回同一门禁复查。
<!-- /stage:REPAIR_HINT -->
