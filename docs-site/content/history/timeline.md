# 架构演进时间线

> 本页截至 2026-09-22；此后 BP-4 于同日裁减为两项机制，2026-10-28～10-30 的管理台、qoder-cn 入驻与共享侧变化见 [平台接入清单 §8.32](/docs/architecture/platform-checklist) 与根仓更新日志。

按日期记"哪天定了什么、哪天跑了什么"。**每条都给出可以在本站回读的页面**；日期与结论取自各文档自己的定稿注记与 `平台接入清单.md` 的分节账，不在此重述条文。

## 2026-09-07 → 09-14 ｜ 工作流体系成形

- 主方案序列 Phase 0 → 1 → 5A → 2 → 3 → 4 执行完毕；赛后把未完成项合并成收口台账（→ [赛后收口清单](/docs/history/post-competition-closeout)）。
- 2026-09-14 三道门 G1 / G2 / G3 闭合；总手册统一为"统一版 v2.0"（→ [Agentic Workflow 总手册](/docs/quick-start/master-manual)）。

## 2026-09-15 ｜ 架构 1.0.0 定稿

- 接口、不变量与四条验收结论定稿；平台表 09-17 按实测修订（→ [架构 1.0.0](/docs/architecture/1.0.0)，**冻结历史基线**）。
- 当日发布边界与接入状态两份补件（→ [发布边界](/docs/architecture/1.0.0-release-boundary)、[接入状态](/docs/architecture/1.0.0-integration-status)）。
- 判据口径：接口可调用（prepare→next→stop），**不是**业务跑完。

## 2026-09-16 → 09-17 ｜ 平台逐个升格

- `qoder`（09-15 按八项接口接入）、`doubao`（09-16）、`workbuddy`（09-16）依同一判据升格；`codex` / `zcode` 在先。
- 09-17 `zcode` 重建：矩阵读数不变，但脚本沙箱 / peer / MCP / 数模求解链**未恢复**——该缺口按 BP-2 记作 zcode 的待补项，不是别人长期绕行的理由。
- 同期两份演进提案（→ [2.0→3.0 提案](/docs/history/proposal-2.0-3.0)，其验收段与平台分层**与 BP-2/BP-3 冲突，只作留档**）。

## 2026-09-18 ｜ 架构 2.0.0 定稿 + `software` 仓设立 + BP-1~4 确立

- 四条硬门按 zcode / qoder **各自证据**成立（不互抄）；引擎新增 `executionBackend` / `scannerRelease` / `projectWriteRoots` / `peerDispatcherModule` 四键，独立契约包 `runtime-contracts 1.1.0`（→ [架构 2.0.0](/docs/architecture/2.0.0)）。
- **带偏差定稿**：四门未在两平台全绿、观察窗口未走完 → 见其 §10。其 §9 平台表与 §10 归属表**至今仍是平台接入状态的现行载体**。
- 同日 `software` 经用户授权设立为第三共享仓（只放配方，不放本体）；配套 [迁移指南](/docs/architecture/2.0.0-migration) 与 [恢复手册](/docs/architecture/2.0.0-recovery)。
- **BP-1 ~ BP-4 经用户授权写入全部治理文档**（→ [基本原则](/docs/architecture/basic-principles)）。

## 2026-09-19 ｜ 共享 `current` 切换 · qoder 接入面灭失与重出证 · 两轮修复

- 共享 `current` 切换（`wf-runner` / `repo-lint` / `runtime-contracts`），**切的是指针，不是字节**。
- qoder 生产接入面灭失 → 按 2.0-F 还原配置面、2.0-G 重出证（jail 边界、门1 真 script 阶段到 `succeeded`、门2 负向面 + `platform-conformance`、矩阵 `FAIL 0`）；09-18 那批 baseline 一手证据**永久不可回读**，只作文档转述。
- **2.0-H 框架收口轮**：把 2.0 的账分成框架与平台两类，平台侧一律移交各平台自证。
- **2.0-X 修复轮**：发布 `wf-runner 0.7.9`、`architecture-ops 1.1.0`、`platform-conformance 1.1.0`（判据 harness 首次成为共享版本件）。
- 同日新增 **BP-5 分步实施与完成判定**（→ [2.0.x 框架收口与修复方案](/docs/history/2.0.x-framework-closeout)）。

## 2026-09-19 → 09-20 ｜ 架构 2.1.0（2.1-A，框架侧）

- 按 [2.1.0 定稿实施表 P1…P9](/docs/history/2.1.0-final-plan) 逐行跑完，发布 `wf-runner 0.8.0`、`runtime-contracts 1.2.2`、`platform-conformance 1.2.0`。
- 三件关键变化：**A 轴三档 rigor**（门禁/密封/往返按档增减，功能面三档一视同仁）、**每 run 一次权威环境哈希后增量复用**、**§3.2 脚本执行降级阶梯**（主机一档必须当次同意）。
- D-27 两面闭合；BP-4 当时三机制（交接包 / 续跑版本校验 / exclusive 仲裁键）落进契约；2026-09-22 裁减为两项。
- **发布 ≠ 采纳**：共享 `current` 一字未翻，qoder 生产仍显式钉 0.7.7（设计来源 → [2.1.0 更新方案](/docs/history/2.1.0-update-plan)）。

## 2026-09-20 → 09-21 ｜ 架构 3.0.0（3.0-A 框架侧 ＋ 3.0-Q 平台侧）

- 09-20 深夜用户授权 **BP-6 入库先行** 与 **BP-7 不可入库件隔离与备份**，09-21 落笔（`基本原则` 升到 1.2），`inbox` 自此分备份/归档/垃圾桶三区。
- **3.0-A（框架侧）**：按 [S-P1…S-P9 ＋ 裁定 C-1…C-9](/docs/architecture/3.0.0-final-plan) 跑完，成稿 [架构 3.0.0](/docs/architecture/3.0.0)（→ 基线文件；设计来源 [software 整合提案 v2](/docs/history/3.0-software-proposal)）。
  - `software` 变成真正同构的第三仓；`repo-lint 0.4.0` 第一次"看得见"软件仓，**六份已发布配方逐字不变即过新校验**＝旧资源零回归。
  - 引擎新增 `software-call`（八步链、幂等重放、漂移两半）；参考软件网关 `_gateway 1.0.0`；C6/C7 并发实测。
  - 发布六件、零改写已发布字节、**零指针切换**。
- **3.0-Q（qoder 平台侧）**：用户指令"重新将 qoder 完整接入 3.0.0"，按 [Q-P1…Q-P6](/docs/architecture/qoder-3.0-q) 出判据。
  - 本平台生产采纳 3.0 栈（引擎 + 契约 + scannerRelease + 平台默认 `repo-lint` 一批落地）；半切换必被 `VERSION_CONFLICT` 拒且不建 run 目录（一次真重放证实）。
  - 密封脚本环境**重建 + 重新出证**；软件矩阵从"六格全 EXPECTED 零绿"变 `PASS 3 / EXPECTED 3 / FAIL 0`，**nmap 因配方声明了 7.95 不存在的参数被拒绝冻结**，没有一处是靠声明刷绿的。
  - 能力地板 `pass 26 / declaredAbsent 1 / unverified 0`；剩的 `profile:administrator` 有意保留，不为凑零而声明。
  - 45 格矩阵 `PASS 41 / NEEDS-INPUT 1 / EXPECTED 3 / FAIL 0`；新登记 D-53…D-64 十二条。
  - **共享 `current` 仍一字未翻**。

## 2026-09-21 ｜ 3.1.0 提案（未定稿）

- 目标形状"一专业领域 = 一个专家 + 一条通用 workflow + N 个场景 skill"，含框架增量 F-1…F-5 与 P 表 T-P1…T-P9。
- <span class="pill pill--danger">提案 · 未定稿</span> 按 BP-5.1，**该文的 P 表未经用户批准不构成实施授权**，且不得向 3.0 的任何 S-P 判据追加要求（→ [3.1.0 更新方案](/docs/history/3.1.0-proposal)）。

## 2026-09-22 ｜ 读盘件

- [架构 3.0.0 文件地图](/docs/architecture/3.0.0-file-map) 按当日读盘写成：五处共享 `current.json`、六份配方 `current.json`、六平台 config 与 `capabilities.json` 逐项实读。它不新增能力申报、不改判据。
- 同日本站上线：`<workspace-root>\docs-site`，白名单 30 条，一条 `docs-conform` 复算。

## 2026-09-23 ～ 3.1.0 定稿与采纳收口

- 3.1.0 框架侧十步（T-P1–P9）跑完，同代发布五件：`wf-runner 0.10.0` / `runtime-contracts 1.4.0` / `repo-lint 0.5.1` / `architecture-ops 1.3.0` / `platform-conformance 1.4.0`；发布不等于采纳，指针当时未翻。
- 当晚采纳收口：共享 `current` 切到 0.10.0 代，codex / workbuddy / zcode / qoder / doubao 配置对齐；`dsh` 保持未接入。
- 形状变化：一专业领域 = 一个专家 + 一条通用 workflow + N 个场景 skill（security 7→1、game 12→1）。

## 2026-09-24 ～ 09-25 ～ 3.2.0 定稿（软件连接器换绑）

- 软件派发面改走共享连接器 `_connector`，不再由平台起真 CLI 子进程；平台 `capabilities` 的 `software` 段与 `gatewayConfig` 同批更新。
- 裁定记录与实施表分离：裁定写取舍，实施表写 P 步与判据。

## 2026-09-27 ～ 3.x 维护缺陷修复轮

- 共享 `current` 抬到 `wf-runner 0.12.0 / contracts 1.5.0 / repo-lint 0.6.3`；缺陷账当轮清零一批（D-45/46/65/67/75/76/83）。
- 一级目录新增 `architecture-manager`（管理台源仓，独立 git 仓）。

## 2026-09-29 ～ 09-30 ～ 架构 3.5.0 / 3.6.0（管理台全面化）

- 管理台从五面板工具扩为全面管理框架（三仓发布、Git 执行器、runs/缺陷/inbox/审计只读面板、计划中心、新平台一键接入）。
- 依赖换代：Electron 30→44.5、React 18→19.3、Vite 5→8.3；`inventory` schema v1→v2 硬切。
- 3.6.0 收口轮把治理驾驶舱与文档站纳入常态。

## 2026-10-02 ～ 10-09 ～ 管理台 0.4.x→0.8.x、专家扩充、GitHub 仓收敛

- 管理台逐版推进：接入检查提速（目标解析 + 内容摘要增量）、一键更新所有平台、原生客户端自动接入。
- 专家扩充：一次发布 28 个主责专家与上下文预算控制（8 升级 / 20 新增），旧入口保留。
- GitHub 仓收敛：私有 `ai-workflow-architecture-governance` 为维护源，公开 `ai-workflow-architecture` 为入口；管理台源码并入根仓，不再是独立远端。

## 2026-10-10 ～ 10-14 ～ 缺陷簿转绿、软件专家引导、入口技能工作区化

- 缺陷簿除厂商侧 A 簇外全部处置（closed 119 / ruled 15 / absorbed 3 / open 3），AUD-D 号段同批处置。
- `software-engineer 1.8.0` / `frontend-engineer 1.1.0` / `ui-ux-designer 1.1.0` 与三条 pipeline 发布。
- 实测 WorkBuddy 从工作区级 `.workbuddy/skills/` 加载技能生效，入口技能改为工作区化。

## 2026-10-28 ～ 10-30 ～ 接入口径裁定与 Wave 1 删除

- 接入判定统一到 11 步口径（`automatic.json` 全档 + `pipeline-era=current-criteria`）；`qoder-cn` 经图形化入驻登记为第 7 个平台目录。
- Wave 1 直接删除 **62 个内容层旧版本 / 9,550 个文件**（用户裁决不迁入 `inbox`），共享侧回读 14,941 文件。
- 共享 `current` 定在 `wf-runner 0.13.1 / contracts 1.6.0 / repo-lint 0.7.0 / architecture-ops 1.5.2 / platform-conformance 1.6.3`。

## 2026-11-04 ～ 11-05 ～ 架构 3.7.0 定稿、管理台 0.9.0、七台 11 步出证框架

- `versions/架构3.7.0.md` 成为命名基线（治理基线收编与工程化闭环），3.6.0 降为历史基线。
- 管理台 0.9.0 双包发布；收口读数改为从机器状态派生（`computeWaiting()`）。
- 七台 11 步出证框架落地：共享侧判据 + 认领台账 + `unionSha256` 平台无关并集；**本轮不宣布任何平台新达成 11/11**。

## 2026-11-07 ～ 11-08 ～ 两个 MCP 项目收口

- 平台侧小说服务层 MCP 与 VMware MCP 配方完成登记与收口；连接器 health 十项全 dispatchable。
- 未解决问题：凭据中介调用、桌面会话、burp MCP 转发如实登记为未测。

## 2026-11-11 ～ 11-13 ～ 模块化更新、0.9.1 发布、公开仓同步

- 管理台模块化更新（治理驾驶舱、审计时间线自动刷新、audit 第二替换试点、Electron 壳 opt-in 冒烟、CLI modules、发布读数版本派生）。
- 0.9.1 双包发布；公开仓经明示授权同步（导出 25,387 文件、25,386 哈希 OK、公开 v0.9.1 四资产同字节）。
- 未完成项按 U 表 / V 表登记，权威 `conform` 与推送留待用户终端。

## 2026-11-17 ～ zcode 按现行口径完全接入（11/11，current-criteria）

- journal 11/11、认证矩阵 `PASS 96 / FAIL 0`、conform 36/36 `floorReached=True`、`verification-digest ok=true`、L1 双格真跑；native 如实记 `auxiliary`。
- 本轮三处机判红源修复：密封环境备份建包与删除级还原演练、密封 manifest 去 1,386 行 listed-but-absent pyc、四个新 MCP 配方本体双面绑定。

## 2026-11-18 ～ BP-1 / BP-4 修订

- **BP-1**：仓的数量可变——允许新增共享仓，须通过四项审计并经用户明示授权；同构五项降为功能完善后的次选保障，未齐时守三条底线。
- **BP-4**：带 sha256 的交接载体降为可选，只剩「续跑版本一致性校验」一项必需；跨平台并行仲裁的三项要求撤销，已实现机制作用域声明为同一平台内。

## 2026-11-23 ～ D-179 闭合、D-180 / D-181 登记

- **D-179 闭合**：wfat `step()` 先签发后注入 `workOrderPath`，`submit()` 全量重算致回传即 `HASH_MISMATCH`；`team-group 1.0.1` 引入统一排除集。
- **D-180**（open）：已发布版本被运行时 `__pycache__` 污染致 `Engine()` 构造即 `HASH_MISMATCH`，现场已清、根因未修。
- **D-181**（open）：`agent-team 1.0.0` 的 `tool-lock` 仍锁 `team-group 1.0.0`，与 current 不一致。

## 2026-11-26 ～ BP-P表 采纳：共享侧修复与四指针抬针

- 用户采纳 BP-P表；先跑 P1–P5（裁决落地、字节码修复发布、agent-team 补丁、wfat 技能改按 `current.json` 解析），再跑补充步 P10–P13。
- 发布 `wf-runner 0.13.2`、`repo-lint 0.7.1`、`team-group 1.0.2/1.0.3`、`agent-team 1.0.1/1.0.2`；`team-group 1.0.3` 让 REVIEW 的 `blocked` 不可被放行，并让 `close()` 保留证据数组。
- 四个 `current` 指针抬到位并实测（`agent-team@1.0.2` → `team-group@1.0.3`）；缺陷簿 179 行、**open 归零**（closed 157 / ruled 13 / absorbed 3 / not-planned 6）。
- 七台 `bridge/*config.json` **未动**（仍 0.13.1 / 1.6.0 / 0.7.0），采纳按 BP-2 由各平台自己的会话执行；`doubao` / `qoder` / `qoder-cn` 三份 wfat 技能副本仍待各自会话。

## 2026-11-27 ～ 方案Q：qoder-cn客户端化

- 用户授权执行Q1–Q6；运行平台分母由7改为6，qoder-cn保留为客户端安装位，独立`bridge.json`移除。
- qoder-cn三入口插件与用户级技能统一委托qoder；新run只写`qoder/runtime/runs`，旧22个run与40个智能体原址保留。
- 管理台`PLAN_PLATFORMS`、runs ledger、onboarding与漂移判据改为6平台；历史11/11与92 PASS保留为历史证据。

## 2026-11-27 ～ wfat六专家团

- 发布`team-group 1.0.4`、六个`team-wfat-* 1.0.0`与`agent-team 1.0.3`；peer-lock扩到20位，两个共享current切换并保留checkpoint。
- 新增架构评审、大模型应用研发、技术调研、数据科学、安全审计、游戏制作六个专家团；团名与角色展示全中文，内部agent ID不变。
- 六团起停冒烟全部通过；前三团完整fast闭环父run均succeeded、closure ok，各3个专家子run succeeded。

## 2026-11-27 ～ 六台口径、六个专家团、AI 用法三件套评审

- **平台口径改为六台**：现行运行平台 = `codex` / `dsh` / `workbuddy` / `zcode` / `qoder` / `doubao`；`qoder-cn` 退出分母，声明面三处标 `retired` / `deprecated`，22 个终态 run 与 11/11、92 PASS 历史证据零迁移。
- **六个 wfat 专家团上线**：`team-group 1.0.4` + `agent-team 1.0.3`，团名中文化（架构评审 / 大模型应用研发 / 技术调研 / 数据科学 / 安全审计 / 游戏制作），六团起停与前三团闭环通过。
- **AI 用法三件套 P 表评审**：`inbox` 的 spec-first / context-pack / task-triage 三件套经联网核证，判定「改条件后批准」——context-pack 与 Context Rot / LongMemEval 证据一致；spec-first 判据避开小任务易得假阳性；task-triage 关于 cascade 的表述与 FrugalGPT 定义不符，须改为「只管人工分派」。
- **共享 current**：`wf-runner 0.13.2` / `runtime-contracts 1.6.0` / `repo-lint 0.7.1`；缺陷簿 179 行 open 0。

## 2026-11-28 P2/P4 执行：spec-first 出 1.0.1、docs-site 双档污染定位

- **结论先行**：`spec-first` 按实测证伪处补一条 gotcha 并升 1.0.1；docs-site 两档交叉构建问题定位到四处共用（`docs/`、`static/img/synced/`、`data/source-lock.json`、由 lock 条目拼出的相对路径）。
- 读数：internal 单档 PASS 11/0；两档 profile 化改造后 internal PASS、shareable 仍有 C10/C11 两红，改动已回退待续。
- `context-pack` 在 docs-site 建了真实包（INDEX/术语/2正1反/gotchas）。

## 怎么读这条时间线

同一天经常出现两个"版本事实"：一个在**发布字节**上，一个在**共享指针**上。它们由两套不同机制管理，**发布时间与切换时间不是一回事**，各平台生产钉的版又自成第三套。三者都在自动生成的目录页上分列显示，别从时间线里推断当前值。
