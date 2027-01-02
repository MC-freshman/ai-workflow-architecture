# 榫卯（Sunmao）· AI Workflow Architecture

**把一套工作流、专家和软件配方，用在多个 AI 客户端里。** 榫卯（Sunmao）1.0.4 提供一个干净的起点：引擎源码与工作区实例彻底分离，默认只有一个本地平台 `local`，自带可立即试跑的最小演示三件套，其余客户端与更多资源按需接入。

- 入口技能：`/wf`（工作流）、`/wfa`（专家）、`/wfat`（专家团）
- 管理台：`architecture-manager/`（Electron + React，Windows 桌面「榫卯（Sunmao）架构管理台」）
- 文档：[环境环使用与更新手册](docs/环境环-使用与更新手册.md) · [接入工具更新规范](docs/接入工具更新规范.md) · [专家团质量门与接力规范](docs/专家团质量门与接力规范.md) · [文档索引](docs/doc-registry.json)
- 社区：[贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [行为准则](CODE_OF_CONDUCT.md) · [变更日志](CHANGELOG.md) · [许可](LICENSE)

![三个入口经环境桥和统一内核交给运行器，按需读取三仓，分别记录共享进度和平台证据](docs/architecture-call-path.svg)

## 这个仓库里有什么

这是一个**精简的公开 starter 导出**：只保留产品核心、最小演示和可校验的运行时壳，不包含作者的私有平台目录、历史版本文档、大型市场技能集或个人测试脚本。

| 目录 | 内容 |
| --- | --- |
| `local/` | 预置的本地平台壳：`local/bridge.json`、`local/bridge/runner-config.json`、`local/bridge/capabilities.json`、`local/skills/{wf,wfa,wfat}/SKILL.md` |
| `config/client-map.json` | 默认仅登记 `local` → `local`（`runnable` / `active`） |
| `tool/` | 引擎与运行所需核心包（`wf-kernel`、`wf-runner`、`runtime-contracts`、`repo-lint`、`harness-adapters`、`environment-bridge` 等）及演示 `game-scope-check`、`team-research` |
| `agent/` | 演示专家 `data-analyst`（自包含主流程与技能） |
| `software/` | 软件通道参考件 `_connector`、`_gateway` 与 `architecture-manager-mcp` |
| `architecture-manager/` | 桌面管理台完整源码、脚本与测试 |
| `docs/` | 三份现行规范/手册、`最高原则.md`、调用路径图与精简 `doc-registry.json` |
| `tool/harness-adapters/hosts/` | 仅 `local.json`；其余作者宿主描述符合集移到只读参考目录 `tool/harness-adapters/presets/` |
| `.github/` | Issue / PR 模板、CODEOWNERS、Dependabot、CI 与 CodeQL 工作流（外部 Action 固定 commit SHA） |
| 根目录 | `AGENTS.md`、`README.md`、`CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`CHANGELOG.md`、`LICENSE`、`LICENSE-DOCS`、`PUBLICATION-BOUNDARY.md`、`EXPORT-MANIFEST.json`、`REPOSITORY-SHA256SUMS` |

### 三个最小演示

| 入口 | 演示 ID | 说明 |
| --- | --- | --- |
| `/wf` | `game-scope-check` | 单阶段范围核查 + 自检流程，演示工作流派发与门禁 |
| `/wfa` | `data-analyst` | 自包含专家（核心提示、主流程与技能），演示专家模式 |
| `/wfat` | `team-research` | 自包含科研团队（内嵌 8 位专家成员），演示团队委派 |

## 快速开始（3 步）

### 零账号 CLI 快速开始（3 条命令）

无需模型账号，也无需先执行 `npm ci`；在仓库根目录运行以下三条离线只读命令即可核对最小闭环与封条完整性：

**PowerShell**
```powershell
python -B tool/harness-adapters/projector.py validate
python -B tool/environment-bridge/bridge.py summary
node architecture-manager/scripts/check-portability.mjs --root . --strict-seals --json
```

**POSIX（bash / zsh）**
```bash
PYTHONUTF8=1 python -B tool/harness-adapters/projector.py validate
PYTHONUTF8=1 python -B tool/environment-bridge/bridge.py summary
node architecture-manager/scripts/check-portability.mjs --root . --strict-seals --json
```

如需桌面图形界面或接入更多客户端，再按下面 3 步继续：

1. **安装桌面管理台。** 从 GitHub Releases 下载并运行 `Sunmao-1.0.4-setup-x64.exe`（或便携版 `Sunmao-1.0.4-portable-x64.exe`），也可直接用源码启动：
   ```powershell
   Set-Location -LiteralPath .\architecture-manager
   npm ci
   npm start
   ```
2. **选择本仓库作为工作区并初始化。** 首次打开会提示一键初始化默认本地平台 `local`（写入 `config/client-map.json`、`local/bridge/*` 与 `local/skills/*`）。无头方式等价命令同样需要先在 `architecture-manager` 执行 `npm ci`（默认只预览，加 `--apply` 才写入；测试时用隔离目录 `--home`，且若环境里已全局设置了 `AI_ROOT` 会优先指向该目录）：
   ```powershell
   node architecture-manager/src/cli.mjs bootstrap-detect --root .
   node architecture-manager/src/cli.mjs bootstrap-local --root . --clients local --home <isolated-home> --apply --json
   ```
3. **试跑演示并查看结果。** 在已接入客户端中调用 `/wf game-scope-check`、`/wfa data-analyst` 或 `/wfat team-research`；或直接查看环境桥摘要与校验：
   ```powershell
   python -B tool/harness-adapters/projector.py validate
   python -B tool/environment-bridge/bridge.py summary
   node architecture-manager/src/cli.mjs doctor --root . --json
   ```

## 接入更多客户端

- 在管理台「平台与接入」里选择预设（如 `codebuddy`、`antigravity`、`cursor`、`windsurf` 等），一键注册到现有平台并领取三个入口技能；或使用 CLI：
  ```powershell
  node architecture-manager/src/cli.mjs client-presets --json
  node architecture-manager/src/cli.mjs onboard-client --root . --preset codebuddy --platform local --home <isolated-home> --retire-shadows --sync-existing --apply --json
  ```
- `onboard-client` 默认只预览，`--apply` 才写入；会先备份并仅在显式确认后退役用户级同名遮蔽技能。
- 每次变更适配器源或宿主描述符后，重新生成标准壳并复验：
  ```powershell
  node architecture-manager/scripts/generate-starter-shell.mjs --root .
  node architecture-manager/scripts/generate-starter-shell.mjs --check --root .
  node architecture-manager/scripts/check-portability.mjs --root . --strict-seals --json
  ```

## 获取更多工作流与专家

本仓只内置上述三个演示。更多工作流、专家与软件配方请按需从以下公开仓获取并接入：

- 工作流资源：<https://github.com/MC-freshman/ai-workflow-tool>
- 专家资源：<https://github.com/MC-freshman/ai-workflow-agent>

接入时遵循三仓一致的结构：资源放在 `tool/<id>/` 或 `agent/<id>/`，自带 `manifest.json` 与 `SHA256SUMS`，并在对应 `registry.json` 中登记 `id`、`path`、`sha256`（取 `SHA256SUMS` 哈希前 12 位）与 `state`。详见 [接入工具更新规范](docs/接入工具更新规范.md)。

## 校验与完整性

- **只读入口校验**：`python -B tool/harness-adapters/projector.py validate` 应返回 `ok: true`，活跃壳行（`local` 与管理台 `architecture-manager`）全部 `in-sync`。
- **sealed 包完整性**：`node architecture-manager/scripts/check-portability.mjs --root . --strict-seals --json` 检查所有活跃 `SHA256SUMS`、`starter-shell` 漂移、硬编码本机路径与 OSS 根文件。
- **整仓摘要**：在支持 `sha256sum` 的环境运行 `sha256sum -c REPOSITORY-SHA256SUMS`。
- 修改被 `SHA256SUMS` 覆盖的文件时，必须同步重新封条（LF 行尾）并更新对应登记表的 12 位哈希。

## 边界与许可

本仓是由私有治理源按 `starter` 配置导出的干净公开树：不含私有 Git 历史、作者私有平台目录、历史版本文档、市场技能全量库、个人测试脚本或运行产物；详见 [PUBLICATION-BOUNDARY.md](PUBLICATION-BOUNDARY.md) 与 [EXPORT-MANIFEST.json](EXPORT-MANIFEST.json)。许可：代码（含 `architecture-manager/`）采用纯 `MIT` 许可，见 [LICENSE](LICENSE)；文档、工作流/专家/软件定义与治理规范采用 `CC-BY-4.0`，见 [LICENSE-DOCS](LICENSE-DOCS)；各第三方资源内部自带的 `LICENSE` / `NOTICE` 与来源许可优先。Issue / PR 模板、CODEOWNERS、Dependabot 与 CI / CodeQL 工作流位于 [`.github/`](.github/)。
