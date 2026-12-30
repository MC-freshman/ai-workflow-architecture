# AI Workflow Architecture · 多客户端 AI 工作区

**把一套工作流、专家和软件配方用在多个 AI 客户端里。** 在 WorkBuddy 发起一项数据核对，换到 CodeBuddy 后用原项目和运行号就能接着做；每一步用了哪些资源、通过了哪些检查、交付物在哪里，都可以回查。

[架构怎么工作](#架构怎么工作)　·　[怎么使用](#怎么使用)　·　[目录说明](#目录说明)　·　[边界与许可](#边界与许可)

![三个入口经环境桥和统一内核交给运行器，按需读取三仓，分别记录共享进度和平台证据](docs/architecture-call-path.svg)

## 这套架构解决什么问题

- 多个 AI 客户端各自维护同名的专家、技能和工作流，内容容易分叉。
- 说不清一次任务到底用了哪个专家、哪套流程、哪些技能、哪份字节。
- 任务需要按阶段处理输入、产出文件、自检、调用脚本或软件，并在中断后继续。
- 更新资源后，希望新任务采用新版，进行中的任务继续使用原来锁定的内容。
- 希望用图形界面完成配置、接入和更新，出错时能看到卡点和回滚点。

它不靠模型“记住流程”。工作流、专家职责、检查、资源身份和运行记录都落成可校验的文件与命令：AI 客户端负责推理并完成获准的动作，内核负责选资源、锁内容、分阶段推进和验收，平台负责保存自己的环境与证据。

## 架构怎么工作

### 一张图看懂调用链

```text
你在 AI 客户端里选中入口并填写任务
        │
        ▼
客户端里的 /wf、/wfa 或 /wfat 入口（由 harness-adapters 按客户端渲染）
        │
        ▼
所属平台的环境桥 tool/environment-bridge/bridge.py
        │  识别运行平台与客户端身份
        ▼
统一内核 tool/wf-kernel/kernel.py
        │  读管理表与资源根 → 校验内容指纹 → 写 run-lock.json
        ▼
运行器 tool/wf-runner
        │  返回本阶段动作（模型输出 / 脚本 / 委派）
        ▼
客户端执行获准的动作，提交结果
        │  内核按阶段契约与门禁验收
        ▼
成功 / 失败 / 等待输入 / 阻塞
        ├──→ 共享项目状态：share/projects/<项目编号>/state.json
        └──→ 本平台运行记录：<平台>/runtime/runs/<run-id>/
```

### 三个不同的东西

| 概念 | 是什么 | 在本仓里的落点 |
| --- | --- | --- |
| **运行平台** | 执行环境、软件和运行记录的边界；同一平台可以承载多个客户端 | `codex`、`workbuddy`、`doubao`、`qoder`、`zcode`、`dsh`；各有自己的平台目录与 `runtime/` |
| **客户端** | 你操作的 AI 应用：界面、登录和入口 | WorkBuddy、CodeBuddy（委托 workbuddy）；豆包、Trae（委托 doubao）；Qoder、Qoder CN（委托 qoder）；Codex；ZCode；DSH。全部登记在 [`config/client-map.json`](config/client-map.json) |
| **管理台** | 维护这套工作区的桌面应用 | [`architecture-manager/`](architecture-manager/)：资源盘点、平台接入、入口同步、更新、运行面板、Git 与备份 |

共享架构、管理台应用和 AI 客户端是三个不同的东西：架构规定资源怎样组织与执行，管理台维护工作区，客户端里的模型完成它获准执行的任务。客户端与运行平台的对应关系只以 [`config/client-map.json`](config/client-map.json) 为准。

### 三仓与四张管理表

三个共享目录各有分工：

| 共享目录 | 放什么 | 怎样使用 | 不放什么 |
| --- | --- | --- | --- |
| [`tool/`](tool/) | 工作流定义、提示词与脚本、输入输出 schema、技能、能力包，以及执行引擎和治理工具 | 工作流规定阶段、动作与门禁；技能提供可复用方法；引擎负责解析、派发与验收 | 模型账号、软件安装包、虚拟环境、日志和业务结果 |
| [`agent/`](agent/) | 独立专家：角色、提示词、策略、主 `workflow/` 与 `skills/`、依赖锁 | 选中专家后按专家根内的流程和技能逐步执行 | 个人会话、登录态、缓存与平台私有工作区 |
| [`software/`](software/) | 软件配方、能力快照、接口 schema、获取/校验/调用规则，以及连接器与网关定义 | 由所属平台准备实际软件，验证后按声明的接口（CLI / MCP / HTTP 等）调用 | 第三方可执行文件、数据库、许可证密钥和真实用户数据 |

三个资源目录各有一张管理表（[`tool/registry.json`](tool/registry.json)、[`agent/registry.json`](agent/registry.json)、[`software/registry.json`](software/registry.json)）。专家团单独登记在第四张表 [`tool/team-group/registry.json`](tool/team-group/registry.json)，每支团队位于自己根 `tool/team-<id>/`，根内自带 `agents/`。

几个关键规则：

- **成员身份 = `id`（名字）；内容指纹 = `sha256(SHA256SUMS)`。** 每次运行按所选资源的 `SHA256SUMS` 哈希锁定字节；`manifest.version` 只是可选的展示标签，不参与选物和校验。
- **默认自包含。** 专家使用自己根内的 `workflow/` 与 `skills/`，团队使用自己根内的 `agents/`，工作流直接位于 `tool/<id>/`。不再有 `versions/<版本>/` 目录和 `current.json` 指针。
- **跨仓临时引用走旁路声明。** 确需引用其他仓资源时，在专家的 `tool-lock.json` 或团队的 `peer-lock.json` 中登记并配合管理表条目；在途运行仍使用自己的原锁。
- **已发布字节不可原地覆盖；接入物可以原地更新。** 引擎与契约这类架构本体按发布管理；团队、专家、技能、独立工作流等接入物用更新器原地改写并重封 `SHA256SUMS`，详见[接入工具更新规范](docs/接入工具更新规范.md)。

### 三个入口：`/wf`、`/wfa`、`/wfat`

| 入口 | 什么时候用 | 选资源的方式 |
| --- | --- | --- |
| **工作流** `/wf <workflow-id> [任务]` | 已经知道要跑哪套流程 | 从 `tool/` 直接选工作流 |
| **专家** `/wfa <专家\|场景> [任务]` | 知道该找谁，让专家决定步骤 | 从 `agent/` 选独立专家，服从专家根内的流程与技能 |
| **团队** `/wfat <团队\|场景> "任务"` | 需要分工、汇总和复核 | 从 `team-group` 管理表解析 `tool/team-<id>/`，按 `peer-lock.json` 委派内嵌专家，并核验每个独立子运行与交接 |

入口名称随客户端不同：Codex Desktop 从技能菜单选 `$wf`、`$wfa`、`$wfat`；Qoder 两端从各自 AI Workflow Hub 插件选择；其余客户端使用本仓库技能目录里的同名入口。入口文件由 [`tool/harness-adapters/`](tool/harness-adapters/) 按客户端渲染与校验，管理台的「适配源同步」负责安装、预览和回退。

底层入口固定为两个：

- [`tool/environment-bridge/bridge.py`](tool/environment-bridge/)：环境桥。负责平台与客户端身份、派发、续步、摘要和入口同步（`summary`、`dispatch`、`status`、`next`、`submit`、`execute`、`delegate`、`upgrade-check`、`upgrade-apply` 等）。
- [`tool/wf-kernel/kernel.py`](tool/wf-kernel/)：统一内核。负责选资源、锁定内容、生成与推进运行、写策略守卫（`guard`）、项目状态、交接摘要和运行跟踪；子命令与参数以 `--help` 为准。

### 一次运行怎样推进

1. **选资源并锁字节。** 内核按入口类型读取对应管理表与资源根，校验 `SHA256SUMS`，把本次采用的资源（`kind` / `id` / `sha256`）写入 `<平台>/runtime/runs/<run-id>/run-lock.json`。这时只是“准备完成（`prepared`）”，不代表成功。
2. **领取当前步骤。** 客户端通过 `next` 领取内核返回的阶段与动作。提示词阶段由模型按输出契约产出后 `submit`；脚本阶段先 `execute` 再核对真实退出码与结果后提交；团队委派走 `delegate`，产生独立的子运行。
3. **门禁验收。** 每个阶段提交后由内核和门禁检查输入输出、脚本证据、交接载体与摘要；未通过的不能进入下一阶段。成功终态可再用 `status --verify-handoff` 复核交接、全部门禁、输出和两次带锚摘要。
4. **两条记录分开落盘。**
   - **共享项目状态**：`share/projects/<项目编号>/state.json`，记录项目修订、运行号、阶段进度与派发锁，供同平台客户端接续；
   - **平台运行证据**：`<平台>/runtime/runs/<run-id>/`，保存运行锁、阶段输出、检查记录与环境信息。其他平台不能直接读取这里的目录。
5. **终态与接续。** 运行以 `succeeded`、失败、取消或等待输入结束。接续已有任务时提供项目编号、运行号与最后的项目修订，接收端先核对摘要、运行号和锁一致，再领取下一步；同一步骤只由一个客户端领取。

档位：不写时默认 **`balanced`**；显式写 `fast` 为草稿；写「交稿」（`full`）才执行完整交付检查并冻结。入口不手写技能、专家或版本，一切以起 run 时的解析结果为准。

### 隔离、权限与安全边界

- **平台隔离。** 各平台的配置、凭据、缓存、日志与运行输出只写在自己的 `<平台>/` 目录；不读别的平台 `runtime/`，不互相复制运行时。
- **共享侧只读。** 运行过程不改 `tool/`、`agent/`、`software/` 中的已发布字节；仓内任何写入先经过 `kernel.py guard --path <路径> --policy <策略>`，只在返回 `ALLOWED` 的范围内执行。
- **凭据不进仓。** 模型账号、API Key、登录态、许可证由各平台自己的凭据设施保存；软件本体与安装目录不进 `software/`，那里只放配方、能力快照和接口声明。
- **诚实证据。** `prepared` 不算完成；模型口头复述不算调用；调用检查通过不能代替当前客户端的真实工具回执；缺能力就返回结构化错误码并记为待补。
- **测试隔离。** 验收或测试项目必须成对指定 `--state-root` 与 `--runs-root`，放在属主端 `<平台>/runtime/tmp/<slice>/` 的隔离子目录下，不能指向生产 `share/projects` 或系统临时目录。

## 怎么使用

### 准备条件

- 一个包含 `AGENTS.md`、`config/` 以及 `tool/`、`agent/`、`software/` 的工作区根目录；
- 厂商 AI 客户端与模型账号（自行准备）；
- Python（用于运行环境桥、内核与运行器；建议 `PYTHONUTF8=1` 并用 `python -B` 避免生成字节码）；
- 任务需要的软件本体与许可证；
- 要打开管理台时：Windows + Node.js 24 或更高版本 + npm。

### 第一次接入

1. **选工作区。** 用本仓作为工作区根目录，或者把所用源码放在包含上述目录的位置。源码与本机运行环境分开维护；新工作区没有作者已接入的平台是正常的。
2. **打开管理台。** 在仓根执行下面的命令，选择工作区；先等只读扫描完成，在「资源」里确认三个共享仓可见。在「平台与接入」里为实际客户端选择或创建平台 ID，核对本机解释器、权限、依赖与环境。

   ```powershell
   Set-Location -LiteralPath .\architecture-manager
   npm ci
   npm start
   ```

3. **安装客户端入口。** 在「适配源同步」里按运行平台找到客户端，先看同步计划（落点、变更文件、风险、回退点），只对获准的客户端应用；在客户端重载或新开会话，核对入口真实可见。逐端操作和回退方法见[使用与更新手册](docs/环境环-使用与更新手册.md)。
4. **试跑并接续。** 用下面的只读示例走一遍，再按「接续」说明换客户端试一次。

### 选一个入口开始

| 你想做什么 | 从技能菜单选择 | 选中后输入的示例 |
| --- | --- | --- |
| 已经知道要跑哪套流程 | **工作流** `/wf` | `game-scope-check 对一个单机命令行 TODO 工具做最小范围核查，执行 EXECUTE 与 SELFCHECK。` |
| 知道该找谁，让专家决定步骤 | **专家** `/wfa` | `data-analyst 只读统计 config/client-map.json，按平台列出客户端并检查重复项。` |
| 需要分工、汇总和复核 | **团队** `/wfat` | `team-research 比对给定的两份材料，委派专家核实差异，给出来源和结论。` |

**第一次试用推荐 `wfa`。** 在已接入的客户端里选中技能，再发送下面这段；每次新任务换一个项目编号：

```text
data-analyst 项目 demo-mapping-01，使用 balanced。
只读核对 config/client-map.json，按运行平台分组列出客户端，计算总数并检查重复项。
完成 INTAKE、WORK、REPORT。返回项目编号、运行号、项目修订、两道门禁结果和最终报告。
如有阻塞，保留错误原文，沿用同一运行号排查。
```

按本仓映射，预期得到 **6 个运行平台、9 个客户端、0 个重复客户端**。拿到运行号说明任务已建立；要确认完成，还需核对 `succeeded`、门禁结果和最终报告。服务端对项目状态、资源和脚本的写入由内核控制，模型不用、也不应手工改 `state.json` 或运行锁。

### 接续已有任务

- 同平台换客户端（WorkBuddy → CodeBuddy、豆包 → Trae、Qoder → Qoder CN）：只换客户端身份，保留原运行平台、项目编号、运行号与派发锁；接收端先读摘要和状态，确认记录连续再续步，不要重复派发。
- 跨平台接手：需要同时校验交接载体与两端版本，不静默换版。
- 查看进度用 `summary`、`status` 和共享的 `state.json`；不要在任务运行中直接读另一个平台的 `runtime/`。

### 命令行只读示例

在仓根执行（Windows PowerShell 先设 `$env:PYTHONUTF8='1'`）：

```bash
python -B tool/wf-kernel/kernel.py select --end <运行平台>
python -B tool/wf-kernel/kernel.py run-status --run-id <run-id> --end <运行平台> --client <客户端> --verify-handoff
python -B tool/environment-bridge/bridge.py summary
```

- `select` 查看某平台解析出的资源与内容指纹；`run-status` 查询一次运行并在成功终态复核交接；`summary` 输出项目、平台、入口与环境四段摘要。
- 完整子命令与参数以 `python -B tool/wf-kernel/kernel.py --help` 和各子命令 `--help` 为准；带写入的动词（`dispatch`、`next`、`submit`、`execute`、`delegate` 等）会写项目和本端运行区，按实际授权执行。

### 管理台能做什么

| 功能 | 作用 |
| --- | --- |
| 资源 | 盘点三仓与团队、查看清单与校验、预览资源变更 |
| 平台与接入 | 创建平台、核对解释器/权限/依赖/环境、查看本机接入卡点、一键更新已有平台 |
| 适配源同步 | 为每个客户端预览并应用 `/wf` `/wfa` `/wfat` 入口，保留回执、影子路径与回退槽 |
| 运行 | 查看台账、运行面板、停止与恢复；区分台账操作与危险写操作 |
| 文档、计划与审计 | 浏览治理文档、计划和检查结果 |
| Git 与备份 | 核对治理与可入库配置、扫描后正常推送；平台环境与本体另作备份并核对恢复 |

管理台是维护工具，不代替厂商客户端的登录、授权与工具确认；完整说明见 [`architecture-manager/README.md`](architecture-manager/README.md)。

### 更新与维护

先分清改的是哪一层，三者互不替代：

| 要更新什么 | 走哪条路径 | 生效方式 |
| --- | --- | --- |
| 客户端入口（`/wf` `/wfa` `/wfat` 壳） | 管理台「适配源同步」，或 `bridge.py upgrade-check --shell <客户端>` → `upgrade-apply` | 按客户端逐个预览、应用，重载客户端后生效 |
| 团队 / 独立专家 / 技能 / 工作流 | `tool/team-group/update_team.py`、`tool/agent-group/update_agent.py`、`tool/skill-group/update_skill.py`（支持 `--dry-run`） | 原地改目标资源根并重封 `SHA256SUMS`、刷新管理表审计摘要；不改其他资源，在途运行保留原锁 |
| 平台组件、密封解释器、项目快照 | 管理台按平台检查漂移与重建；`kernel.py env` / `env-upgrade` / `env-rollback` 管理项目快照 | 平台内生效，新运行重新锁定；旧运行不跟着漂移 |

规则细节见[接入工具更新规范](docs/接入工具更新规范.md)与[使用与更新手册](docs/环境环-使用与更新手册.md)。

### 校验导出树

本仓包含完整导出文件清单 `REPOSITORY-SHA256SUMS`（覆盖除自身外的所有导出文件）。在支持 `sha256sum` 的环境执行：

```bash
sha256sum -c REPOSITORY-SHA256SUMS
```

资源自身的 `SHA256SUMS` 由内核在选资源时核对；导出时脱敏改写过的文本文件，其逐文件清单以本仓导出树为准。

### 常见卡点

| 现象 | 先看什么，怎样处理 |
| --- | --- |
| 扫描看不到平台 | 新工作区没有个人平台；先到「平台与接入」创建并接线，确认选中了真正的工作区根目录 |
| 命令行检查通过，但 AI 说找不到工具 | 当前客户端还没加载入口映射；重载项目或新开会话，从该客户端取得真实工具返回再判断 |
| `stale-upstream` / 入口调用失败 | 到「适配源同步」生成计划并应用同步，开新会话重试 |
| `CAPABILITY_UNAVAILABLE` | 缺少本轮所需的环境、适配器或 profile；按报告补接，不能用模型口述代替执行 |
| `VERSION_CONFLICT` | 引擎/契约/扫描器或依赖锁不配对；按目标配对更新，保留在途运行的原锁 |
| `CONTEXT_BUDGET_EXCEEDED` | 核对真实上下文窗口与任务范围；选更窄档位、分阶段或压缩输入，不要关预算检查 |
| 软件显示未验证 | 核对真实本体、版本与哈希、能力快照、接口与权限；不能靠改状态字段变绿 |
| `HASH_MISMATCH` | 共享已发布内容、脚本环境或依赖锁变了；保留旧运行与锁，按错误原文核对是重建环境还是另建新项目 |

更多错误码与恢复步骤见[使用与更新手册](docs/环境环-使用与更新手册.md)。

## 目录说明

| 目录 | 内容 |
| --- | --- |
| `tool/` | 工作流、技能、能力包、治理工具、统一内核、运行器、环境桥、契约与入口渲染器 |
| `agent/` | 独立专家及其根内流程、技能和依赖锁 |
| `software/` | 软件配方、能力快照、接口 schema、连接器与网关 |
| `config/` | 客户端到运行平台的映射（[`client-map.json`](config/client-map.json)） |
| `docs/`、`docs-site/` | 使用手册、架构与治理文档、文档站源码 |
| `architecture-manager/` | 架构管理台源码（Windows 桌面应用） |
| `codex/` `dsh/` `workbuddy/` `zcode/` `qoder/` `qoder-cn/` `doubao/` | 各运行平台的接入文档、桥配置模板与平台章；平台运行记录不导出 |
| `versions/`、`测试集/` | 架构原则、历史基线、缺陷状态簿与分层自检脚本 |
| `share/projects/` | 运行后在工作区生成的共享项目状态；不随本仓分发 |

文档入口：

- [使用与更新手册](docs/环境环-使用与更新手册.md)：按客户端查入口、任务参数、接续与验收、入口更新和排错。
- [工作区规则 AGENTS.md](AGENTS.md)：进入工作区时的启动规则与边界。
- [文档索引 docs/doc-registry.json](docs/doc-registry.json)：已登记文档的 id、路径、状态与哈希。
- [接入工具更新规范](docs/接入工具更新规范.md)：团队、专家、技能与工作流的原地更新和第三方零改动接入。
- [专家团质量门与接力规范](docs/专家团质量门与接力规范.md)：团队交接卡、子运行与门禁口径。
- [调用适配规范](invocation-adapters-spec.md)：入口、适配器与调用协议。
- [架构管理台说明](architecture-manager/README.md)：管理台的使用与开发。

## 边界与许可

本仓是由私有维护仓导出的公开白名单快照，不包含私有 Git 历史、凭据、各端 `runtime/`、本地备份和软件安装本体。导出时非冻结治理文本里的本机路径会替换为占位符（如 `<workspace-root>`、`<local-user-path>`、`<local-tool-body-path>`）；历史公开冻结版本保留原有字节，差异登记在 [PUBLIC-RELEASE-PROVENANCE.json](PUBLIC-RELEASE-PROVENANCE.json)。导出范围、排除项与再生成方法见 [PUBLICATION-BOUNDARY.md](PUBLICATION-BOUNDARY.md)、[EXPORT-MANIFEST.json](EXPORT-MANIFEST.json) 与 [GITHUB-REPOSITORIES.md](GITHUB-REPOSITORIES.md)。

公开架构内容保留已有 MIT（代码）/ CC-BY-4.0（文档与定义）声明，各第三方目录的 LICENSE / NOTICE / SOURCE 优先；管理台源码尚无单独新增开源许可，公开托管不自动授予一切再分发权，具体按仓库 LICENSE 的范围处理。