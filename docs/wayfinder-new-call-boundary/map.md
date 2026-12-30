# <workspace-root> 新调用边界 — Wayfinder 地图

GitHub tracker: https://github.com/MC-freshman/ai-call-boundary-map/issues/1

Label: wayfinder:map
Tracker: local-markdown（本图落在 `docs/wayfinder-new-call-boundary/`；`docs/` 为 git 白名单内的方案区）

## Destination

一组已裁定、可落地的接口清单：任何调用方（六端、委托端、管理台/MCP）以同一调用信封（暂名 `ai-call/v1`）进入 wf 引擎，选版、锁、项目状态、派发与证据在同一契约下闭合；入口壳只是该契约的渲染物，不再各自携带宿主路径或平台默认值。

## Notes

**任务性质**：只做决策，不做实现。Wayfinder 默认不产交付物；任何实现须另立 P 表并经用户授权（BP-5）。本轮不写共享仓、不切 `current`、不改平台生产配置。

**事实基线（开图时已实读）**：
- `docs/architecture-overview-4.0.0.md`（2026-12-06 现状速览）
- `versions/P-project-state-共享项目状态方案-20261202.md`
- `versions/架构4.0.0.md`、`AGENTS.md`、`HANDOFF.md`
- `tool/wf-kernel/versions/1.0.5/`、`tool/wf-runner/current.json`、各端 `bridge/*config*.json`、`agent/*/versions/*/tool-lock.json`

**开图读数（2026-12-10）**：
- `wf-kernel 1.0.5`、`wf-runner 0.13.4`、`runtime-contracts 1.6.0`、`repo-lint 0.8.1`；六端 `bridge`/config 已对齐这一代。
- 项目状态单一副本在 `<workspace-root>\share\projects`；共享记忆在 `<workspace-root>\share\memory`。
- 入口壳盘上实测 **28 份**（架构速览记 15 份；研究票逐文件核对后为 28），存在三代协议：G1 直调 `wf-runner`（管理台模板、workbuddy / `.workbuddy` 副本），G2 走 `wf-kernel`（codex / dsh / `.zcode` / doubao / qoder / qoder-cn 副本），G3 是 `.zcode/skills/workflow-hub`（仍钉 runner 0.6.0）。

**已观察到的边界事实（研究票负责逐条取证，不在本段下结论）**：
1. G2 入口壳把内核解释器硬编码为 `<workspace-root>\workbuddy\runtime\manager-environments\4c30aa9c-…\host\Scripts\python.exe`，而六端 config 各自声明了 `interpreters['.py']`（codex `bridge.json` 的 `runner.python`、qoder `qoder-config.json` 的 `interpreters` 等）。实测只有 workbuddy 自己与这个硬编码一致，另五端不一致；同一调用面存在两个宿主来源。
2. `kernel.py 1.0.5` 顶部硬编码 `RUNNER = …\wf-runner\versions\0.13.4` 与 `WORK = …\workbuddy\runtime\tmp\4.0.0-kernel`；CLI 的 `--end`、`--runs-root`、`--target-version` 缺省值均指向 workbuddy（`--target-version` 仍为 `1.0.4`）。`ENDS` 表在导入期读取六端 config：任一 config 缺失或损坏会拖垮所有子命令，包括 `guard` 与 `memory-check`。
3. 软件仓 registry 全部 `invocable:false`；软件调用面经 `_connector` / `_gateway` 与 MCP 配方，不是统一调用信封的一员。3.0-R2 已登记方向是连接器/MCP，而非平台起真 CLI 子进程。盘上 `_connector current 1.0.8`，六端 `softwareGateway` 仍钉 `1.0.7`。
4. `tool-lock` 为专家内部精确依赖（v2：skills/workflows/packs/profiles）；`run-lock` 把资源版本、`tool-lock` 源哈希、`contentManifestSha256`、执行环境与展开图哈希钉进 run。续跑版本一致性校验是 BP-4 的必需项；但真正的资源级校验在 runner 的 `verify/plan`，`wf-kernel verify` 只比项目状态里的选择摘要与交接包，不读 `run-lock.resources`。`dependencies[].source.sha256` 记录但不复检，平台 config 文件本身不入锁。
5. 管理台 `0.9.2` 已本地构建（2026-12-10 差异登记），本机安装仍为 `0.9.1`；管理台 `runs:start` 直接调 `wf-runner` 的 `cli.py`，从不经 kernel；`transaction:apply` 可直接写平台配置与入门技能；管理台不读 `share/projects`。管理台模板与平台副本的代际差是本次边界的直接相关面。

**已接受异常（用户 2026-12-10 明示，不列为票）**：
- 六个技能的旧版本哈希已变；钉着旧字节的 `run-lock` 会显式不一致。这是“覆盖”的必然代价，无法既换内容又保旧哈希。研究票在盘上识别为六个 `matt-*` 技能的原地重写；现有 run-lock 未检出这些 `skill:*` 行，首个显式钉点是 `software-architect 1.0.2` 的 tool-lock（详见「锁与续跑事实链」）。
- `SOURCE.json` 与 `manifest.json` 的 `source.snapshot` 仍写 `snapshot-2026.08.31`，与实际内容不符；用户已知，改名会连带重算哈希。
- qoder 卡片是用户手工按原模板重建；`agent-import-20261118/build-import.mjs` 目录已不存在，重跑导入器会按旧规则覆盖该卡。
以上按正常现象处理；只有遇到拒绝时才向用户上报，不进入本图决策或缺陷簿。

**术语**：
- **调用边界**：调用方与引擎之间的公开契约，而不是内部函数调用。
- **调用信封**：该契约的请求/响应 JSON（暂名 `ai-call/v1`）。
- **宿主**：运行内核/引擎的 Python 解释器与环境。
- **锁**：`tool-lock`（专家内部依赖）与 `run-lock`（一次 run 的精确钉定）。
- **项目状态**：`share/projects/<pid>/state.json` 单一副本。
- **证据**：平台私有 `runtime/runs/<runId>/` 下的锁、状态、事件与产物摘要。

**约定**：票按名字引用，不用裸编号；每会话最多解一张 HITL 票（research 票除外）；认领前先把 `Status:` 改为 `claimed`；阻塞用 `Blocked by:` 行。地图只是索引，一个决策只住在它那张票里。

**解票记录**：2026-12-10 用户明示“先把所有票都解出来”，本轮按该授权批量解票并关闭；正常节奏仍是一会话一 HITL 票。所有决策评论都在对应 GitHub issue 内。

## Decisions so far

- [边界层面与所有者](https://github.com/MC-freshman/ai-call-boundary-map/issues/2)：边界 = 调用方 → `wf-kernel` 的公开契约；`wf-runner` 内部执行器；schema 归 `runtime-contracts` 新版本；不新增共享仓。
- [现行调用面与宿主耦合清单](https://github.com/MC-freshman/ai-call-boundary-map/issues/3)：盘上 28 份入口壳、G1/G2/G3 三代并存；G2 的宿主硬编码只与 workbuddy 一致；kernel 的 `ENDS` 导入期全读六端 config；管理台 `runs:start` 直调 runner、`transaction:apply` 直写文件；软件配方全部 `invocable:false`，`_connector` 指针落后一代。
- [锁与续跑事实链](https://github.com/MC-freshman/ai-call-boundary-map/issues/4)：资源级续跑校验在 runner 的 `verify/plan`，`wf-kernel verify` 只比项目状态与交接包；`dependencies[].source.sha256`、平台 config 字节、`SOURCE.json` 标签、`selection` 与当前指针的一致性都不在现有校验里；六个 `matt-*` 技能已原地重写，首个显式钉点是 `software-architect 1.0.2` 的 tool-lock。
- [平台中立宿主](https://github.com/MC-freshman/ai-call-boundary-map/issues/5)：宿主归平台 `config`；kernel 按 `caller.platform` 懒读；删除 workbuddy 字面量；缺声明 `HOST_UNAVAILABLE`，不隐式回退。
- [调用信封契约](https://github.com/MC-freshman/ai-call-boundary-map/issues/6)：`ai-call/v1` = `caller/kind/target/selection/project/rigor/input/idempotencyKey`；响应固定 `callId/runId/versions/lock/stateRev/status/evidence/error`；身份先自证，令牌化留给后续。
- [锁语义与可续跑性](https://github.com/MC-freshman/ai-call-boundary-map/issues/7)：run-lock 增 `call` / `host` 块；依赖源哈希与平台 config 哈希入锁并复检；资源级校验归 runner `verify/plan`；不一致即拒绝，不自动迁移。
- [项目状态与证据边界](https://github.com/MC-freshman/ai-call-boundary-map/issues/8)：`share/projects` 唯一写口在 kernel；run 产物与证据平台私有，只回摘要；管理台/MCP 只读消费；幂等重放返回同一 run。
- [入口壳单一来源](https://github.com/MC-freshman/ai-call-boundary-map/issues/9)：新增 `tool/entry-skills` 资源 + 渲染器；28 份生成物带 `sourceSha256/rendererVersion/platform`；管理台 onboarding 用同一渲染器；`conform` 单格校验。
- [软件/MCP 调用纳入口径](https://github.com/MC-freshman/ai-call-boundary-map/issues/10)：v1 不升顶层 `kind`；`software-call` 留阶段动作；schema 保留 `software` 但拒绝；连接器指针对齐是未来前置。
- [最小落地切片](https://github.com/MC-freshman/ai-call-boundary-map/issues/11)：两段 MVP；第一段 = schema + kernel `call` + entry-skills + 校验与 codex/qoder 冒烟；第二段 = 管理台 `runs:start` 与其余端收口。

## Not yet specified

（无——2026-12-10 批量解票后，通往终点的决策已清空。实现另立 P 表；性能/token、软件顶层调用、令牌化等优化议题另立新图或新票。）

## Out of scope

- 修复三处已接受异常（旧哈希、`source.snapshot` 标签、qoder 卡片）——用户明示为正常现象；不进入本图决策，也不作为缺陷处理。
- 实施、发布、切 `current`、改生产 config、部署、推送——决策图不含交付物；实施另立 P 表。
- 跨机调度与在途 run 热迁移——4.0.0 明写不做。
- 管理台 UI 重做、docs-site 改版、真实业务项目功能——与本边界无直接决策依赖。
- 重写三仓已发布字节、放宽 BP-1/BP-4 红线。
- 本轮之外的架构优化议题：性能/token 观测、软件顶层调用、令牌化身份、跨机调度——它们以本图的 Decisions 为输入，另立新图或新票，不塞回本图。