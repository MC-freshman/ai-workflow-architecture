# AI Workflow Architecture

统一内核 + 三个带版本锁的共享仓 + 多客户端接入的个人 AI 工作流架构。

把散落在多个 AI 客户端里的工作流、专家与软件配方，收进 `tool / agent / software` 三个版本冻结的共享仓；由一个统一内核统一负责任务的**选版、项目状态、派发与记忆**；多个客户端接入同一套资源，共享同一份项目状态。

## 架构全貌（4.0.0 · 统一内核与项目中心）

| 层 | 内容 | 入口 |
|---|---|---|
| 统一内核 | 选版 → 项目状态 → 交接 → 派发 → 门禁 → fanout/peer 编排 → `status` / `memory-check` | [tool/wf-kernel](tool/wf-kernel/versions/1.0.5/README.md) |
| 工作流与团队 | 领域 pipeline（软件、研究、小说、游戏、可视化等）+ 9 个专家团（sw-dev / novel / research / 架构评审 / 技术调研 / 大模型应用 / 数据科学 / 安全审计 / 游戏制作） | [tool](tool/README.md) |
| 专家 | 28 位现行主责专家 + 7 个兼容旧入口；`agent-team` 维护 peer-lock 精确版本名册 | [agent](agent/README.md) |
| 软件配方 | manifest / 能力快照 / 配方 / 自检 / 说明书；本体由各端按配方自行安装 | [software](software/README.md) |
| 项目状态 | 跨端单一副本：owners 自助名册 + 乐观并发 + 原子提交；run 各端自落、状态全端共享 | `share/projects`（工作区形态） |
| 共享记忆 | global 仪表盘 + wiki + notes + index；写入必须带 `evidence_ref`，定期对照 run 证据校正 | `share/memory`（工作区形态） |
| 守卫与账本 | 三仓静态扫描（repo-lint）、分层测试集（L0–L3 + ADV 对抗层）、缺陷状态簿 | [测试集](测试集/README.md) · [缺陷状态簿](versions/缺陷状态簿.json) |

**版本语义**：一切资源按 `<id>/current.json` 指针 + `versions/<语义化版本>/` 目录发布，逐版本 `SHA256SUMS` 密封；已发布版本只读，新版本一律新建目录再切指针。任务在 prepare 时把选版结果与依赖闭包精确锁进 `run-lock`，续跑时版本不一致会被拒绝而不是静默换版。

**治理规则**：上位原则 [架构基本原则](versions/架构基本原则.md)（BP-1 ~ BP-7：三仓骨架、平台对等、验收最小量、跨项目语义、分步实施、入库先行、隔离备份）；现行代际的执行口径见 [架构 4.0.0 执行方案](versions/架构4.0.0-多阶段实施方案-20261130.md)（P1–P22 已闭合）。

## 快速上手

### 方式 A：管理台（免开发环境）

1. 到 [Releases](https://github.com/MC-freshman/ai-workflow-architecture/releases) 下载 v0.9.1 portable 版 exe（免安装双击即用；安装版内置三仓 seed，适合新空工作区）。
2. 启动后点右上角「选择工作区」，选中你的架构工作区目录。
3. 等扫描完成后按各面板提示操作——所有写入都会先弹出**计划预览**，确认后才落盘，写入后回读校验并留哈希审计，可回滚。

界面默认暗色主题，右上角可切换亮色。

### 方式 B：直接使用共享仓资源

```bash
git clone https://github.com/MC-freshman/ai-workflow-architecture.git my-ai-workspace
cd my-ai-workspace
sha256sum -c REPOSITORY-SHA256SUMS
```

然后按需取用：工作流与团队看 [tool](tool/README.md)，专家与版本名册看 [agent](agent/README.md)，软件配方看 [software](software/README.md)；每个资源的现行版本在其 `current.json`，历史版本在 `versions/` 下原样保留。

### 方式 C：统一内核（命令行）

内核为纯 Python 单文件 + 项目状态模块，面向本仓的工作区形态；在自己的工作区复用时按 `manifest.json` 的依赖说明接线后即可使用：

```bash
python tool/wf-kernel/versions/1.0.5/kernel.py select --end <端>                 # 选版结果与依赖闭包
python tool/wf-kernel/versions/1.0.5/kernel.py status --project <项目id>        # 有效版本/当前步骤/阻塞原因/恢复选项
python tool/wf-kernel/versions/1.0.5/kernel.py team --project <项目id> --team team-sw-dev \
       --objective "<目标>" --outputs-dir <父阶段产物> --child-outputs-dir <子阶段产物>   # 专家团编排
python tool/wf-kernel/versions/1.0.5/kernel.py memory-check --memory-root <共享记忆库>  # 记忆库一致性校验
```

### 自检（测试集）

架构自带分层自检：L0 只读基线 / L1 内核协议 / L2 项目状态 / L3 团队图，外加一层**对抗测试**（负例、越界、损坏输入——fail 即发现缺陷，并配有逐缺陷最小复现脚本）：

```bash
python 测试集/4.0.0/run_all.py --layer L0 --apply      # L0–L3 逐层跑
python 测试集/4.0.0/run_all.py --layer ADV --apply     # 对抗层
python 测试集/4.0.0/gap_check.py --all                 # 治理差距复判
python 测试集/4.0.0/repro/repro_all.py                 # 缺陷最小复现（退出 0 = 缺陷仍在）
```

详见 [测试集 README](测试集/README.md)。脚本只读或只写本机临时区，不碰共享仓与平台配置。

## 共享治理工具现行指针

`wf-runner 0.13.4` · `runtime-contracts 1.6.0` · `repo-lint 0.8.1` · `wf-kernel 1.0.5` · `team-group 1.2.0` · `agent-team 1.0.4` · `architecture-ops 1.5.2` · `platform-conformance 1.6.3`；software 侧 `_connector 1.0.8` · `_gateway 1.0.4`。

源码发布不等于平台接入完成；各接入端的能力判据与采纳读数以该端自己的记录为准。

## 管理台

源码见 [architecture-manager](architecture-manager/README.md)（**0.9.1**）：对工作区只读盘点、计划预览、确认执行、回读校验、增量认证与单格批处理。源码门禁 `npm run conform`（lint → preload → runtime-drift → governance-drift → tests）。开发要求 Node >= 24；现成 EXE 在 [Releases](https://github.com/MC-freshman/ai-workflow-architecture/releases)，运行不要求开发环境。文档站源码见 [docs-site](docs-site/)。

```bash
git clone --branch v0.9.1 https://github.com/MC-freshman/ai-workflow-architecture.git my-ai-workspace
cd my-ai-workspace && sha256sum -c REPOSITORY-SHA256SUMS
```

## 边界与许可

公开内容仅为治理文本、三仓资源、接入面文档、测试集与管理台/文档站源码；凭据、各端运行时目录、软件安装本体、环境、缓存与本地备份不进入公开树，私有 Git 历史不导入。非冻结治理文本中的本机路径在导出时替换为占位符；既有公开冻结版本的导出差异登记在 [PUBLIC-RELEASE-PROVENANCE.json](PUBLIC-RELEASE-PROVENANCE.json)。来源与导出边界详见 [PUBLICATION-BOUNDARY.md](PUBLICATION-BOUNDARY.md)、[EXPORT-MANIFEST.json](EXPORT-MANIFEST.json) 与 [GITHUB-REPOSITORIES.md](GITHUB-REPOSITORIES.md)；1.0.0 独立参考快照见 [历史参考](versions/reference-1.0.0/README.md)（保留 Apache-2.0 与原始 NOTICE）。

既有 MIT / CC-BY-4.0 声明继续适用于原导出内容；第三方资源各自 LICENSE/NOTICE 优先。管理台原独立仓未声明单独许可证，合并不另授许可。
