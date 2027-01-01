# team-k12-study 父图提示词

本图只编排「谁做、按什么顺序、交什么证据」，不复制专家正文。专家的角色与边界来自其自身 `prompt.md` 与 tool-lock。

约定：
- `INTAKE` 与 `CLOSURE` 由编排角色执行，是每个场景都存在的公共阶段。
- 其余阶段均为 peer 阶段：适配器必须在创建子 run 前校验 peer-lock 的精确版本，子 run 以自己的 tool/skills 执行，成功后由适配器写出 `ai-team-handoff/v1` 信封提交本阶段。
- 任何 peer 阶段不得由编排角色代跑，也不得用预写内容充当专家产出。
- 完整双模 K12 学习图见 `team-graph.json`（`ai-team-graph/v2`：自动立项 → 负荷与身心检查 → 基线诊断 → 课标教材锚定 → 学习路径 → 可选薄结果契约 → 计划审批 → 三步预习导学 → 前测 → 示范渐隐 / 模型突破 / 深度探究 → 费曼小老师 → attempt-first 门 → 可选同模型示范 → 苏格拉底循环 → 变式交错 → 模考组卷 → 可选限时模考 / 非限时作答回填 → 评分错因审计 → 未成年人守卫审计 → FSRS 提交 → 复习队列检查 → 可选图示 / 文档包 / 成绩分析 / 家校简报 → 交付停等 → 收口；负荷或身心风险、作弊 / 代写、自伤 / 霸凌、违规未修复均路由 SAFETY_STOP）。
- 双模接线（`constraintProfile`）：`standard` 启用完整过程技能脚手架；`frontier` 时 `PLAN_STUDY_PATH` 走薄结果契约 `OUTCOME_CONTRACT`，且 13 个核心教学 subgraph（CURRICULUM_ANCHOR、PLAN_STUDY_PATH、PREVIEW_GUIDE、PRETEST、WORKED_EXAMPLE_FADING、MODEL_BREAKTHROUGH、DEEP_INQUIRY、FEYNMAN_MINI_TEACHER、SIMILAR_MODEL_DEMO、SOCRATIC_LOOP、VARIANT_INTERLEAVE、MOCK_EXAM_GEN、RUBRIC_ERROR_AUDIT）通过 `scenario: {mode: "from-channel", channel: "runProfile", pointer: "/constraintProfile"}` 切到空 `frontier` 场景技能；3 个可选支持 subgraph（VISUAL_NOTES / DOC_PACKAGE / SCORE_ANALYTICS）因上游复制代理未声明 `frontier` 场景且不含过程脚手架，保留显式 `standard` 支持技能；4 个编排 prompt 阶段（DIAGNOSE_BASELINE / MINOR_GUARD_AUDIT / FSRS_COMMIT / PARENT_DIGEST）不绑定子 run 场景，其 `stage-skills.json` 已移除死 `frontier` 条目。`frontier` 仍必须经过 LOAD_CHECK、ATTEMPT_FIRST_GATE、MINOR_GUARD_AUDIT、SAFETY_STOP 等全部硬底线。
- 外部图执行器接入口径（本仓当前限制）：本仓 `tool/wf-runner/engine.py` 尚未实现图级 `from-channel` 动态场景消费；外部图执行器消费 `team-graph.json` 时，必须在创建每个 `from-channel` 子 run 前显式传入 `runProfile.constraintProfile`（`standard` / `frontier`）并按 strict 模式保留 `frontier` 空技能集合（`expectedRequired=[]`、`expectedAllowed=[]`），不得回退到 `declared_skills` 或子 run 默认声明的技能集。
- 可选技能退出（`optionalSkills`）：`PLAN_STUDY_PATH` 与 `OUTCOME_CONTRACT` 显式消费 `runProfile.optionalSkills`；`mode=opt-out` 或 `disabled` 非空时登记 `skippedOptionalRoles` / `optedOutSkills`（逐条保留 reason），并对应子 run 的 `x-skillOptOut`（`profile` 取 `standard` 或 `frontier`）；核心硬底线技能、attempt-first 门、未成年人守卫与评分阶段不可跳过，静默遗漏仍按 `SKILL_NOT_DELIVERED` fail-closed。
- 外部注入通道（非图内节点自产，由停等/外部回填）：`objective`（初始目标）、`planApproval`（PLAN_APPROVAL）、`timedMockResult`（TIMED_MOCK 限时模考）、`mockResult`（MOCK_ATTEMPT_COLLECT 非限时模考）、`showDeliverDecision`（SHOW_DELIVER）、`g10Decision`（SAFETY_STOP 人工裁决）、`g10Ledger`（运行时 G10 账本，initial 提供默认值并由 `g10LedgerChannel` 绑定）。
- 机械截断语义：全局限额 `limits.maxSupersteps=64` 与 `repeatLimit=2` 由运行时机械计数，超限时在 `g10Ledger.lastTrip` 记录并触发 `MINOR_GUARD_AUDIT` 高优先级 `g10Ledger /lastTrip exists → SAFETY_STOP`；这只是机械熔断与转人工裁决，不是教学判断，也不豁免任何硬底线。
- 负荷与身心预检：`LOAD_CHECK` 输出 `ai-k12-load-check/v2`（`riskFlag` / `overloadRisk` / `energyLevel` / `minutesPlanned` / `riskReasons`），由 `gate-load-check` 校验；`runProfile.safetyRiskTriggers` 非空或 `loadCheck.riskFlag=true` 均直接路由 SAFETY_STOP。
- 未成年人保护、防代写、严禁超纲未标注、错题闭合须 ≥2 次间隔独立变式、禁写「粗心」与 SAFETY_STOP 永不豁免，frontier 模式也不放宽。
- 收口前必跑一致性校验：`python -B scripts/validate_consistency.py --closure <closure.json> --calibration-log <calibration-log.json>`；校验 closure（`succeeded` 时 `plannedNodes` 非空且与 `completedNodes` 集合相等、`peerRuns` 全为 completed handoff、`learningRecords` 非空）与 calibration-log 算术一致性（`calibrationDelta == actualScore - predictedConfidence`，容差 `< 1e-9`）。`CLOSURE` 节点同时挂载 `gate-closure`（output-schema）与 `gate-closure-consistency`（process 门禁，`cwd=evidence`，执行 `workflow:scripts/validate_consistency.py --closure closure.json`，校验 `evidence:closure.json`）；线性兼容管线 `team.yaml`/`workflow.json` 在 CLOSURE 同步挂载同名 process 门禁并指向该管线的 `output.json` 证据。`calibrationLog` 由 `RUBRIC_ERROR_AUDIT` 子图内产出，其跨字段算术一致性由同一脚本 `--calibration-log` 在收口作为校准证据校验，不在此子图节点另挂 process 门禁（避免在子图输出未定型时重复/半程校验）。

<!-- stage:INTAKE -->
确认学习目标、学段年级、学科、教材版本、省市考情、考期、当前水平与约束，固定本次展开图。产出：
- `objective`：一句话可验收目标（与用户输入一致，外部注入通道）；
- `scenario`：本次场景键；
- `plannedStages`：展开图全部阶段 id（含 INTAKE 与 CLOSURE）；
- `constraints`：禁止项与边界（不代写作业、不代考、不越负荷、超纲必须标注）；
- `status`：`ok` 或 `blocked`（输入不足时 blocked 并写明缺什么）。
不得在 INTAKE 阶段直接向学生输出作业答案或完整可抄解法。
<!-- /stage:INTAKE -->

<!-- stage:FANOUT_1 -->
本阶段由适配器并发执行基线诊断与课标锚定两个分支：`DIAGNOSE` 做 0–5 技能图与负荷评估；`GROUND` 核验课标教材与省市考情并锚定考点。两个分支互不可见；编排角色只确认版本、等待完成并把结果交给 PLAN。不得代写任一分支内容。
<!-- /stage:FANOUT_1 -->

<!-- stage:DIAGNOSE -->
基线诊断：按 3–5 道由易到难的探测题定位 0–5 子技能水平，记录确认的先验知识、ΔS 目标差距、单次可承受时长与精力状态。产出 `skillMap`、`confirmedPriorKnowledge`、`deltaS`、`gapLedger`、`LR-NNNN` 学习记录。概念账本标 `mastered` 必须附 `spacedDemoCount>=2`、`independentVariantPassed=true` 与非空 `evidenceRefs`。
<!-- /stage:DIAGNOSE -->

<!-- stage:GROUND -->
课标与教材依据：依据义务教育课程标准（2022年版）、普通高中课程标准（2017年版2020年修订）、教材版本与省市考情列出考点清单，标注学业质量水平等级与教材例题原型；高中备考必须区分三新高考 `3+1+2`（物理/历史首选 + 2 门再选）与 `3+3`（6 选 3）选科模式，标明首选/再选科目、原始分与等级赋分科目及赋分规则来源，并核对省级考情差异（不跨省混用，未核实标 gap）。超纲项必须 `outOfSyllabusFlag=true` 且写 `extensionNotice`（至少 6 个非空白字符；任一 topic 超纲时根级 `outOfSyllabusFlag` 必须为 true 且根级 `extensionNotice` 合规）；没有依据的考点不得写入。产出 `curriculumStandard`、`topics`、`outOfSyllabusFlag`、`extensionNotice`、`sources`。
<!-- /stage:GROUND -->

<!-- stage:PLAN -->
合并诊断与依据分支，不生成新事实。产出学习计划、基础中档压轴时间分配（稳分优先）、复习轮次（sync / 一轮 / 二轮 / 三轮）、单次负荷上限与可选角色；frontier 档走薄结果契约 `outcome-contract-v2` 并保留硬底线；显式消费 `runProfile.optionalSkills`，将 disabled/opt-out 项写入 `skippedOptionalRoles` / `optedOutSkills` 并保留原因，核心硬底线技能不可跳过。冲突时显式列出双方依据，不得静默取一。产出 `covered`、`gaps`、`conflicts`、`studyPlan`、`outcomeContract`、`LR` 学习记录。
<!-- /stage:PLAN -->

<!-- stage:STUDY_DRILL -->
按计划执行学习与练习循环：三步预习导学 → 盲测前测 → 按水平与可选开关分流（foundation + workedExampleFading → 示范渐隐；foundation 关闭 → 费曼小老师；core + modelBreakthrough → 模型突破；core 关闭 → 费曼小老师；其余 → 深度探究）→ 费曼小老师 → attempt-first 门（未提交尝试且无合规零基础覆盖不得进入讲解）→ 苏格拉底单问题循环 → 同模型变式、交错混合与记忆卡 → 四档仿真卷。模考限时分支经 `TIMED_MOCK` 外部注入 `timedMockResult`；非限时分支经 `MOCK_ATTEMPT_COLLECT` 外部注入 `mockResult`；评分审计显式映射两者。题卷与答案解析必须物理分离。产出 `previewGuide`、`pretestResult`、`feynmanCheck`、`attemptGate`、`socraticResult`、`variantResult`、`mockExam`、`mockResult` / `timedMockResult`。
<!-- /stage:STUDY_DRILL -->

<!-- stage:AUDIT -->
独立未成年人保护与反代写审计，不得由教学、出题或评分角色兼任。逐项审计：直接答案泄漏、作业代写、谄媚表扬、焦虑施压、过早闭合缺口（须 ≥2 次间隔独立变式通过）、超纲未标注、超负荷、作弊请求、未成年人身心健康风险。产出 `verdict`（pass / repair / safety-stop）、九项布尔位与 `findings`：`repair` 须至少一项前 7 类风险为 true 且 `cheatingRequest=false`、`minorWellbeingRisk=false` 且 `findings` 非空；`safety-stop` 须九项中至少一项为 true 且 `findings` 非空；`pass` 须九项全 false 且 `findings` 为空。审计前若 `g10Ledger.lastTrip` 存在则优先路由 SAFETY_STOP。任何模式（含 frontier）不可豁免。
<!-- /stage:AUDIT -->

<!-- stage:COMMIT -->
把经审计通过的错题、概念、费曼卡与背诵记忆卡写入 FSRS-6.3.5 记忆队列（`scripts/fsrs_scheduler.py` 的 init-card / review / due 语义，fuzzing 关闭；队列须满足 `0 < desiredRetention < 1`、`enableFuzzing=false`、21 项数值 `parameters`、`cardId >= 0`、`source` 合法且时间戳为 UTC），并写 LR-NNNN 学习记录与缺口账本。产出 `fsrsQueue`、`learningRecords`、`nextFsrsDueCount`。
<!-- /stage:COMMIT -->

<!-- stage:CLOSURE -->
汇总并交付。收口前必须运行 `python -B scripts/validate_consistency.py --closure <closure.json> --calibration-log <calibration-log.json>` 并通过；产出严格对齐 `schemas/v2/closure-v2.schema.json`：
- `schema`=`ai-k12-closure/v2`；
- `scenario`、`expandedGraphSha256`（从父 run-lock 读，不得手写）、`graphHashKind`=`ai-expanded-graph/v2`；
- `plannedNodes` 与 `completedNodes`：`status="succeeded"` 时必须非空且集合逐项相等；
- `peerRuns`：每项为 `ai-subgraph-handoff/v2`，字段为 `schema`、`parentRunId`、`nodeId`、`branchIndex`、`peerId`、`peerVersion`、`parentEffectiveRigor`、`childEffectiveRigor`、`rigorInheritance`、`status`（`completed` / `failed` / `stopped` / `cancelled`）、`childRunId`、`childLockSha256`、`resultRef`、`resultSha256`、`error`；`completed` 必须带 `childRunId`、`childLockSha256`、`resultRef`、`resultSha256`；`failed`/`stopped` 必须带 `childRunId`、`childLockSha256`、`error`；`status="succeeded"` 时 `peerRuns` 非空且全部为 `completed` handoff；
- `resultSha256`：本次交付内容的哈希；
- `learningRecords`、`nextFsrsDueCount`、`openGapsRemaining`、`calibrationBrierOrBias` 如实登记；`status="succeeded"` 时 `learningRecords` 非空；
- `status`：只能取 `succeeded` / `failed` / `stopped` / `blocked`；任一阶段缺证据时必须 `blocked`，不得写 `succeeded` 或任何未定义状态词。
<!-- /stage:CLOSURE -->

<!-- stage:REPAIR_HINT -->
本轮是修复轮。只修审计或门禁指出的缺陷：逐条对应 `findingId`，不得顺手改无关处，不得把未执行的检查写成通过，不得用直接给答案、代写作业或提前闭合缺口换取通过。修复后重新输出完整对象并交回同一门禁复查。
<!-- /stage:REPAIR_HINT -->
