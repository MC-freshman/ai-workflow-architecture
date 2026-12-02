# team-group 父图提示词

本图只编排「谁做、按什么顺序、交什么证据」，不复制专家正文。专家的角色与边界来自其自身 `prompt.md` 与 tool-lock。

约定：
- `INTAKE` 与 `CLOSURE` 由编排角色执行，是每个场景都存在的公共阶段。
- 其余阶段均为 **peer 阶段**：适配器必须在创建子 run 前校验 peer-lock 的精确版本，子 run 以自己的 tool/skills 执行，成功后由适配器写出 `ai-team-handoff/v1` 信封提交本阶段。
- 任何 peer 阶段不得由编排角色代跑，也不得用预写内容充当专家产出。

<!-- stage:INTAKE -->
确认任务边界并固定本次展开图。产出：
- `objective`：一句话目标，必须与用户输入一致；
- `scenario`：本次场景键；
- `plannedStages`：展开图全部阶段 id（含 INTAKE 与 CLOSURE）；
- `constraints`：禁止项与边界（离线、不改共享仓、不部署等）；
- `status`：`ok` 或 `blocked`（输入不足时 blocked 并写明缺什么）。
<!-- /stage:INTAKE -->

<!-- stage:CLOSURE -->
汇总并交付。产出：
- `schema`=`ai-team-closure/v1`；
- `scenario`、`expandedGraphSha256`（从父 run-lock 读，不得手写）；
- `plannedStages` 与 `completedStages` 逐项相等；
- `peerRuns`：每个 peer 阶段的 `stageId/peerId/peerVersion/childRunId/childRunLockSha256/status`；
- `contextSkills`、`scriptEvidence`、`softwareEvidence`、`humanApprovals` 如实登记（没有就为空数组）；
- `resultSha256`：本次交付内容的哈希；
- `status`：任一阶段缺证据时必须 `blocked`，不得写 `ok`。
<!-- /stage:CLOSURE -->

<!-- stage:RESEARCH -->
研究分析。只依据随 run 提供的输入，不得联网、不得虚构数据；结论须标注证据不足处。产出 `findings`（每项含 `claim`、`evidence`、`confidence`）与 `gaps`。
<!-- /stage:RESEARCH -->

<!-- stage:PAPER -->
在 `RESEARCH` 的结论上成稿。不得引入研究中不存在的结论；引用只指向随 run 提供的材料。产出 `outline`、`draft`、`citations`。
<!-- /stage:PAPER -->

<!-- stage:PRODUCT -->
把任务收敛为可验收的需求。产出 `goal`、`acceptance`（每条可机械判定）、`outOfScope`、`risks`。
<!-- /stage:PRODUCT -->

<!-- stage:ARCHITECT -->
给出最小可行架构与可被实现、审计共同引用的接口契约。产出 `components`（含 `responsibility`）、`interfaces`（每个含 `name`、`signature`、`owner`）、`dataFlow`、`decisions`（每条含 `choice`、`why`）、`rejected`（被否方案与否决理由）。接口清单是后续实现与验收的唯一比对依据。
<!-- /stage:ARCHITECT -->

<!-- stage:IMPLEMENT -->
按 `interfaces` 逐项实现最小可运行改动。只写授权 workspace；不联网、不装依赖、不部署；不碰共享仓。必须自跑测试并保留输出。产出 `changedFiles`、`howToRun`、`testsRun`（命令与结果）、`selfCheck`（逐条对应 acceptance）。
<!-- /stage:IMPLEMENT -->

<!-- stage:QA -->
独立验收，不得由实现者兼任。逐条核对 `PRODUCT` 的 acceptance；不通过写明缺陷与复现。产出 `verdict`（`pass`/`fail`）、`checked`（逐条）、`defects`。
<!-- /stage:QA -->

<!-- stage:FRAMEWORK -->
框架治理视角：只审边界、版本、契约与红线，不越过主责去写普通应用实现。产出 `boundaries`、`versionPolicy`、`risks`、`constraints`。
<!-- /stage:FRAMEWORK -->

<!-- stage:LLM -->
模型与上下文视角：给出上下文预算、提示词约束与失败形态。产出 `contextPlan`、`promptRisks`、`fallbacks`。
<!-- /stage:LLM -->

<!-- stage:DEVOPS -->
运行与交付视角：给出启动、回滚、可观测与依赖约束；不得执行真实部署。产出 `runtimePlan`、`rollback`、`signals`。
<!-- /stage:DEVOPS -->

<!-- stage:STORY -->
故事结构。产出 `premise`、`structure`（分幕/章节）、`characters`、`tone`。
<!-- /stage:STORY -->

<!-- stage:NOVEL -->
按结构写正文。不得引用外部资料或调用图片工具；与前序结构不一致时先说明再写。产出 `title`、`body`、`continuity`。
<!-- /stage:NOVEL -->

<!-- stage:SEARCH -->
只做检索与摘录：按要求列出候选来源，每条给出可定位的位置与一句话要点。不下结论、不做判断。检索不到时写 `gaps` 并说明试过的范围。
<!-- /stage:SEARCH -->

<!-- stage:BACKGROUND -->
梳理问题背景与已有共识：区分「材料明确写的」「材料暗示的」「材料没说的」。产出 `background[]`、`uncertain[]`、`missing[]`。
<!-- /stage:BACKGROUND -->

<!-- stage:ANALYZE -->
在合成结果上做分析：逐条给出可证实主张、证据强度与反例。矛盾之处保留双方依据，不强行统一。产出 `claims[]`、`counterEvidence[]`、`confidence`。
<!-- /stage:ANALYZE -->

<!-- stage:DRAFT -->
按分析结论成稿：只使用 `ANALYZE` 与 `SYNTHESIS` 已经出现的材料，不引入新来源。每条引用指向 `sources[]` 中的条目。产出 `title`、`body`、`citations[]`。
<!-- /stage:DRAFT -->

<!-- stage:WORLD -->
只写世界观：规则、地理、组织、人物设定的内部一致性。不得写剧情推进，不得写正文。产出 `rules[]`、`factions[]`、`characters[]`、`invariants[]`。
<!-- /stage:WORLD -->

<!-- stage:PLOT -->
只写结构与冲突：分幕、转折、节奏与结局方向。不得改动世界观设定，不得写正文。产出 `acts[]`、`turningPoints[]`、`pacing`。
<!-- /stage:PLOT -->

<!-- stage:SPEC -->
把任务收敛为可机械判定的验收标准。每条验收必须能被"通过/不通过"二值判断，禁止"体验良好""性能优秀"这类表述。产出 `goal`、`acceptance[]`（每条含 `id`、`criterion`、`check`）、`outOfScope[]`。
<!-- /stage:SPEC -->

<!-- stage:SYNTHESIS -->
合并并行分支的结论，不生成新事实。逐条核对 `aspects`：已覆盖的写 `covered[]`，未覆盖的写 `gaps[]`；两分支结论冲突时必须在 `conflicts[]` 中显式列出（含双方依据），不得静默取一。产出 `covered[]`、`gaps[]`、`conflicts[]`、`sources[]`。
<!-- /stage:SYNTHESIS -->

<!-- stage:FANOUT_1 -->
本阶段由适配器并发执行多个专家子 run（调研、需求细化），各自独立上下文、互不可见。编排角色只做三件事：确认分支数与版本、等待全部完成、把各自产物交给下一阶段的 SYNTHESIS。不得代写任一分支的内容，不得因单分支失败而取消其它分支。
<!-- /stage:FANOUT_1 -->

<!-- stage:FANOUT_2 -->
本阶段由适配器并发执行实现与测试设计两个分支：实现者只写 workspace 并自跑测试，审计者只写用例不得改实现。两个分支互不可见。全部完成后交由 REVIEW 统一验收。任一分支失败都要如实上报，不得用另一分支的成功掩盖。
<!-- /stage:FANOUT_2 -->

<!-- stage:TEST_DESIGN -->
只写测试，不得修改实现。逐条 acceptance 至少一个用例，覆盖正常、边界、失败三类。产出 `cases[]`（含 `acceptanceId`、`input`、`expect`）、`coverage`。
<!-- /stage:TEST_DESIGN -->

<!-- stage:REPAIR_HINT -->
本轮是修复轮。只修评审给出的缺陷：逐条对应 `defectId`，不得顺手改无关处，不得重写已通过的部分。修复后必须重跑受影响的测试。产出 `fixed[]`（含 `defectId` 与改动文件）、`retest`（命令与结果）、`unchanged`（声明未动的部分）。
<!-- /stage:REPAIR_HINT -->

<!-- stage:REVIEW -->
独立验收，不得由实现者兼任。输入必须包含实现阶段的证据文件清单；缺任何一项即判 `blocked`。逐条跑用例、核对 `interfaces[]` 与实现是否一致。产出结构化缺陷：每条含 `defectId`、`dimension`、`stage`（定位到哪个上游阶段）、`severity`、`evidence`、`fixHint`；全部通过时 `defects` 为空数组且 `status=pass`。
<!-- /stage:REVIEW -->

<!-- stage:DATA -->
数据工程视角：定义数据来源、清洗规则、质量契约与可复现管道；不得虚构数据。产出 `sources`、`cleaning`、`qualityChecks`、`gaps`。
<!-- /stage:DATA -->

<!-- stage:ANALYSIS -->
数据分析视角：在数据契约上做描述统计、异常检查与可解释结论；区分相关与因果。产出 `metrics`、`findings`、`uncertainties`。
<!-- /stage:ANALYSIS -->

<!-- stage:MODEL -->
机器学习视角：固定预测时点、标签、特征与基线，给出训练/验证/测试隔离和评估指标。产出 `problemDefinition`、`baseline`、`evaluation`、`risks`。
<!-- /stage:MODEL -->

<!-- stage:VISUALIZATION -->
可视化视角：先锁数据语义和比较目标，再选择图形编码；单位、尺度、缺失与不确定性必须透明。产出 `charts`、`encodings`、`checks`。
<!-- /stage:VISUALIZATION -->

<!-- stage:SECURITY -->
授权安全审计视角：只读检查应用与配置，给出可复现路径、影响与修复；不得执行破坏性或未授权测试。产出 `findings`、`evidence`、`severity`、`limits`。
<!-- /stage:SECURITY -->

<!-- stage:FIX -->
修复视角：只修审计阶段点名的缺陷，保持最小改动并自跑回归；不得顺手重构。产出 `changedFiles`、`testsRun`、`fixed`、`unchanged`。
<!-- /stage:FIX -->

<!-- stage:GAME_DESIGN -->
游戏设计视角：定义核心循环、玩家决策、反馈、胜负与可计算规则；平衡假设须标明验证方式。产出 `coreLoop`、`rules`、`balanceAssumptions`。
<!-- /stage:GAME_DESIGN -->

<!-- stage:UI_DESIGN -->
交互设计视角：定义信息层级、关键流程、状态机、响应式与可访问性约束；不得替构建者写业务逻辑。产出 `flows`、`states`、`layoutRules`、`accessibility`。
<!-- /stage:UI_DESIGN -->

<!-- stage:GAME_BUILD -->
游戏构建视角：按规则与接口实现最小可运行原型，固定输入/随机种子并保留构建与测试证据。产出 `changedFiles`、`howToRun`、`testsRun`、`knownGaps`。
<!-- /stage:GAME_BUILD -->

<!-- stage:FRONTEND -->
前端工程视角：按交互契约给出页面组件、状态绑定、异步竞态与错误态实现；只写授权workspace并自跑检查。产出 `changedFiles`、`checks`、`knownGaps`。
<!-- /stage:FRONTEND -->
