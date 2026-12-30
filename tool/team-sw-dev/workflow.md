# team-group 父图提示词

本图只编排「谁做、按什么顺序、交什么证据」，不复制专家正文。专家的角色与边界来自其自身 `prompt.md` 与 tool-lock。

约定：
- 编译后父图包含 7 个执行阶段：5 个业务 schema 阶段（`INTAKE` / `SYNTHESIS` / `ARCHITECT` / `REVIEW` / `CLOSURE`，对应 `intake`/`synthesis`/`arch`/`critique`/`closure` 业务对象，非 `ai-team-handoff/v1` 信封）与 2 个宿主编排阶段（`FANOUT_1` / `FANOUT_2`，父图提交 schema 为 `schemas/fanout.schema.json`）。
- `team.yaml` 与 `stage-map.json` 中组内逻辑分支（`RESEARCH`/`SPEC`/`IMPLEMENT`/`TEST_DESIGN`）标注的 `outputs: schemas/peer-result.schema.json` 仅为逻辑分支结果约定，不是父图 `FANOUT_*` 提交 schema；**严禁**将 `peer-result.schema.json` 放入本团队 `schemas/` 目录（recompile 的 stale 清理会无条件 `sf.unlink()` 删除未受管 schema）。
- 任何逻辑分支子 run 不得由编排角色代跑，也不得用预写内容伪造专家产出；`childRunLockSha256` 必须取子 run `run-lock.json` 原始字节 sha256。

<!-- stage:INTAKE -->
确认任务边界、执行 G1 人类价值分叉访谈并固定展开图。宿主会话在 G1 节点按已知路径直读 `tool/team-sw-dev/agents/software-architect/skills/matt-wayfinder/SKILL-ROUTER.md` 与 `.../matt-grilling/SKILL-ROUTER.md`（不自动注入子 run），由人类完成最终拍板；未拍板时遵循 HITL 停等纪律（既不 `submit` 也不 `stop`）。产出：
- `objective`：一句话目标（≥8 字符），与用户输入一致；
- `scenario`：本次场景键；
- `plannedStages`：展开图全部 7 个父阶段 id；
- `constraints`：禁止项与边界；
- `status`：仅允许 `ok` 或 `blocked`（严禁写 `escalated`）；
- `gate1`（开放附加对象）：含 `state`（`confirmed` / `no-value-fork-confirmed` / `escalated`）、`decisions[]`、`noValueForkNote`（无分叉时必填非空）、`decider`（人类标识）、`decidedAt`（带时区 ISO 8601）、`pending[]`。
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

<!-- stage:SPEC -->
把任务收敛为可机械判定的验收标准。每条验收必须能被"通过/不通过"二值判断，禁止"体验良好""性能优秀"这类表述。产出 `goal`、`acceptance[]`（每条含 `id`、`criterion`、`check`）、`outOfScope[]`。
<!-- /stage:SPEC -->

<!-- stage:SYNTHESIS -->
合并并行分支的结论，不生成新事实。逐条核对 `aspects`：已覆盖的写 `covered[]`，未覆盖的写 `gaps[]`；两分支结论冲突时必须在 `conflicts[]` 中显式列出（含双方依据），不得静默取一。产出 `covered[]`、`gaps[]`、`conflicts[]`、`sources[]`。
<!-- /stage:SYNTHESIS -->

<!-- stage:FANOUT_1 -->
本阶段为父图编排阶段（父图提交 schema 为 `schemas/fanout.schema.json`，`payload.gates` 传 `[]`）。引擎不自动起子 run；由宿主按 `stage-map.json` 串行（并发取 1）直调 `tool/wf-runner/cli.py` 协议口拉起并跑完 2 个内嵌专家子 run，各自 `prepare` 必传 `target.x-embeddedParent: {"kind": "workflow", "id": "team-sw-dev"}` 与 `parentRunId`：
- `branch: 1`：逻辑 `stage: RESEARCH`（`worker: research` → `target.id = "research-analyst"`）；
- `branch: 2`：逻辑 `stage: SPEC`（`worker: product` → `target.id = "product-manager"`）。
宿主须在子 run `brief` 文本中附带仓根绝对路径、`<teamRoot>` 绝对路径与逻辑 stage 名（不往 `parameters` 塞额外键）；技能目录拼法 `<teamRoot>/agents/<agentId>/skills/<skillId>/`。子 run `WORK` 阶段须产出 `evidence/WORK/<attempt>/skill-receipt.json`（`receipt.stage` 填逻辑 stage 名 `RESEARCH`/`SPEC`，不填 `WORK`）并列入 `outputs`；逻辑结果约定参照 `schemas/peer-result.schema.json`（非父图提交 schema）。两子 run 均 `succeeded` 后宿主实测各子 `run-lock.json` 原始字节 sha256，按 `fanout.schema.json` 汇总提交（`branch` 为整数 1/2，分支 `status` 用 `completed`，顶层 `status` 用 `ok`）。
<!-- /stage:FANOUT_1 -->

<!-- stage:FANOUT_2 -->
本阶段为父图编排阶段（父图提交 schema 为 `schemas/fanout.schema.json`，`payload.gates` 传 `[]`）。由宿主串行直调 `tool/wf-runner/cli.py` 协议口拉起并跑完 2 个内嵌专家子 run，均必传 `target.x-embeddedParent: {"kind": "workflow", "id": "team-sw-dev"}` 与 `parentRunId`：
- `branch: 1`：逻辑 `stage: IMPLEMENT`（`worker: implement` → `target.id = "software-engineer"`；代码只写该子 run 隔离 `work/` 不回写共享仓；`standard` 投递 3 个技能含 `software-engineer-task-01`，回执须全部表态）；
- `branch: 2`：逻辑 `stage: TEST_DESIGN`（`worker: audit` → `target.id = "qa-engineer"`）。
宿主在 `brief` 中附带仓根绝对路径、`<teamRoot>` 绝对路径与逻辑 stage 名；子 run `WORK` 阶段产出 `skill-receipt.json`（`receipt.stage` 填 `IMPLEMENT`/`TEST_DESIGN`）并列入 `outputs`；逻辑结果约定参照 `schemas/peer-result.schema.json`。两子 run 均 `succeeded` 后实测 `childRunLockSha256` 并按 `fanout.schema.json` 汇总提交（`branch` 为整数 1/2，分支 `status` 用 `completed`，顶层 `status` 用 `ok`）。
<!-- /stage:FANOUT_2 -->

<!-- stage:TEST_DESIGN -->
只写测试，不得修改实现。逐条 acceptance 至少一个用例，覆盖正常、边界、失败三类。产出 `cases[]`（含 `acceptanceId`、`input`、`expect`）、`coverage`。
<!-- /stage:TEST_DESIGN -->

<!-- stage:REPAIR_HINT -->
本轮是修复轮。只修评审给出的缺陷：逐条对应 `defectId`，不得顺手改无关处，不得重写已通过的部分。修复后必须重跑受影响的测试。产出 `fixed[]`（含 `defectId` 与改动文件）、`retest`（命令与结果）、`unchanged`（声明未动的部分）。
<!-- /stage:REPAIR_HINT -->

<!-- stage:REVIEW -->
独立盲审与外层 G10 循环验收阶段（不得由实现者兼任；保留 `gate-review` `output-schema` 门）。宿主须先组装实体白名单盲审包（`blind-manifest.json`，禁放作者 `WORK`/`REPORT` `output.json`），派生上下文隔离的 `audit` 独立复跑用例并核对 `interfaces[]` 与 `mustVerify[]`；不可变轮次文件 `round-<n>-critique.json` 与升级卡草稿统一落盘隔离目录 `B/g10-rounds/`（显式覆盖原建议 `reports/g10/`）。
- `defects[]` 每项含 `defectId`、`dimension`（以 `critique.schema.json` 7 枚举为准）、`stage`（大写逻辑阶段 id）、`severity`、`evidence`、`fixHint`、`target`（非空）与必填布尔 `blocking`；
- 仅 `blocking: true` 缺陷计入同错重复指纹；实际生效熔断阈值读 `team.yaml` 的 `critique.maxRounds=3` 与 `critique.repeatLimit=2`（`budget.maxRepair=3` 仅预算展示）；第 `maxRounds` 轮若 `status=pass` 不触发轮次熔断；
- 中间轮与熔断停等均不 `submit` `REVIEW`（熔断时不 `stop`，按 HITL 停等纪律升级人类拍板）；仅最终 `pass` 且外部 `gate_audit.py g10` 通过后提交一次定稿（`status` 仅允许 `pass`/`blocked`）。
<!-- /stage:REVIEW -->
