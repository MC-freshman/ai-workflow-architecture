# 现行调用面与宿主耦合清单

GitHub: #3
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: research
Status: resolved
Blocked by: —

## Question

把“一次调用现在从哪里进、经过哪些文件、钉在哪个版本、依赖哪个宿主”查清，作为新边界的事实底稿。只列事实，不给方案。

至少覆盖：

1. **入口壳**：`SKILL.md` 的分布（开票时按速览写 15 份；answer 校正为盘上 28 份）、协议代际（kernel vs runner-direct vs 旧壳）、每份的硬编码路径与解释器、与管理台 `src/runtime/entry-skills/` 模板的关系。
2. **kernel CLI**：11 个子命令的实际参数与缺省值；`RUNNER`、`WORK`、`POLICY_PATH`、`ENDS` 等模块级硬编码；`--end` / `--runs-root` / `--target-version` 的默认值。
3. **平台配置**：六端 `bridge.json` 与 `bridge/*config*.json` 中与调用有关的键（`runner`、`contracts`、`scannerRelease`、`interpreters`、`runsRoot`、`projectWriteRoots`、`bridge`），以及入口壳用的是哪一份。
4. **管理台调用面**：`operations.json` 中会触发执行/写入的通道（如 `runs:start`），它们直接调 runner 还是 kernel。
5. **软件调用面**：`_connector` / `_gateway` / MCP 配方的入口与 `software-call` 阶段动作的关系；`software/registry.json` 的 `invocable` 读数。
6. **委托端**：qoder-cn / codebuddy / trae 的入口与 run 落点，是否有机器可读指针。

输出格式：一张表（调用面 → 所有者文件 → 版本来源 → 宿主/路径来源 → 已知耦合/风险），每行带 `路径:行号` 证据；另列“无法从盘上确认”的项。

## Answer

（research，2026-12-10；只读实勘，未执行 kernel / conform / matrix）

### 1. 入口壳：盘上 28 份，三代协议

| 代 | 文件 | 协议 | 宿主 / 路径 |
| --- | --- | --- | --- |
| G1 | 管理台模板 `architecture-manager/src/runtime/entry-skills/{wf,wfa,wfat}/SKILL.md`；`workbuddy/skills/*`；`.workbuddy/skills/*` | 直接调 `wf-runner` 的 `cli.py --config … --request …` | 模板用 `{{PYTHON_EXE}}` / `{{CONFIG_PATH}}` 占位；workbuddy 用 `workbuddy-config.json` 的 `interpreters['.py']` |
| G2 | `codex/bridge/skills/*`、`dsh/bridge/skills/*`、`.zcode/skills/*`、`doubao/skills/*`、`qoder/plugins/ai-workflow-hub/skills/*`、`qoder-cn/plugins/ai-workflow-hub/skills/*`（6 组 ×3 = 18 份） | `wf-kernel` 的 `select/run/pipeline/status` | 全部把解释器硬编码为 `<workspace-root>\workbuddy\runtime\manager-environments\4c30aa9c-…\host\Scripts\python.exe` |
| G3 | `.zcode/skills/workflow-hub/SKILL.md` | 旧协议，文本钉 `wf-runner 0.6.0` / `repo-lint 0.2.1` | `<workspace-root>\zcode\runtime\py-env\Scripts\python.exe` |

- 管理台模板与平台副本的硬分叉：模板 `entry-skills/wf/SKILL.md:9` 写“`{{PYTHON_EXE}} -B` 执行 `<config.runner>\cli.py --config {{CONFIG_PATH}} --request <请求文件>`”；G2 副本（如 `codex/bridge/skills/wf/SKILL.md:15-16`）写“解释器 = workbuddy host 的 python.exe；内核 = 按 `wf-kernel/current.json` 解析 `kernel.py`”。
- 六端 config 各有自己的解释器：codex `231fdee7…`、dsh `b6b90a56…`、workbuddy `4c30aa9c…`、zcode `1247c7a9…`、qoder `5966c276…`、doubao `4b7648ce…`；**只有 workbuddy 与 G2 硬编码一致，另五端不一致**。
- 管理台渲染器 `architecture-manager/src/domains/onboarding/onboarding-entry-skills.mjs:24-31,60-88,143-171` 会按 `interpreters['.py']` → `bridge.json runner.python` 回退取宿主，但**从不覆盖已存在的槽位**；doubao / dsh / qoder 的槽位是 `none`，只留 `runtime/entry-skills-export`，且 doubao / qoder-cn 的导出缺 `wfat`。
- `workbuddy/skills`、`doubao/skills`、`.zcode/skills`、`.workbuddy/skills` 四组副本未被 git 跟踪（`git ls-files`=0）；无法从盘上确认由谁写入。

### 2. `wf-kernel 1.0.5` 的调用面

- 11 个子命令：`run / verify / dispatch / advance / submitprobe / pipeline / status / select / guard / memory-check / team`（`kernel.py:1054-1132`）。
- 硬编码：`RUNNER = …\wf-runner\versions\0.13.4`（`:14`）、`WORK = …\workbuddy\runtime\tmp\4.0.0-kernel`（`:26`）、`POLICY_PATH` 在 workbuddy（`:604`）。
- 缺省值：`--end workbuddy` 几乎处处（`:1068,1077,1084,1089,1128`）；`--runs-root workbuddy\runtime\runs`（同上）；`--target-version 1.0.4`（`:1069`）。
- `ENDS` 表在**导入期**读取六端 config（`:31-51`）；任一 config 缺失/损坏会拖垮全部子命令，包括 `guard` 与 `memory-check`。`bridge` 键缺失时回退 `<platform>/bridge.json`（`:35`）。
- 内核进程里存在两个 runner 来源：导入期字面量 `RUNNER`，与 dispatch 时读到的 `config.runner`（`:135-137,186-188`）；实际解释器是 `sys.executable`，不是 `config.interpreters`。

### 3. 管理台执行面

- `operations.json` 共 124 个通道；`runs:start` 在 `architecture-manager/src/domains/runs/execute.mjs:130,200,335,382` 直接调 `wf-runner` 的 `cli.py`（`prepare/next/--execute`），**从不经 kernel**。
- `transaction:apply`（`src/transactions/router.mjs:42-70`）直接写文件，包括平台配置与入口技能；不经 runner/kernel。
- 管理台没有代码读 `share/projects`；`runs:ledger` 只扫 `<platform>/runtime/runs`（`src/domains/runs/runs.mjs:86-99`）。

### 4. 软件调用面

- `software/registry.json` 共 11 条，**全部 `invocable:false`、`transports:[]`**；`typeNote` 明写只能经 `software-call` 阶段到达。
- `_connector current 1.0.8`（`versions/1.0.8/connector.py`，含 `native_mcp.py`）；六端 `softwareGateway` 仍钉 `1.0.7`；`_gateway current 1.0.5`（`gateway.py`）。
- `software-call` 是 runner 阶段动作（`wf-runner/versions/0.13.4/engine.py:743-826`），八步链在 `software_gate.py:14`；缺 `softwareRoot/softwareGateway/softwareGatewayConfig/interpreters` 任一键即 `CAPABILITY_UNAVAILABLE`。
- MCP 配方走 `transport.command/args`（如 research-workbench-mcp 1.0.3 的 `python mcp_server.py`），连接器经 `KIND_ADAPTER` / `mcp-proxy` 路由，`native_mcp.py:45` 起 MCP 子进程。

### 5. 委托端

- qoder-cn 插件副本走 `--end qoder`，任务标记却是 `[client:qoder-cn]`；自己的 `qoder-cn-config.json` 已 `deprecated:true`（runner 0.13.1，runsRoot 在 qoder-cn）。
- trae / codebuddy 盘上没有 bridge/config/skill，唯一机器可读记录是 `versions/delegate-pointers.json:5-20`（`registeredFirstLevel:false`）。

### 无法从盘上确认

- 四组未跟踪副本的作者与生成轮次。
- `architecture-manager/docs/entry-skill-locations.md` 已过期（写 codex “无 wf”、qoder-cn “无 plugins”，两者盘上都存在）。
- trae / codebuddy 是否真的加载技能。
- qoder 插件 manifest 为 1.2.0，但无逐技能版本。
- 本次未跑 `kernel.py` / `conform` / matrix；`ENDS` 导入失败是从代码推断，不是实测。
