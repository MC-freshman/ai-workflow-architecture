# <workspace-root> 架构环境环 — Wayfinder 地图

GitHub tracker: https://github.com/MC-freshman/ai-architecture-usability-map

Label: `wayfinder:map`
Tracker: GitHub issues（本图 canonical）；本地镜像在 `docs/wayfinder-architecture-usability/`。

## Destination

定义并裁定架构作为 harness/agent 之外的“环境环”契约：项目状态与共享记忆跨 harness、模型与上下文压缩保持连续；技能/专家/软件 MCP 由统一环境档案解析并经各端适配器渲染，不再逐平台手工配置；版本更新在发布前通过兼容门，对进行中的项目表现为可选的原子升级，而不是用中拒绝；所有 run 与拒绝都给出“发生了什么 / 为什么 / 下一步 / 证据”的人话摘要。实施另立 P 表。

## Notes

**定位**：环境环 = 多 harness 环境下的任务控制面与治理底座，不控制模型推理或 harness 内部执行；只管理合同、状态、权限、证据与呈现。概念图：Environment（外环）→ Agent（虚线）→ Harness（蓝）→ Model（黄）。

**人的路径**：当前用户本人（A），未来协作者（B）。本图只保证“不堵死”协作者路径；身份、权限、多用户另立 Map 4。

**痛点样例（用户 2026-12-10 实述）**：

1. 换 harness、换模型或上下文压缩后，项目文档与功能更新不对齐，共享记忆丢失。
2. 每端单独配置 skill、agent、software MCP；用户还要按顺序挑专家、流程、模型才能保证质量。
3. harness 官方更新时用户无感；架构更新若验证不全，使用 `/wf`、`/wfa`、`/wfat` 时会被拒绝，或 agent 追问架构问题，消耗 token、打断任务。
4. 可读性：术语过载、太长没结构、机器腔（ABE）。

**约束**：

- 只做决策，不做实现；不写共享仓、不切 `current`、不改平台生产配置。
- BP-1/4/5 红线保留：已发布字节只读、run-lock 钉版、不一致即拒、无 P 表不施工。
- 本图先定逻辑契约；是否新增共享仓另票裁定（默认不新增）。
- 每会话最多解一张 HITL 票（research 票除外）；认领前把 `Status:` 改为 `claimed`；阻塞用 GitHub native blocked-by。

**地图组合**：

- Map 1（本图）：环境环契约。
- Map 2（另立）：验证与变更成本（A–D 分档、增量哈希、单格校验、发布门实现）。
- Map 3（另立）：质量与评测（跨 harness/模型质量、专家/技能选择、评审环）。
- Map 4（另立）：协作者体验（身份、权限、上手、多用户）。

Map 2/3 以本图的“更新可见性”和“证据接口”为输入。

**术语**：

- **环境环**：跨 harness/模型的稳定层，拥有合同、状态、证据与呈现。
- **环境档案（domain profile）**：一个领域选定的专家、工作流、技能、软件 MCP、模型档位。
- **环境快照**：项目钉定的一组资源版本 + 环境档案 + 模型类别/要求。
- **人话摘要**：发生了什么 / 为什么 / 下一步 / 证据 四段式。
- **更新可见性**：新版本何时、以何种方式对项目可见；默认显式升级。

## Decisions so far

- [环境环边界与所有者](https://github.com/MC-freshman/ai-architecture-usability-map/issues/2): 环境环 = 控制面/治理底座；先逻辑契约层，不新建共享仓（等减负完成后另裁）；agent 是 run 内 worker，走小启动包 + scoped API + 退出包，不直接读写共享状态；环内按 ID 解析，环外按 binding；管理台是可选诊断台，不是权威源。
- [连续性与 resume brief](https://github.com/MC-freshman/ai-architecture-usability-map/issues/4): 连续性对象七类（目标/范围、决策/术语、未决/下一步、变更/对齐、证据/验收、环境/权限、交接说明），原始对话不纳入；resume brief 一页七段，来源混合（state 短字段 + 登记文档 + checkpoints/config，memory 仅背景），纯投影不改写；检测采用“边界注入 + 调用锚点（projectId/stateRev/briefRev）+ 每用户回合 3 行头 + 可选压缩钩子”，缺失/过期读继续、写前刷新，版本/锁不一致按 BP-4 拒；跨端采用“项目级 brief + stateRev，run 级自动留底 run-lock 摘要（id@version + contentManifestSha256 + lockSha），缺摘要/对不上标未验证、只读或确认”；brief 只生成视图，不存权威文件。
- [更新可见性契约](https://github.com/MC-freshman/ai-architecture-usability-map/issues/3): 默认项目环境快照 + 显式升级（`follow-current` 仅项目显式声明，金丝雀转 Map 2）；发布门两层——资源层跑新版本目录 + 封印一致 + 依赖可解析 + 最小加载，契约/引擎/能力面跑一条 conform + 兼容检查，破坏性变更新主版本，矩阵只在首次接入/大版本升级，平台配置与文档不进发布门；快照存 `share/projects` 的 `state.json` `environment` 小节（直选 pins + profileRef + contract + model + previous，不存哈希），当前 + previous 最多两份，run-lock 摘要每活跃 run 一份、终态删，升级记录一行、留最近 20 条；升级体验为会话内预览（最新标最新）→ 用户确认 → 原子执行 / 一键回滚；解析顺序快照 → tool-lock 闭包 → run-lock 记录，快照与 tool-lock 冲突按 run 处理（在途 run 不打断，下一 run 用新版；解不了只拒该 run）。
- [环境档案与各端适配器](https://github.com/MC-freshman/ai-architecture-usability-map/issues/5): 档案是项目状态里的薄 `domainProfile`（domain + teams/experts 允许池 + workflow + 额外 skills + software binding 引用 + rigor 默认 + gates 引用 + overrides；不存资源内部定义、不存模型）；权威在项目状态，registry 只做只读菜单，覆盖直接写档案，不新增 profile 资源/发布器/门；各端只留一个桥（共享核心 + 每端薄壳），桥只调 wf-kernel call、不选版/不写状态/不绕过 kernel，平台 config 只留宿主/凭据引用/能力声明，入口壳与 MCP 配置由环渲染、桥物化；Agent 选择为“档案定池、AI 定人”，AI 按任务选团队或按阶段点专家，per-run 可覆盖，实际选择记 run-lock，选不到报 CAPABILITY_UNAVAILABLE 不隐式默认；失败处理为统一错误信封（CAPABILITY_UNAVAILABLE + reason）在会话里给四段式 + 四个审批动作（重选/跳过/修环境/停止），默认停，跳过只记未验证/降级不记通过。

- [人话摘要契约](https://github.com/MC-freshman/ai-architecture-usability-map/issues/6): 固定四段（发生了什么/为什么/下一步/证据），四段名与顺序固定、每段可短至一行、无内容写"无"、不得省略；证据段只放引用（run id/错误码/诊断路径），不贴原文，字段留 T6；正文中文，默认 4 行、硬顶 5 行（只一段可多占一行），行按换行算、单行 ≤80 字，详情另取（固定"详情"动作 + 引用），折叠只是管理台呈现；机器格式（JSON/信封）与摘要两通道并行，摘要不取代机器通道；术语三档（正文禁用换用户词 / 专名首现一句 ≤15 字 / 错误码·版本·路径·哈希·内部编号只进证据段），词表单一源随渲染器、docs-site 可查、管理台复用，不新增共享仓/发布门；五类触发（run 关闭/拒绝/升级提示/状态查询/agent 追问）同骨架、条件触发——升级提示一版本一次、"以后再说"静默，agent 追问转四段 + 四审批动作、禁止原样透传，阶段进展不刷屏；验收两层——机器门（四段/长度/禁用词/五类触发覆盖/机器信封仍在，一条 conform 出 pass/fail）+ 人话门（成功/拒绝/升级 3 个真实样例前后对照，用户按 ABE 三问签字，仅首次落地/词表大改/结构改版时做），架构师与实现者不自判人话；按推荐试行。

- [证据接口（给 Map 3）](https://github.com/MC-freshman/ai-architecture-usability-map/issues/7): 必记 5 类（`resources` / `environmentSnapshot` 引用+snapshotRev / `acceptance` 的 gate id / `outcome` / `durationMs` 由事件时间戳派生），`platform` 原样保留；明确不记模型、harness 细分、上下文压缩事件、用户评分（不留占位）；token 走试行（能采就采、估算不冒充实测、不进门不拒 run、Map 3 立项时收口）。证据全部落平台私有 run 包，**共享区零新增**（T2「终态删」不必改）；载体是 run 包内一份投影 `run-handoff.json`（`in` 启动 / `out` 收口两段），值/引用判据为「一句话且不变→值，超过一行/会变/原始字节→引用」，**哈希只抄不算**；投影是承接面——新增交接内容必须进投影，字段清单单一源随渲染器，核心字段严格 + `extensions` 命名空间（key 须登记），新增=次版本、改名/删/改语义=主版本，优化由真实缺口触发、攒批发版。接口 `ai-run-handoff/v1.0` + `ai-run-lock/v1.4`（只加 `environmentSnapshot`，运行期不改）；`handoff-bundle/v1` 已发布字节不动、不发 v2，跨端交接直接用 `out` 段，去掉 `integrity` 清单哈希（列表增删不可验证，用 T3「未验证 / 只读或确认」兜底）；最小集不含分数 / 等级 / 评价。隐私边界四条（禁凭据身份、禁正文、禁本机绝对路径、禁未裁定采集项）；成本四条（只抄不算、不新增扫描校验、两次小写入、不新增产物）；token 试行数据不进投影。Map 3 跨端汇总需逐端取 run 包或走交接接口。
- [Harness 能力漂移检测](https://github.com/MC-freshman/ai-architecture-usability-map/issues/8): 漂移是独立事件，不是环境快照的一部分——`environment` 小节保持 T2 五项不变；档案侧只增一个薄的 `domainProfile.requires`（需要哪些原生技能 / 解释器 / MCP，不写当前 harness 是什么），事实侧由桥运行时探出、不落项目状态；对不齐复用 T4 的 CAPABILITY_UNAVAILABLE + reason → T5 四段式 + 四个审批动作，不新增错误码、不自动降级。probe 记 5 键（`capturedAt` / `harness` id@version / `native` 排序数组 / `interpreters` 名称→版本 / `mcp` id→状态），不记能力声明（属预期侧、平台 config 已有）、不记 `platform`、不记解释器可用性、不记 `schema`、不记本机绝对路径、不记模型、不进 run 证据（T6 一字不回改）；清单必须全量、版本号必须记。检测三处——会话启动、每个 run 启动、升级前；run 内不探，发布门不探（发布门是架构侧机制，塞进去等于读本机环境，与 BP-2 相冲）。两道——规则道比对旧记录与新记录算 `impact` 三档（none / notice / blocking），零 token 可复核；模型道比对预期（档案 `requires` + run-lock 钉版 + 环渲染产物）与实际，抓没被记录到的漂移，不依赖 baseline、换端首次打开也可用，只报不改、结论措辞为「疑似」并带依据、不设额外扫描点、不覆盖 fail-closed。模型道报出疑似漂移时：能对齐则流式输出一句话（不是四段式、不刷屏、单行 ≤80 字）不断任务；对不齐走四段式 + 四个审批动作、默认停；probe 失败与能力缺失都 fail-closed 但 reason 不同，只拒该 run、在途不打断。处理按「重渲染是不是确定性的」切——确定性渲染自动重渲染（试行：产物标试行、保留上一份可回退、不进门、不因试行拒 run），需要模型决定怎么适配的不自动，`blocking` 不重渲染，渲染失败只拒该 run。漂移记录落平台私有环境侧（与 probe 同处），不进 run 包、不进 `run-handoff.json` 投影、不进项目状态、不进共享区，不登记 `extensions` key、不发接口次版本；跨端看不到历史漂移是明确取舍（两道检测都不依赖历史）；换端首次无上一份 probe 时规则道不判漂移、只有模型道能判，不得把「规则道没报」读成「没漂移」；记录 5 键（`detectedAt` / `comparedTo` / `changes` / `impact` / `reason`），probe 留当前 + 上一份、漂移记录留最近 20 条；人话通道复用四段式 / 流式一句 / 状态查询列出本机最近漂移；待办——「harness」「漂移」进 T5 词表。

## Not yet specified

- 外部本体的 binding 具体 schema 与存储细节——T4 只定了引用关系，细节仍待。
- 模型解析——用户 2026-12-10 暂缓；档案不写模型。
- 跨项目共享 domainProfile 模板——T4 暂不做；复用成为刚需时另票。
- 用户评分采集（谁给 / 存哪 / 能否跨端）——T6 裁定不记，Map 3 评审环需要时另票；token 转正亦另票。
- `handoff-bundle/v1` 与 `run-handoff` 的共存 / 迁移细节——T6 定新 run 不再写 v1，v1 保留给已有实现与历史 run，迁移未裁。
- 协作者身份/权限模型——Map 4。
- 旧项目批量升级/迁移策略——单项目首次打开自动钉已定（T2）；批量升级/迁移仍待。
- 状态不一致的严重度与补充机制（workspaceManifest、evidence gate、checkpoint、briefManifest、哈希策略）——用户 2026-12-10 暂 hold；若实际使用中问题大再添加。
- `domainProfile.requires` 的具体键名与版本比较语义——T7 只裁了它存什么（需要哪些原生技能 / 解释器 / MCP），键名与比较表达（如 `node>=24` 怎么写）未裁；probe 字段已裁。
- `run-handoff.json` 的 `in` 段如何区分环内容与 run 内容、`out` 段 `stateDelta` 如何标为提议——原则已裁（1-A 补充评论，2026-12-11：`projectBrief` / `environmentSnapshot` / `continuity` 等环内容只能作引用、run 不得改写；`stateDelta` 是 run 的提议，由环落盘），字段表达与 schema 归实施 P 表。

## Out of scope

- 实施、发布、切 `current`、改生产配置、部署、推送——本图只出决策；实施另立 P 表。
- Map 2 的具体实现（增量哈希、单格校验、发布门代码）——另立图，以本图为输入。
- Map 3 质量与评测（金标任务、模型对比、领域评审）——另立图，以本图证据接口为输入。
- Map 4 协作者身份/权限/多用户——另立图。
- 管理台 UI 重做、docs-site 改版——消费面另案。
- 新建共享仓——本图不做；等减负完成后按 BP-1 四项审计另裁（用户 2026-12-10 明示）。
- 跨机调度、在途 run 热迁移——4.0.0 明写不做。
- 已发布字节原地修改、放宽 BP-1/BP-4 红线。

## 本地导航（非 #1 正文）

- [跨票去重 1-A：跨端交接载体与摘要方向](issues/dedup-1A-跨端交接载体与摘要方向.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7609580839)，2026-12-11 用户裁定；第五节两条缺口待回填 `Not yet specified`（缺口 1 已由 1-A 补充消解）。
- [跨票去重 1-A 补充：摘要定位、自动留底与留存口径](issues/dedup-1A-补充-摘要定位与留存口径.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7609949490)，2026-12-11 用户裁定；含 1-D 留存口径收敛。
- [跨票去重 1-B：升级提示的频率、去重范围与动作名](issues/dedup-1B-升级提示口径.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7609950066)，2026-12-11 用户裁定。
- [跨票去重 1-C + 2-A：错误信封与 fail-closed 口径收敛](issues/dedup-1C-2A-错误信封与fail-closed口径.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610149045)，2026-12-11 用户裁定；含 T4 §5 待回改一句（硬停定义）。
- [跨票去重 2-B + 2-C + 2-D：environment 小节字段边界收敛](issues/dedup-2BCD-environment字段边界.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610209041)，2026-12-11 用户裁定；含 T7 §4「五项」待回改。
- [跨票去重 1-E + 3-A + 3-F：通知类型与试行口径](issues/dedup-1E-3A-3F-通知类型与试行口径.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610352825)，2026-12-11 用户裁定；含 T7 §3 待回改一句。
- [跨票去重 2-F：「最新」的两种说法](issues/dedup-2F-最新措辞.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610467290)，2026-12-11 用户裁定；含 T5 §3 词表待回改一行。

## 回填记录（非 #1 正文）

- T4（#5）[口径补充](https://github.com/MC-freshman/ai-architecture-usability-map/issues/5#issuecomment-7610510112) — `reason` 扩 8 项、硬停定义、`requires` 分界、`model` 归属。
- T7（#8）[口径补充](https://github.com/MC-freshman/ai-architecture-usability-map/issues/8#issuecomment-7610510702) — 五项改写、升级提示改引环境变化通知、`model`/`requires` 适用范围。
- T5（#6）[词表补充](https://github.com/MC-freshman/ai-architecture-usability-map/issues/6#issuecomment-7610511308) — 词表加「仓库最新」、摘要/通知分界。
- 地图 #1 [勘误](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610512024) — 1-C+2-A 第五节「6 项枚举保留」更正为扩 8 项。
- [未裁项裁定：requires 的键名与版本比较语义](issues/decision-requires-键名与比较语义.md) — 地图 #1 [评论](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7614522844)，2026-12-11 用户裁定；P8b 阻塞解除。
