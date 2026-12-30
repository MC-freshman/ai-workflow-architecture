# 项目收尾核对（2026-11-15）

## 0. 一句话结论

“从最开始的 P 表到现在的 V 表，非人为项都完成”这个条件现在**只在声明的 pilot/real-stage 口径内成立**：V3 已完成 74 契约 + 1 领域/1 UI/1 写域真实 pilot；V7 已由生产 `runs:start` 真实执行一个 `repo-lint` script stage。全量 74 真实替换、整条 workflow 多阶段、V9 全局 prune、V10 原生/业务验证仍未完成，且分别受预算/策略/登录约束。

因此本轮**没有**做“全量删除式收尾”，只做了三件事：

1. 核对最终读数和 Git 状态；
2. 保留全部证据，删除本轮产生的 3 个临时对象；
3. 写这份收尾核对文档，供体验后决定下一步。

GitHub **未上传**：自 `0f89eaca` 之后没有新 commit、没有 push。

## 1. 已完成项

| 项 | 状态 | 关键读数 |
|---|---|---|
| V1 | DONE | fast-uri 修复与审计回退已闭合 |
| V2 | DONE | 78 modules / 83 DAG edges / 0 环 / 44 runtime coupling |
| V4 | DONE | 真实 Electron 第二窗口、销毁 sender、销毁 child frame 负例 |
| V5 | DONE | `repo-lint 0.8.0` 真实 jail exit 0 / error 0 / 341 files；`v5-gate.json ok=true`；MCP current `3.1.0` / `3.2.0`；`conform-v5b` 614 tests / 609 pass / 0 fail / 5 skipped |
| V6 | DONE | 真实生产 probe + 第二次复用；`writePerformed=false` |
| V8 | DONE | axe / 人工 / 对比度 / docs 双档 11/0/0 |
| V3 | DONE-PILOT | 74 contract-tested + 3 个显式 pilot adapter；`PHASE5/v3-pilot.json` |
| V7 | DONE-REAL-STAGE | 生产 `runs:start` 执行一个 `repo-lint@0.7.0` script stage，`runId=v7-trace-1794752053609`、exit 0；trace 3 spans 同 traceId、`ok=true` |
| 最终回归 | DONE | 618 tests / 613 pass / 0 fail / 5 skipped；`build:ui` exit 0；conform `ok=true`、digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`；MCP 407 exports；7 平台 runtime drift 已重排为 0 |
| Phase 0 | DONE | 验收口径与失败关闭策略已固化 |
| V9 | REGISTERED-DONE-LIMIT | 最终只读盘点 64,112 文件/3,167,402,044 字节；restore-drill 保留 |
| V10 只读包 | REGISTERED-BLOCKED-AUTH | 七平台只读回读包已落盘；native/业务仍为 0 |

## 2. 未完成项与严格边界

| 项 | 状态 | 为什么不能写成完成 |
|---|---|---|
| V3 | DONE-PILOT | 3 个显式 adapter 已真实激活/健康/读等价/git 提交回退；但生产 `application.mjs` 仍不注入 adapters，`module-overrides.json` 为空；74 个全量真实替换按 V 表为 `INFEASIBLE-WITHIN-BUDGET`，不得写 74/74 real replacement |
| V7 | DONE-REAL-STAGE | 生产 `runs:start` 已真实执行一个 script stage；run 在首 stage 后 stop，prompt stage 拒绝执行；整条 workflow 多阶段仍未做；`runs.jsx` 启动表单只过 `build:ui`/preload 编译，未人工点击；qoder 探针因 `ENVIRONMENT_VERIFY_TIMEOUT` 未执行真实 stage，成功证据只来自 doubao |
| V9 | REGISTERED-DONE-LIMIT | D-175/D-176 声明范围已关闭；全局 prune 与唯一 `restore-drill` 删除仍是 `RETAIN-BY-POLICY`；最终只读盘点见 `PHASE6/v9-final-audit.json` |
| V10 | REGISTERED-BLOCKED-AUTH | 七平台 nativeVerified=0、cliBusinessVerified=0；需逐平台登录/UAC/GUI/真实模型调用 |

V9 最终只读读数：

- `inbox/backup`：64,112 文件 / 3,167,402,044 字节
- `manager-resources/restore-drill`：9,131 文件 / 364,301,949 字节
- `RESTORE-VERIFIED.json` 存在；`REBUILD.json` 与 `wheels` 缺失
- 结论：`RETAIN-BY-POLICY`；删除需用户明确给出 BP-7 政策例外，不能默认执行

## 3. 文件整理

### 3.1 最终交付（`architecture-manager/docs/v-tables/`）

| 文件 | 用途 |
|---|---|
| `V-TABLE-v5.md` | 最终 V 表；V5 已改为 DONE；含 78 模块矩阵入口、R1–R5 收敛、执行队列与边界 |
| `V-TABLE-v5-REMAINING.md` | V3/V7/V9/V10 的精确文件、命令、判据 |
| `V-TABLE-v5-MODULE-MATRIX.md` | 78 行模块矩阵 |
| `V-TABLE-v5-MODULE-MATRIX.csv` | 同数据 CSV |
| `V-TABLE-v5-view.html` | 自包含可视化页面 |
| `V-TABLE-v5-PHASE-STATUS.md` | 阶段 0–6 状态 |
| `V-TABLE-v5-CHECK.json` | 机检记录 |
| `README.md` | 本目录入口说明；最终版 / 历史基线 / 证据的区分 |
| `PROJECT-CLOSEOUT.md` | 本文件 |
| `V-TABLE-v5-V9-V10-REGISTER.md` | V9/V10 用户指令登记与严格边界 |

### 3.2 本地证据（`qoder-cn/runtime/maintenance/20261113-v-round/`）

- `execution-v2/CLOSURE/PHASE3/v5-final/live-lint.json`：真实 jail exit 0 / error 0 / 341 files
- `execution-v2/CLOSURE/PHASE3/v5-final/v5-gate.json`：ok=true
- `execution-v2/CLOSURE/PHASE3/mcp-current-final.json`：current 3.1.0 / 3.2.0
- `execution-v2/CLOSURE/PHASE4/conform-v5b/conform.json`：614/609/0/5
- `execution-v2/CLOSURE/PHASE4/release-gate-v5-postpush2.json`：ok=true、HEAD `0f89eaca`、remoteConsistent=true
- `execution-v2/CLOSURE/PHASE4/push5-result.json`：`07fbd9d1..0f89eaca`
- `execution-v2/CLOSURE/PHASE6/v9-final-audit.json`：最终只读盘点
- `execution-v2/CLOSURE/PHASE5/v3-pilot.json`：V3 三个 pilot adapter 的真实激活/健康/读等价/git 提交回退
- `<workspace-root>\doubao\runtime\runs\v7-20261115134430`：V7 首次生产 `runs:start` 真实执行首 stage（exit 0）
- `<workspace-root>\doubao\runtime\runs\v7-trace-1794752053609`：V7 最终生产 trace run（exit 0、271681 ms、已 stop）
- `execution-v2/CLOSURE/PHASE4/v7-trace.json` / `traces-v7-final/spans.jsonl`：3 spans 同 traceId、`ok=true`
- `execution-v2/CLOSURE/PHASE4/v7-final-summary.json`：V7 最终执行、trace、回归与重排的机器可读汇总
- `execution-v2/CLOSURE/PHASE4/npm-test-v7-final.tap`：618 tests / 613 pass / 0 fail / 5 skipped
- `execution-v2/CLOSURE/PHASE4/conform-v7-final/conform.json`：`ok=true`、`sourceStable=true`、digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`
- `execution-v2/CLOSURE/PHASE4/build-ui-v7-final.stdout.txt`：`build:ui` exit 0
- `execution-v2/CLOSURE/PHASE4/v7-relayout.json`：7 平台 runtime component 重排，backups=7、mismatches=[]
- `V-TABLE-v5-view.png`：可视化页面截图（832,665 字节，2026-11-15 重截）

### 3.3 历史基线保留（不删）

- `V-TABLE.md`、`V-TABLE-view.html`、`V-TABLE-v2.md`、`V-TABLE-v3.md`、`V-TABLE-v3-MODULE-MATRIX.md`、`V-TABLE-v4.md`、`V-TABLE-v4-MODULE-MATRIX.md`
- `execution-v2/CLOSURE/PHASE4/conform-final`、`conform-r3`、`conform-r3b`、`conform-final-pathfail` 等失败现场
- 上述均为历史证据，不属“多余/临时”，本轮未删除。

## 4. 本轮删除的临时对象

只删除本轮自己产生的 3 个对象，均已确认位于任务目录内，未碰任何证据、配置、源码或已发布版本：

1. `chrome-v5-shot`（Chrome headless 临时配置目录）
2. `chrome-v5-shot2`（Chrome headless 临时配置目录）
3. `execution-v2/CLOSURE/replace-v5-section.py`（一次性文档替换脚本）

删除后复核：三者 `exists=False`；其他文件数量与名称未变。

## 5. Git 状态

- HEAD = 远端 = `0f89eacabc3330d88dab15e92594babf9fac27e2`
- 远端 main 与本地一致，ahead/behind 0/0
- 本轮 V3/V7 源码、测试、模块生成物、V 表与收尾文档均未提交；没有 push
- 工作树既有排除项（未暂存、未提交）：
  - ` M qoder/bridge/client-adapter.json`
  - ` M zcode/bridge/software-gateway-config.json`
  - `?? software/PacketTracer 8.0/`
- 另含本轮改动：`architecture-manager` 源码/测试/文档、7 个平台的 `bridge/manager-client/platform_defaults.mjs`（由 `relayout` 写入，旧副本在 `inbox/backup/<platform>/runtime-components/2026-11-15/`）、以及 `qoder-cn/runtime/maintenance/20261113-v-round/` 下的证据文件。均未暂存、未提交。

## 6. 体验后如果继续

- 要证明 V3 全量可替换：按 `V-TABLE-v5-REMAINING.md` §3.3 逐个模块补真实 adapter、健康/回退/故障注入，分批推进；不要先把 `realReplacement` 改成 74。单 pilot 证据已在 `PHASE5/v3-pilot.json`。
- 要完成 V7 整条 workflow：把 `startRun` 从“首 stage 后 stop”扩展为多阶段推进/输出封存；当前只证明一个 script stage。
- 要删 V9 的唯一 `restore-drill`：必须先明确批准 BP-7 政策例外，并提供“不可重建风险”的书面接受；否则保持 `RETAIN-BY-POLICY`。
- 要完成 V10：逐平台登录/UAC/GUI/真实模型调用，每台单独出证，结论不互抄。
- 要上传 GitHub：先确认本文件与文档变更，再 commit + push；本轮没有自动上传。

## 7. 复核命令（只读）

```powershell
$env:PATH = 'C:\Program Files\nodejs;C:\Program Files\Git\cmd;C:\Windows\System32\WindowsPowerShell\v1.0;' + $env:PATH
git -C '<workspace-root>' rev-parse HEAD
git -C '<workspace-root>' rev-parse origin/main
git -C '<workspace-root>' status --short
node '<workspace-root>\architecture-manager\scripts\release-gate.mjs' --out '<workspace-root>\qoder-cn\runtime\maintenance\20261113-v-round\execution-v2\CLOSURE\PHASE4\release-gate-closeout.json' --evidence '<workspace-root>\qoder-cn\runtime\maintenance\20261113-v-round\execution-v2\CLOSURE\PHASE4\conform-v5b\conform.json'
```

预期：HEAD 与远端相同；`release-gate` 的 `ok=true`；`uncommitted` 数量增加本文件与其余本地文档变更，但不含临时文件。
