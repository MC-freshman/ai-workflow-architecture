# 榫卯（Sunmao）· AI Workflow Architecture

**把一套工作流、专家和软件配方用在多个 AI 客户端里。** 在 WorkBuddy 发起一项数据核对，换到 CodeBuddy 或 Antigravity 后，用原项目和运行号就能接着做。每一步用了哪些资源、通过了哪些检查、交付物在哪里，都可以回查。

> **2027-01-01 新增**：首启「一键初始化默认本地平台」（内置 `src/runtime/starter-shell/` 标准壳，默认 `unverified`、不强制 WSL 或软件绑定）、客户端「注册 + 领壳」零 Token 向导（含 **`codebuddy`** / **`antigravity`** 等预设与自动发现）、多端体检矩阵与架构全景 / T3 编排拓扑可视化。

[使用与更新手册](docs/环境环-使用与更新手册.md)　·　[第一次接入](#第一次接入)　·　[接入验收](#接入验收)　·　[架构管理台](architecture-manager/)　·　[客户端映射](config/client-map.json)　·　[贡献指南](CONTRIBUTING.md)　·　[安全策略](SECURITY.md)　·　[变更日志](CHANGELOG.md)

![三个入口经环境桥和统一内核交给运行器，按需读取三仓，分别记录共享进度和平台证据](docs/architecture-call-path.svg)

## 选一个入口

| 你想做什么 | 从技能菜单选择 | 选中后输入的示例 |
| --- | --- | --- |
| 已经知道要跑哪套流程 | **工作流** `/wf` | `game-scope-check 对一个单机命令行 TODO 工具做最小范围核查，执行 EXECUTE 与 SELFCHECK。` |
| 知道该找谁，让专家决定步骤 | **专家** `/wfa` | `data-analyst 只读统计 config/client-map.json，按平台列出客户端并检查重复项。` |
| 需要分工、汇总和复核 | **团队** `/wfat` | `team-research 比对给定的两份材料，委派专家核实差异，给出来源和结论。` |

Codex Desktop 从技能菜单选 `$wf`、`$wfa` 或 `$wfat`。Qoder 两端选各自 AI Workflow Hub 插件中的命令。豆包使用 [CLI 操作步骤](docs/环境环-使用与更新手册.md#3-运行接续与验收)。团队示例需要附上材料，并在平台上启用专家委派。

**第一次试用，推荐 `wfa`。** 在已接入的客户端里选中技能，再发送下列内容。每次新任务换一个项目编号。

```text
data-analyst 项目 demo-mapping-01，使用 balanced。
只读核对 config/client-map.json，按运行平台分组列出客户端，计算总数并检查重复项。
完成 INTAKE、WORK、REPORT。返回项目编号、运行号、项目修订、两道门禁结果和最终报告。
如有阻塞，保留错误原文，沿用同一运行号排查。
```

按本仓当前映射，预期得到 **6 个运行平台、10 个客户端、0 个重复客户端**（含 `antigravity`，委托 `codex`）。拿到运行号说明任务已建立。要确认完成，还需核对 `succeeded`、两道门禁和最后的报告。换客户端时先查原项目，确认运行号和锁相同后再领取下一步。

## 第一次接入

1. **选工作区。** 使用包含 `AGENTS.md`、`config/` 和三仓的工作区根目录。自行准备厂商客户端、模型账号、Python（3.9+，建议 3.10+）和任务需要的软件。源码与本机运行环境分开维护。
2. **首启一键初始化（推荐）。** 在管理台打开「平台与接入」，点击首启横幅或执行下列无头 CLI（默认 dry-run，加 `--apply` 才写入；可用 `--home <隔离目录>` 测试以避免改动本机主目录），自动建立本地母平台 `local` 并为勾中的客户端（如 `codebuddy`）领取标准壳：
   ```powershell
   Set-Location -LiteralPath .\architecture-manager
   npm ci
   node src/cli.mjs bootstrap-detect --root ..
   node src/cli.mjs bootstrap-local --root .. --clients codebuddy --home <isolated-home> --apply
   ```
3. **打开管理台 / 增量接入新客户端。** 运行 `npm start`，在「平台与接入」的「＋ 接入新客户端」向导中为现有平台一键注册并领取壳，或在「多端体检矩阵」同步过期入口。按 [逐端操作手册](docs/环境环-使用与更新手册.md) 核对入口来源、更新、回退和环境重建。
4. **试跑并接续。** 执行上面的只读示例。接续已有任务时提供原项目编号、运行号和最后的项目修订。同一步骤由一个客户端领取。

## 三仓怎样一起工作

| 共享目录 | 解决的问题 | 示例 |
| --- | --- | --- |
| [tool/](tool/) | 任务分几步，每步需要什么输入、脚本和检查 | [game-scope-check](tool/game-scope-check/) 执行范围核查与自检 |
| [agent/](agent/) | 谁负责，允许调用哪些流程和技能 | [data-analyst](agent/data-analyst/) 的 [依赖锁](agent/data-analyst/tool-lock.json) 指定主流程与技能 |
| [software/](software/) | 需要外部软件时，怎样准备、校验和调用 | 配方描述接口和前提，实际程序和许可证留在所属平台 |

三个入口都通过 [环境桥](tool/environment-bridge/) 调用 [统一内核](tool/wf-kernel/)。`wf` 直接选工作流，`wfa` 按专家的 `tool-lock` 选取依赖，`wfat` 由团队流程依照 [peer-lock](agent/agent-team/peer-lock.json) 委派专家，核验独立子运行和交接结果。只有流程声明相应依赖时，才需要调用外部软件。

[运行器](tool/wf-runner/) 将资源身份锁定为 `id + sha256`，按阶段验收输出。项目进度保存在 `share/projects/<项目编号>/state.json`，同组客户端可以据此接续。运行证据、环境和日志由所属平台保存。账号、凭据和权限各自管理。查询详情使用 `summary` 和 `status --verify-handoff`。

## 接入验收

下表记录 2026-12-20 在维护工作区的验证范围。新装工作区需要独立完成接入与实测。

| 运行平台 | 客户端 | 已核验的入口与接续 |
| --- | --- | --- |
| `workbuddy` | WorkBuddy、CodeBuddy | 两端均已原生加载三命令，验证 WorkBuddy → CodeBuddy |
| `doubao` | 豆包 CLI、Trae | 豆包走 CLI 三模式，Trae 原生三命令，验证豆包 → Trae |
| `qoder` | Qoder、Qoder CN | 两端分别加载插件三命令，验证 Qoder → Qoder CN |
| `codex` | Codex Desktop、Antigravity | Codex 三项原生技能；Antigravity（委托 `codex`）已完成新会话 `/wfa data-analyst` 实测并标为 `verified` |
| `zcode` | ZCode | 三项原生技能 |
| `dsh` | DSH | 候选端，尚未验证原生入口 |

**7 个原生客户端 × 3 条命令，加上豆包 CLI 的 3 种模式，共 24 条目标运行成功。** 三组接续按同一运行号、单次派发、连续修订和最终摘要核验。接续验证覆盖协议与项目记录，未独立观察所有桌面切换动作。团队验证覆盖真实专家子运行与交接，部分使用受控材料。Codex 团队子任务的审计脚本在本端离线执行，子任务沙箱执行与外部研究质量均未纳入结论。

<details>
<summary>查看实施步骤与验收依据</summary>

| 阶段 | 验收内容 |
| --- | --- |
| P0、P1 | 固定现状和边界，将六个平台、九个客户端登记到一份 [映射表](config/client-map.json) |
| P2 | 验证身份匹配、错误拒绝、派发来源与项目记录 |
| P3a、P3 | 先核对 WorkBuddy 与 CodeBuddy 的独立来源，再核对七个入口的生成结果、安装回执和同名遮挡 |
| P4 | 管理台按平台分组，分别预览各客户端，不混用同步计划 |
| P5 | 校验旧入口的退役备份与回退点，保留有效工作区入口 |
| P6 | 复核 126 个阶段输出、48 道目标门禁、48 份带锚摘要、11 条专家子运行、16 份团队交接和 3 组接续 |

原始运行号、业务输出、会话和本机安装记录留在验收环境。复验方法见 [操作手册](docs/环境环-使用与更新手册.md)。

</details>

## 维护资料

日常操作见 [环境环使用与更新手册](docs/环境环-使用与更新手册.md)，工作区规则见 [AGENTS.md](AGENTS.md)，文档索引见 [docs/doc-registry.json](docs/doc-registry.json)。本仓为公开白名单快照，由私有维护仓导出，不包含私有 Git 历史、凭据、各端 runtime 与本地备份。

## 版本、资源与校验

- **共享资源已扁平化（2026-12-13/14）**：资源直接位于 `tool/<id>/`、`agent/<id>/`、`software/<id>/`；`versions/<版本>/` 与 `current.json` 指针对资源已全部退出。三仓各自的 `registry.json` 是唯一解析表，条目带 `id` / `path` / `sha256` / `state`，`sha256` 取资源根 `SHA256SUMS` 的哈希。
- **资源身份 = `id` + `sha256`**：已发布字节不可原地覆盖；改版 = 新字节 + 新内容哈希 + 重封 `SHA256SUMS`（release = commit + tag）。任务在准备阶段把选中的资源与依赖闭包锁进 `run-lock.json`，续跑时版本不一致会被拒绝。
- **当前资源根清单（2026-12-20）**：`wf-kernel` 1.3.0、`wf-runner` 0.16.1、`runtime-contracts` 1.8.0、`repo-lint` 0.11.0、`team-group` 1.2.1；环境环 `environment-bridge` / `environment-renderer` / `environment-probe` 均为 0.1.0；管理台源码 `architecture-manager/package.json` 为 0.9.2。公开 Releases 中的安装包为历史发行（最新为 0.9.1），与当前源码的功能范围可能不同；当前源码从 `architecture-manager/` 运行。
- **校验导出树**：在支持 `sha256sum` 的环境运行 `sha256sum -c REPOSITORY-SHA256SUMS`；它覆盖本仓除自身以外的导出文件。

### 仓库目录

| 目录 | 内容 |
|---|---|
| `tool/` | 工作流、技能、能力包、治理工具 |
| `agent/` | 专家与精确依赖锁 |
| `software/` | 软件配方与能力快照（不含软件本体） |
| `config/` | 客户端到运行平台的映射（`config/client-map.json`） |
| `docs/`、`docs-site/` | 使用手册、架构说明与文档站源码 |
| `architecture-manager/` | 架构管理台源码 |
| `测试集/`、`versions/` | 分层自检脚本、缺陷状态簿与架构版本说明 |
| `codex/` `dsh/` `workbuddy/` `zcode/` `qoder/` `doubao/` | 各运行平台的接入文档与配置模板（平台运行记录不导出） |

### 统一入口的只读示例

```bash
python tool/wf-kernel/kernel.py select --end <运行平台>
python tool/wf-kernel/kernel.py run-status --run-id <run-id> --end <运行平台> --client <客户端> --verify-handoff
python tool/environment-bridge/bridge.py summary
```

各子命令的参数以 `python tool/wf-kernel/kernel.py --help` 为准。

## 边界与许可

公开内容仅为治理文本、三仓资源、接入面文档、测试集与管理台/文档站源码；凭据、各端运行时目录、软件安装本体、环境、缓存与本地备份不进入公开树，私有 Git 历史不导入。非冻结治理文本中的本机路径在导出时替换为占位符；既有公开冻结版本的导出差异登记在 [PUBLIC-RELEASE-PROVENANCE.json](PUBLIC-RELEASE-PROVENANCE.json)。来源与导出边界详见 [PUBLICATION-BOUNDARY.md](PUBLICATION-BOUNDARY.md)、[EXPORT-MANIFEST.json](EXPORT-MANIFEST.json) 与 [GITHUB-REPOSITORIES.md](GITHUB-REPOSITORIES.md)；1.0.0 独立参考快照见 [历史参考](versions/reference-1.0.0/README.md)。

公开架构内容保留已有 MIT（代码）/ CC-BY-4.0（文档与定义）声明，各第三方目录的 LICENSE / NOTICE / SOURCE 优先；管理台源码尚无单独新增开源许可，公开托管不自动授予一切再分发权，具体按仓库 LICENSE 的范围处理。