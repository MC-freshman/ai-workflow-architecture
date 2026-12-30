# <workspace-root> 架构现状速览（4.0.0 代际）

> 编写日期：2026-12-06。本次只做只读梳理 + 本文件，**未改动任何代码、配置、共享仓字节或指针，未做任何 git 操作**。
> 证据口径：文中带路径的为本次实读/实测；标注「文档记载」的为治理文本自述，未逐条复算；标注「未核实」的需下一阶段确认。

---

## 0. 一句话

<workspace-root> 是一套**多客户端共享的 AI 工作流架构**：专家（agent）、工作流与技能（tool）、软件配方（software）三份共享资源按语义化版本冻结并被六个运行平台只读复用；4.0.0（2026-11-30 收口）把「选版、项目状态、执行派发、门禁验收、恢复判定」收敛进统一内核 `tool/wf-kernel`，客户端只保留连接、授权与宿主会话。配套有两个消费面（Electron 管理台 `architecture-manager`、Docusaurus 文档站）与一个业务承载区 `ai软件开发`（内含**科研研究系统**与**工作流搭建/B段方案**）。

---

## 1. 模块地图

### 1.1 分层总图

```text
用户 / AI 客户端（Codex / Qoder / WorkBuddy / ZCode / DSH / Doubao …）
   │  入口技能壳：/wf（工作流） /wfa（单专家） /wfat（专家团）
   ▼
统一任务内核  tool/wf-kernel 1.0.5   ← 4.0.0 的核心
   │  选版单链 · 项目状态 · 派发 · 门禁 · 恢复 · 写策略 guard
   ├──────────────► 共享资源（只读、已发布不可改）
   │                 tool/（工作流·技能·pack·引擎·治理工具）
   │                 agent/（专家 + 精确 tool-lock）
   │                 software/（软件配方·能力快照·连接器/网关，不存本体）
   ├──────────────► 共享状态  share/projects（项目状态单一副本）
   │                          share/memory（共享记忆库）
   ▼
受授权执行  宿主模型会话 / 脚本 / MCP / _gateway 软件调用
   ▼
运行产物（归平台私有）  <平台>/runtime/runs/<runId>/{run-lock.json,state.json,events.jsonl,evidence/}

消费面（只读权威数据的呈现层，不维护第二份事实）
   architecture-manager 0.9.1（Electron 桌面管理台） + architecture-manager-mcp 3.1.0
   docs-site（Docusaurus，internal / shareable 双档）
   测试集/4.0.0（架构测试集中存放处）

业务承载区（根级真实业务，不入 git 白名单）
   ai软件开发/科研研究系统（独立 git 仓，Python + 零构建静态前端 + MCP）
   ai软件开发/工作流搭建（体验件 Node-RED/Langflow + 「工作流可视化与搭建」方案 = 用户所称 B段方案）
```

### 1.2 各模块是什么

| 模块 | 位置 | 是什么 | 关键读数（本次实测/文档） |
| --- | --- | --- | --- |
| 治理文本层 | `README.md` `AGENTS.md` `AI_ARCHITECTURE_SYSTEM_PROMPT.md` `HANDOFF.md` `agentic-workflow-master-manual.md` `invocation-adapters-spec.md` | 上位原则 BP-1~BP-7、平台接入清单、调用适配规范 | `versions/架构基本原则.md` 为上位；BP-1~BP-7 自 2026-09 起未改写 |
| 版本文档区 | `versions/` | 架构代际文档、P 表、收口报告、缺陷簿 | `架构4.0.0.md`（规划基线 94 行）、`架构4.0.0-多阶段实施方案-20261130.md`（执行口径 4500 行）、`-r2.md`（修订对照，已并入 r1）、`架构4.0.0-收敛式重构方案-20261129.md`（临时最高边界）、`缺陷状态簿.json`（189 条，open 2）、`anchor.json` |
| tool 仓 | `tool/` | 工作流定义、技能、pack、执行引擎与治理工具 | 69 个一级子目录、66 个带 `current.json`；`skills/` 2029 个技能目录、`packs/` 8 个；registry（`ai-tool-registry/v2` v20）实列 workflows 62 / skills 15 / packs 8 / contracts 1 / governance 2 / tools 1 |
| agent 仓 | `agent/` | 专家角色、提示词、主工作流、精确依赖锁 | 36 个专家目录全部带指针；registry v14 共 36 条 |
| software 仓 | `software/` | 软件配方、能力快照、schema、获取/校验/启动规则、连接器/网关 | registry v1 共 11 条，**全部 `invocable:false`**；共享件 `_connector 1.0.8` / `_gateway 1.0.5`；配方含 nmap、wireshark-cli、burp-suite、dirsearch、veracrypt、mysql-cli、vmware-workstation、architecture-manager-mcp 3.1.0、ai-novel-platform-mcp 3.2.0、xmind-mcp 1.0.1、research-workbench-mcp 1.0.3 |
| 统一内核 | `tool/wf-kernel` | 4.0.0 的核心，单入口多命令 | current **1.0.5**；`kernel.py` 1139 行 + `project_state.py` 301 行；11 个子命令 `run / verify / dispatch / advance / submitprobe / pipeline / team / status / select / guard / memory-check`；`--state-root` 默认 `<workspace-root>\share\projects`；`guard` 写策略默认拒绝 |
| 团队层 | `tool/team-group` 1.2.0 · `agent/agent-team` 1.0.4 · 根级 `team-group/` | 定义层（teams yaml）/ 执行层（`wfat_driver.py`）/ 专家层 / 入口层四层；根级 `team-group/` 是 ADR 与审计证据区，**不是共享资源** | 9 份 `teams/*.yaml` + 10 份 schemas；六个 wfat 专家团：架构评审(5 角色)、数据科学(6)、游戏制作(6)、大模型应用研发(5)、安全审计(5)、技术调研(4)，另有原始团 sw-dev(5)/research(4)/novel(4)；八阶段 INTAKE→并行→SYNTHESIS→ARCHITECT→并行→REVIEW→REPAIR(≤10 轮)→CLOSURE；明确拒绝 LangGraph/CrewAI/AutoGen 本体 |
| 运行平台 | `codex` `dsh` `workbuddy` `zcode` `qoder` `doubao` | 六个运行平台，各自隔离配置/凭据/缓存/日志/runtime | 六端 config 与 `bridge.json` 钉版一致：runner **0.13.4** / contracts **1.6.0** / scanner **0.8.1**；runtime 布局统一为 `runs / maintenance / tmp / software / logs / manager-check` |
| 委托端 | `qoder-cn`（委托 qoder）· `codebuddy`（委托 workbuddy）· `trae`（委托 doubao） | 客户端安装位，不进运行平台分母 | qoder-cn 已按 2026-11-27 方案 Q 注销独立平台注册（`bridge.json` 移除）；三者委托关系**仅由文档记载，无机器可读指针**（未核实） |
| 共享状态 | `share/projects` · `share/memory` | 跨端项目状态单一副本；共享记忆库 | projects：69 个项目 / 70 个 `state.json`；memory：`global.md` + `index.json`（`ai-shared-memory/v1`，写 kinds = rule/plan/trap/fact，`evidenceRefRequired:true`，禁凭据）+ `wiki/` `notes/` `dreaming/` |
| 管理台 | `architecture-manager` | Electron 桌面应用，架构的 GUI 消费面与接入/发布工具 | **0.9.1**；Node ≥24 + React 19 + Vite 8；`npm start` = 构建后 `electron .`（无 dev server/端口，CSP 禁远程加载）；13 视图 / 27 面板（`src/app/view-definitions.json` + `panels/` 懒加载）；IPC 声明源 `src/app/operations.json`（execute 21 / plan 44 / query 49 / command 1）；测试 `node --test`，144 个 `*.test.mjs`，末轮 661 例 / 656 pass / 0 fail / 5 skip；`dist/ release/ seed/ runtime/` 均不入 git |
| 管理台 MCP | `software/architecture-manager-mcp` | 把管理台能力经 stdio MCP 暴露给宿主 | current 3.1.0，零依赖，21 个工具，读开放、写需 plan + 一次性 confirm token |
| 文档站 | `docs-site` | 消费面，双档发布 | Docusaurus 3.10；`DOCS_PROFILE` 决定 internal / shareable；白名单 54 篇（internal 44 / public 10）；`docs-conform` 判据 C1–C11 |
| 测试集 | `测试集/4.0.0` | 架构测试集中存放处（2026-11-30 授权设立） | 13 项：L0–L3 分层（4/3/3/3）+ ADV 对抗层（修复后 **8/8 pass**）+ `repro/` 最小复现（**0/6**，未复现） |
| 科研研究系统 | `ai软件开发/科研研究系统` | 本地科研工作台：文献证据与空白发现 → 想法可行性验证 → 人工确认 → 论文写作交接 | 独立 git 仓（`MC-freshman/research-workbench`），根仓整体忽略；Python 3.10+（工作台本体仅标准库，`http.server`），依赖仅 pypdf/matplotlib；`web/` 零构建静态前端（index.html 172 行 + app.js 2600 行 + styles.css 573 行）；PyInstaller 单文件打包（`ResearchWorkbench.spec`）；`app/` 49 个 py ≈1.16 万行、`contracts/` 8 份 JSON Schema、`domain/` 4 份领域配置、`tests/` 53 个、`projects/` 9 个 `prj-*`（含 db.sqlite + reports/，被忽略） |
| 工作流搭建（B段方案） | `ai软件开发/工作流搭建` | 「体验区 + 方案区」：两个开源工具做对照 + 在管理台上做可视化查看/搭建的方案 | 体验件 Node-RED 5.0.10、Langflow 1.13.3（各自目录内安装）；`team-sw-dev-构成图.html` 静态演示；两份方案文档 + `适配建议.md`；**整目录不在 git 白名单** |

---

## 2. 关键数据流 / 调用链

### 2.1 一次 `/wf` 任务的链路（架构主干）

```text
客户端会话
  → 入口技能壳（<平台>/bridge/skills/wf/SKILL.md，按 wf-kernel/current.json 解析内核）
  → wf-kernel：选版单链（本次显式选择 → 项目已批准策略 → versions/anchor.json → 共享 current）
               依赖闭包校验 → 精确 run-lock（专家 tool-lock 优先于外层选择）
  → 项目状态：share/projects/<projectId>/state.json（--state-root，提交时校验修订，单进程原子替换）
  → 派发：wf-runner 0.13.4（各端 config 钉版）→ 阶段动作（提示词 / 脚本 / software-call / MCP）
  → 产物：<平台>/runtime/runs/<runId>/{run-lock.json, state.json, events.jsonl,
           evidence/<STAGE>/<n>/output.json}；写操作经 guard 策略（默认拒绝）
  → 团队场景：kernel team（fanout 多分支 + peer 子代理 + BRANCH_NOT_SUCCEEDED 守卫）
```

要点：**run 私有产物只写本平台目录；被声明为项目状态的内容走 `share/projects` 单一副本**；跨端续跑靠「续跑版本一致性校验（不一致即拒，不静默换版）」，交接载体 `handoff-bundle/v1` 为可选。

### 2.2 管理台读数据的链路（消费面）

```text
Electron main → IPC（src/app/operations.json 声明）
  → src/domains/*  → 直接读盘（不调 wf-kernel CLI、不读 share/projects）
       runs 侧：<平台>/runtime/runs/<runId>/{run-lock.json,state.json,events.jsonl}
                evidence/<STAGE>/<n>/output.json（realpath 越界防护 + 2MB 上限）
       定义侧：tool/team-group/versions/<v>/teams/*.yaml 与 workflow YAML（yaml 直解）
                版本取 <repo>/<id>/current.json
       审计侧：三仓 registry.json
  → src/renderer/panels/*（React，懒加载）

典型交互：点 run → api.listRunLedger → api.getRunGraph（runs:graph）
          → 点节点 api.readRunArtifact（runs:artifact）
```

管理台**有写入能力**（`runs:start` 经平台钉版 wf-runner 执行单个 script stage、`transaction:apply`、onboarding 全流水线），但 2026-12 新增的 run 图与构成图面板**纯只读**。

### 2.3 科研研究系统链路

```text
topic → stage1（arXiv 采集 → PDF 解析 → LLM 主张抽取，引文逐字回核
                → 覆盖矩阵与空白 → reports/stage1-*.md|json）
      → 人工确认点 1（gap approved）
      → stage2（候选 → 多源最近邻查重/撞题 → 独立红队 → provisional CCF
                → 最小实验设计 →（显式授权才）受限执行 → proceed/revise/augment/stop）
      → 人工确认点 2（实验 not-run 时 proceed 一律 409）
      → handoff 包 + 论文大纲
旁路：mcp_server.py（stdio，4 个工具，只发任务/收结果/报状态，不调模型、不持凭据）
      replay_reports.py（历史报告只读回填，不调模型、不改实体）
```

与架构的接线：`software/research-workbench-mcp` 1.0.3（声明式配方，**不带本体字节**，安装位 `${platformRuntime}/software/research-workbench-mcp`）→ doubao 网关 bodies 指向 `doubao/runtime/software/research-workbench-mcp/mcp_server.py` → `_gateway 1.0.5` 的 mcp-stdio 长驻会话（此前 dispatch 报 `TRANSPORT_UNREACHABLE`，已闭合）；真实宿主联调在 Trae。项目状态 `share/projects/p-research-system/state.json` 存在。

### 2.4 工作流搭建（B段方案）链路

```text
方案文档（判据来源）
  → 管理台新增只读通道：runs:graph / runs:artifact / definitions:list / definitions:graph
  → 视图模型：ai-run-graph/v1（run 图）、ai-definition-graph/v1（定义/构成图）
  → 面板：src/renderer/panels/run-graph.jsx（React Flow + dagre）
           src/renderer/panels/team-graph.jsx（构成图：角色→agent、编排图、并行组框、门禁菱形、修复环、预算）
  → 管理台新增「构成」视图
```

---

## 3. 4.0.0：变更、进度、未完成

### 3.1 这一代改了什么（相对 3.x）

4.0.0 的问题陈述：3.x 六个客户端各自装配完整运行平台，同一事实存在多个可编辑来源，任务与证据绑定客户端。4.0.0 把选版、项目状态、执行与恢复收敛为一个内核，**客户端只保留连接、授权与宿主会话**；「统一」指职责、协议与权威来源统一，不指单进程/单模型/单客户端。

主线（按实施方案 P1–P22 归纳）：

| 主线 | 实质内容 |
| --- | --- |
| 统一内核 | 选版 → 项目状态 → 交接 → 派发 → 门禁收敛到 `kernel.py` 单入口；`guard` 写策略默认拒绝；`verify` 独立复算、篡改即拒 |
| 团队工作流 | `team-group` 1.1.0→1.2.0；内核 `team` 支持 fanout + peer + `BRANCH_NOT_SUCCEEDED` 守卫；9/9 团队端到端 |
| 项目状态共享 | `share/projects` 单一副本，63 个存量项目迁移，跨端双写同 rev |
| 共享记忆库 | `share/memory` 七组件布局 + `memory-check` 一致性校验 |
| 测试集 | `测试集/4.0.0` L0–L3 + ADV 对抗层 + repro 最小复现 |
| 原生面委托 | 统一入口模板覆盖八端；qoder-cn / trae 不再各自维护 runtime |
| 消费面同源（P20） | CLI/conform、文档站、静态引用、管理台 GUI 四层读同一格事实 |
| 发布链 | `wf-kernel 1.0.0→1.0.5`、`wf-runner 0.13.4`、`repo-lint 0.8.1`、`_gateway 1.0.4→1.0.5` |

不变项（硬边界）：三仓骨架与已发布字节只读；六端分母不变；档位口径（未写=草稿 / 过图 / 交稿）不变；数据与授权边界不放宽；不做跨机调度与在途 run 热迁移。

### 3.2 进度

- **P1–P22 全部闭合**；`versions/架构4.0.0-多阶段实施方案-20261130.md` §14 最终判定 **6 成立 + 1 部分成立 + 0 未成立**（本人已实读该节）：
  - 成立：P1–P22 闭合、六端+委托端各自真实证据、唯一权威来源、退出与回滚、观察移交维护期、发布可读回。
  - **部分成立**：条 3「四项目标同口径」——人工步骤/可信度/阻断能力交付成立、易理解按步骤成立，**耗时与 token 口径如实未达**。
- P20 四层闭合（GUI 层有截图证据：runner 0.13.4 正在使用）。
- 八端委托冒烟 8/8；9/9 团队端到端；公开镜像已更新（`b8acab48..01692d9d`，1815 文件）。

### 3.3 未完成 / 开放项

| 项 | 状态 |
| --- | --- |
| §14 条 3 耗时与 token | **未测**（判据要求前后对照读数，缺 token 遥测即标未测） |
| P21 旧路径退役 | **前提不成立**：`anchor.json` / `bridge.json` 仍被管理台、治理漂移检查、引擎信任校验读取，判定「不该退」 |
| `repo-lint 0.8.1` definition-mismatch | 剩 3 条**已发布字节**不一致（0.8.1 / 0.13.4 各一条 + 0.7.1 历史一条），按「已发布只读」不原地修 |
| 缺陷簿 open | **2 条**：D-193（complete-peer 空 gates 被 `REQUIRED_GATE_MISSING` 拒）、D-194（`close()` 的 peerRuns 漏非 fanout peer），均在 `team-group 1.2.0` 驱动面。簿内合计 189 条：closed 165 / ruled 13 / absorbed 3 / not-planned 6 |
| 维护期余项 | 内核 review_gate/repair 全实现、registry `tools` 键的引擎级消费等（文档记载） |

### 3.4 12 月以来的新动作

- **12-02**：P-project-state + P-share-memory 落地（M1–M4）；ADV 对抗层查出 D-187~D-192，由 `wf-kernel 1.0.5` 闭合（ADV 2/8 → **8/8**，repro **0/6** 未复现）。
- **12-03**：`ai软件开发` 经授权登记为根级真实业务承载区（BP-1 四项审计通过，不入 git 白名单）；六端 config `projectWriteRoots` 与内核 guard policy 写权限接线（guard 冒烟 DENIED→ALLOWED）。
- **12-05**：`_gateway 1.0.5` mcp-stdio 长驻 MCP 会话；`research-workbench-mcp` 1.0.1/1.0.3（versionCall + doubao body 登记）。
- **12-06**：管理台「工作流可视化与搭建」段 D（P-D1..P-D3）完成入库，末轮 661 用例 0 红。

---

## 4. B段方案（工作流可视化与搭建）定位与内容

### 4.1 名称澄清（重要）

盘上**不存在「B段」这个字面叫法**（全仓 grep 仅命中小说写作技能里的无关用法）。`ai软件开发/工作流搭建` 的方案内部分段是：

| 段 | 内容 | 状态 |
| --- | --- | --- |
| **段 A · 执行视图** | 一次 run 的阶段链与状态（run 流程图面板） | **已完成并保留**（P1–P4，commits `613ac77a`/`9ec595db`/`53fb63aa`/`324d0b9f`，末轮 652 用例 0 红） |
| **段 D · 定义视图** | 一个 agent-team / workflow 由什么构成（角色→agent 绑定、编排图、并行组、门禁、修复环、预算） | **已完成并入库**（P-D1..P-D3，commits `a9881674`/`de9a09e5`/`7614c3a6`，2026-12-06 用户批准，末轮 661 用例 0 红；实测约 3.5h vs 预估 7h） |
| **段 B · 定义编辑** | 画布改团队/工作流定义 | **P 表已成、未批准**（P-B1..P-B6 约 14h） |

若「B段方案」指整块「工作流可视化与搭建」，则它是上面三段的合称；若特指段 B，则是三层里唯一未落地的一层。**两种理解都指向同一批文档**：`方案-工作流可视化与搭建-20261205.md`（主方案）+ `方案-数据契约与判据-20261205.md`（契约附录）+ `适配建议.md`（上一轮三选项取舍）。

### 4.2 定位

- 目标：在**现有管理台（0.9.1）**上做「可视化查看 + 可视化搭建」，**不接入 <workspace-root> 生产配置**（删掉该目录即完成清理）。
- 结论前提：管理台缺的不是数据（`runs:detail` 已返回阶段与事件），是**图渲染**；补一条只读通道 + 一个图面板即可，**不改任何既有契约形状**。
- 体验件（Node-RED / Langflow）只作对照，方案明确**不接它们作运行时**（CSP 禁远程加载，且它们不读本架构 YAML）。
- 明确「不做」清单（5 条）：不做双向同步、不在图上执行 run、不接 Node-RED/Langflow、不改 `runtime-contracts` 加 `stageId`、不做跨平台共享视图服务。

### 4.3 技术路线与数据契约

- 路线：自建。P2 首次引入 `@xyflow/react ^13.0.3` + `dagre`；段 D **直解共享仓 YAML**（不用编译产物，因编译产物只覆盖 3/9 团队）。
- 输入只读四个文件：`run-lock.json` / `state.json` / `events.jsonl` / `evidence/<STAGE>/<n>/output.json`；**字段陷阱**：`requiredGates`（声明）与 `state.completed[].gates`（实际）不可混用——这正是 P3「gate split inspector」做的事。
- 视图模型 `ai-run-graph/v1`：`graphSha256`、`nodes[]{id,action,dependsOn,status,statusSource,attempts,requiredGates,gateRecords,artifacts}`、`edges`、`events`、`diagnostics{eventChain,corruptLines,danglingDependsOn,stageStatusInferred}`；`lockStatus` 四值 `ok|missing|corrupt|unknown-schema`。
- 五态映射 + 三条硬规则：推断必须可见、**不允许全 pending**、不猜门禁结论。
- 已知结构限制：`events.jsonl` **无 `stageId`**，只能按区间映射（方案选「不映射」选项甲，加字段属另案），失败/跳过态标 `statusSource:'inferred'`。
- 定义视图 `ai-definition-graph/v1`（`agentVersionScope` 恒为 `current-pointer`）；段 B 编辑契约 v3：草稿以 `baseYaml` 为底**合并**而非从零生成（`team.schema.json` 是 `additionalProperties:false` + required 六项，从零生成必然丢字段），`unknownKeys` 非空即阻断，往返测试逐字段比对。
- 读取安全：`readRunArtifact` 的 `stageId` 正则 `^[A-Z][A-Z0-9_]{1,31}$`、realpath 包含校验、>2MB 只回元数据。

### 4.4 已落地 vs 未落地

- 已落地（管理台内）：通道 `runs:graph` / `runs:artifact` / `definitions:list` / `definitions:graph`；`src/domains/runs/run-graph.mjs`(172 行)、`run-artifact.mjs`(56)、`src/domains/resources/definition-graph.mjs`(261)、`panels/run-graph.jsx`(162)、`panels/team-graph.jsx`(183)、`panels/definition-view.mjs`(110)；runs 视图挂 run 图、新增「构成」视图挂构成图；P-D3 把自由输入改为 `definitions:list` 驱动的下拉（9 团队 / 53 当前指针 workflow）。
- 未落地：**段 B 全部六步**。授权分层：P-B1..P-B4 只改管理台与 tmp，可按常规授权执行；**P-B5（切换 `current.json` / `publish_team.py` 写共享仓）必须当次授权**，属红线动作（已发布只读 + 成对切换 + 入库先行）。
- 文档状态提醒：该目录**不在 git 白名单**，方案文档本身未入库。

---

## 5. 当前痛点（架构级，非单条 bug）

1. **跨平台仲裁缺失（明写的代价）**：BP-4 已把「跨平台资源仲裁 / 中立状态层 / 并行一等能力」撤销为非必需；同一项目副本被两个客户端同时开工**不会被任何机制发现或阻止，两边会互相覆盖**。可恢复边界也只承诺**单进程提交事务**。
2. **文件数与体积是成本主项**：工作区约 36.9 GB；实测 6.4 万文件生成清单 4 分 04 秒、纯删除 4.8 万文件 17 分 31 秒（「删除比读取贵 5–20 倍」），因此全量恢复演练不适合当常规判据。旧版本只能归档不删：136 个非 current 版本 / 7,625 文件 / 85.7 MB + 86 份旧文档。
3. **效率收益无证据**：完整任务墙钟相对 3.x 无差异、token 未测——这正是 §14 条 3 只能「部分成立」的原因，也是 4.0.0 四项目标里唯一没拿到读数的一项。
4. **「已发布字节只读」把修复变成新项目**：definition-mismatch 3 条、P21 退役对象改造，都被迫转为独立项目而非一个 P 步；任何契约加字段（如给事件加 `stageId`）都要牵动 contracts 升版 + 引擎改 + 全平台重新出证。
5. **治理文本与盘面漂移（本次复核发现多处）**：
   - `README.md` §0 组件表仍写 wf-kernel 1.0.2 / team-group 1.1.1 / _gateway 1.0.4，盘上为 **1.0.5 / 1.2.0 / 1.0.5**；
   - `AGENTS.md` 2026-12-02 段写 wf-kernel 1.0.4 / _gateway 1.0.4，并写「P22 发布未执行」「缺陷 open=0」，而缺陷簿现有 D-193/D-194 两条 open；
   - 各端 `bridge/platform.md` 顶部「2026-10-30 读盘钉版 0.13.1/1.6.0/0.7.0」与 config 现行 0.13.4/1.6.0/0.8.1 不符；
   - 三仓 README 的资源数（27 Workflows / 13 Agents / 九个配方）是旧读数，盘上为 62 workflows / 36 agents / 11 配方；
   - `team-group/check-wfat-health.py` 的 `TEAM_GROUP` 常量硬编码 `versions/1.0.0`，与 current 1.2.0 脱节。
6. **事件流缺 `stageId`**：图上阶段归属只能推断，失败/跳过态带 `statusSource:'inferred'`；并行分支在事件流里分不开。
7. **管理台的计数基线是硬编码契约**：模块/面板/通道/导出面计数改动须同批同步 8 个测试文件与 4 个生成物，改造 UI 时是隐性成本。
8. **科研研究系统的开放项**：发现召回四条路径均 0/8（按判据封盘）；D-A1-01 仍 open（search-v2 候选离题、供应商 contentFilter 未结构化）；CCF 目录为 seed、评估一律 provisional；执行器**非安全沙箱**；MCP 仅 4 个工具（cancel/touch/list 未进 MVP）；真实宿主长连接/并发/额度上限未实测。
9. **业务承载区与新文档不入 git**：`ai软件开发` 与本报告所在 `docs/` 都被根 `.gitignore` 的白名单式默认排除（`.gitignore:8` 的 `/*`）挡住——要入库需另行授权改白名单。

---

## 6. 事实核对记录（本次亲自复核的项）

| 复核项 | 结论 |
| --- | --- |
| `versions/架构4.0.0-多阶段实施方案-20261130.md` §14 | 实读：**6 成立 + 1 部分成立 + 0 未成立**，条 3 未达项为耗时与 token |
| 「B段」字面是否存在 | 全仓 grep：**不存在**；实际分段为 段A / 段D / 段B（见 §4.1） |
| 段 D 是否真的已入库 | `git log` 实读：`a9881674`(P-D1) / `de9a09e5`(P-D2) / `7614c3a6`(P-D3) 均在 HEAD 之前；README 与方案 §235 均记 661 用例 0 红 |
| `README.md` §0 组件版本表 | 实读：写 1.0.2 / 1.1.1 / 1.0.4，**落后于盘面** |
| `docs/` 是否存在、是否可入库 | 原先不存在（本次创建）；`git check-ignore` 判定**会被忽略**，未做任何 git 操作 |
| 缺陷簿 open 计数 | 189 条，open 2（D-193 / D-194），与 `AGENTS.md`「open=0」不一致 |

---

## 7. 供下一阶段使用的落点清单（仅事实，不含设计）

**UI 改造（管理台 + 科研系统 → 深色聊天式 IDE 风格）相关落点**

- 管理台：Electron + React 19 + Vite 8；视图由 `src/app/view-definitions.json` 声明（13 视图），面板在 `src/renderer/panels/`（27 个，`panel-loaders.mjs` 懒加载）；IPC 声明源 `src/app/operations.json`；无 dev server/端口，**CSP 禁远程加载**（意味着字体/图标/主题资源须本地化）；`npm run conform` 是五段门禁（lint/preload/runtime-drift/governance-drift/tests）；`npm run package:win` 出 nsis + portable。
- 科研系统：`web/` 是零构建静态前端（index.html 172 行 + app.js 2600 行 + styles.css 573 行），由 `app/server.py` 静态托管；界面与可读性改造 P 表（2026-12-04）已完成第一轮 4 步 + 第二轮 R1–R7（124 tests），未做项含 facet 重排、contracts schema、P5 预登记链、CLI 执行方式改造、旧 dist exe 未重打包。
- 两端共同约束：管理台与科研系统**都是只读消费面 / 独立业务面**，不维护第二份权威数据。

**与各 harness（Codex / Claude Code / Qoder / Cursor 等）互补整合相关既有机制**

- 入口技能壳：`/wf` `/wfa` `/wfat`（15 份 SKILL.md，按 `wf-kernel/current.json` 解析内核）；workbuddy 与 zcode 的技能副本中未检出 `wf-kernel` 字样（**未核实**）。
- MCP 面：`software/architecture-manager-mcp` 3.1.0（21 工具，读开放、写需 plan + confirm token）、`research-workbench-mcp` 1.0.3、`xmind-mcp` 1.0.1、`ai-novel-platform-mcp` 3.2.0；`_gateway 1.0.5` 提供 mcp-stdio 长驻会话；`_connector 1.0.8`。
- 接入面：六端 `bridge.json` + `bridge/*-config.json`（钉 runner/contracts/scanner，`projectWriteRoots` 已含 `<workspace-root>\ai软件开发`）；`bridge/platform.md` 为平台章；委托端 qoder-cn / codebuddy / trae 无 `bridge.json` 与 `runtime/`。
- 写权限：内核 `guard` 策略（默认拒绝，`--policy` 指向 policy.json）；`--state-root` 共享项目状态；`memory-check` 记忆库只读校验。
- 4.0.0 明写不做：跨机调度、在途 run 热迁移、常驻模型总控。

---

## 8. 未核实 / 待下一阶段确认

1. codebuddy / trae / qoder-cn 的委托关系无机器可读指针，仅文档记载。
2. workbuddy 与 zcode 的 wf/wfa/wfat 技能副本是否走 wf-kernel（其余五端 15 份均检出）。
3. `versions/更新日志.md` 与 `AGENTS.md`、`README.md` 三处对「P22 发布是否执行」「缺陷 open 是否为 0」口径不一致，以哪份为准需裁定。
4. 科研研究系统与 B 段方案之间是否有耦合：管理台 src 内未检出科研相关命中，方案文档亦未提及（当前判断为**无耦合**）。
5. 4.0.0 §14 条 3 的耗时/token 采集是否已有部分产物（`evidence/timing.json` / `tokens.json` 之类）未逐端核查。
