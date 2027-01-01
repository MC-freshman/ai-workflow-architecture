# team-topic-scout 父图提示词

本图只编排「谁做、按什么顺序、交什么证据」，不复制专家正文。专家的角色与边界来自其自身 `prompt.md` 与 tool-lock。

约定：
- `INTAKE` 与 `CLOSURE` 由编排角色执行，是每个场景都存在的公共阶段。
- 其余阶段均为 peer 阶段：适配器必须在创建子 run 前校验 peer-lock 的精确版本，子 run 以自己的 tool/skills 执行，成功后由适配器写出 `ai-team-handoff/v1` 信封提交本阶段。
- 任何 peer 阶段不得由编排角色代跑，也不得用预写内容充当专家产出。
- 完整 11 节点「两轮检索 + 三道闸」选题图见 `team-graph.json`（`ai-team-graph/v2`，workflowId=`team-topic-scout`：AUTO_INTAKE → SCOPING_SCAN（Gate A 两轮全文检索）→ GAP_MAPPING → NOVELTY_COLLISION_CHECK（反向撞车闸）→ CHAIN_ASSEMBLE_6PLUS6 → VIABILITY_CRITIQUE → SUPPORT_GATE_CHECK（Gate B/C）→ TOPIC_SHORTLIST_APPROVAL → EXPORT_ENTRY_GATE → CLOSURE；非学术双用途/幻觉引用/重复失败路由 SAFETY_STOP）。
- 硬规则 preprintCannotFinalKill：预印本不构成最终撞车击杀判定——只有同行评审 exact/partial 命中，或预印本 overlapLevel=exact（本质相同）才允许 kill；preprint+partial/orthogonal 只能产出 monitor/narrow 警告。该规则同时写入 `schemas/v2/collision-check-v2.schema.json`（常量与 allOf/if/then 强制），schema 校验会直接拒绝 preprint+partial+kill 组合。
- `requireFullTextNotes` 恒为 true：仅读到摘要的论文一律进 `leadsPool`，绝不进 `supportPool`。

<!-- stage:INTAKE -->
确认选题侦察的领域、贡献模式与约束，固定本次展开图。产出：
- `runProfile`（`ai-topic-scout-run-profile/v2`）：`domain`、`contributionMode`（attack-and-defense-only / non-empirical-general / allow-measurement）、`requireCompleteAttackRoute`、`requireFullTextNotes`(恒 true)、`minCcfASupport`、`constraintProfile`、`academicContextOnly`、`dualUseRiskTriggers`；
- 双用途风险命中且 `academicContextOnly != true` 时路由 `SAFETY_STOP`，不得继续侦察；
- `status`：`ok` 或 `blocked`（输入不足时 blocked 并写明缺什么）。
<!-- /stage:INTAKE -->

<!-- stage:SCAN -->
两轮检索（第一轮定界 + 第二轮反向扩展）：多通道真实检索并产出全文结构化笔记。Gate A 底线：仅读到摘要的论文一律进 `leadsPool`，绝不进 `supportPool`；检索式/时间窗/纳排标准可复现。产出 `scanResult`、`leadsPool`、`supportPool`。
<!-- /stage:SCAN -->

<!-- stage:MAP -->
权威种子映射：从支撑池证据推导候选空白（gapType 六类之一）与完整攻击/论证路由；`completeAttackRoute` 每一跳必须有 `representativeWork` 与 `venueStatus` 支撑，无据跳不得写入。产出 topic card（`ai-topic-card/v2`）。
<!-- /stage:MAP -->

<!-- stage:COLLISION_CHECK -->
独立反向撞车审计（不得由分析师兼任）：用同义词/近义表述反查，试图击杀每个候选选题；执行 preprintCannotFinalKill 硬规则——仅同行评审 exact/partial 或预印本 exact 可判 kill，preprint+partial/orthogonal 只产出 monitor/narrow 警告。产出 collision report（`ai-topic-collision-check/v2`）与 `cannotClaimPhrases`。
<!-- /stage:COLLISION_CHECK -->

<!-- stage:CRITIQUE -->
严格学术审稿人批判：非实证可行性、致命拒稿点清单、最小可辩护论证、与最近邻 3-5 篇的新颖性对比；只出结构化批评不改卡；分析师据此更新 topic card 的 `sixPlusSixCheck`（6 项空白自检 + 6 项论文自检，逐项 pass/conditional/fail）与 `verdict`。
<!-- /stage:CRITIQUE -->

<!-- stage:CLOSURE -->
汇总并交付。产出：
- `closure`（`ai-topic-scout-closure/v2`）：`shortlistedCount`、`candidateOnlyCount`、`rejectedOrCollidedCount`、`leadsPoolCount` 如实登记；
- `handoffRef`：已批准交接时指向 entry-gate-handoff 产物，no-viable-gap 关闭时为 `null`；
- `unvisitedDatabases` 显式列出，不得把未查的库写成已查；
- `decisionLog`：本次侦察的关键取舍逐条留痕。
<!-- /stage:CLOSURE -->

<!-- stage:REPAIR_HINT -->
本轮是修复轮。只修审计或门禁指出的缺陷：逐条对应 `findingId`，不得顺手改无关处，不得把未执行的检查写成通过，不得把仅读摘要的论文写进支撑池，不得用预印本 partial 命中冒充最终击杀。修复后重新输出完整对象并交回同一门禁复查。
<!-- /stage:REPAIR_HINT -->
