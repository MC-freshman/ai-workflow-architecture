# 阶段 0–6 最终状态（2026-11-15）

## 一句话

阶段 0、1、2、3、4、6 在声明的判据内完成并落盘；阶段 5（V3）已完成 74/74 契约 + 1 领域/1 UI/1 写域真实 pilot；V7 已补生产 `runs:start` 并真实执行一个 `repo-lint` script stage（exit 0），trace span 带 runId/stageId；V9/V10 按用户指令登记为 `REGISTERED-DONE-LIMIT` / `REGISTERED-BLOCKED-AUTH`。没有把全量 74、全局 prune、原生/业务验证写成完成。

## 本轮验收标准（执行方裁定）

| 项 | 通过判据 |
|---|---|
| 阶段 0 | 四项口径有机器可判测试/失败关闭；聚焦 16/16 |
| 阶段 1 | V4 真实 Electron 第二窗口/销毁 sender/销毁 child frame 负例；V6 真实生产入口 probe + 第二次复用；非 test double |
| 阶段 2 | qoder 真实内容寻址快照；隔离恢复逐文件 SHA-256 全一致；9 链接/267 敏感显式排除；生产原件不变 |
| 阶段 3 | live lint 退出 0 且 error 0、r3 真实协议、current 切换/回退、三根只读四项全绿；否则保留阻断 |
| 阶段 4 | 真实 Electron + 生产 registerOperations/preload 产生同一 traceId 的 plan/run/MCP span；全量 conform `ok=true`；push #1 |
| 阶段 5 | 74/74 contract-tested、4/4 protected、状态台账不把 planned 写成 real-replacement；真实 replacement 另计 |
| 阶段 6 | 重复 drill 逐文件哈希证明 uniqueBytes=0 后删除；33 条非 registered 链接精确清零；全量 conform + release-gate；push #2 |

## 阶段表

| 阶段 | 状态 | 关键证据 | 严格边界 |
|---|---|---|---|
| 0 验收口径 | DONE | `PHASE0/DECISIONS.md`、`focused.tap` 16/16 | 只固化口径，不替代实现 |
| 1 V4/V6 | DONE | `PHASE1/ACCEPTANCE.md`、`v4-window.json`、`v6-real-probe.json` | V4 未覆盖任意远端网页/进程级崩溃；V6 renderer 子项不认证 |
| 2 V9 | DONE | `PHASE2/ACCEPTANCE.md`、`qoder-candidate-evidence.json` | 未执行生产 prune/delete |
| 3 V5 | **DONE** | `PHASE3/v5-final/live-lint.json`、`PHASE3/v5-final/v5-gate.json`、`PHASE3/mcp-current-final.json`、`PHASE4/conform-v5/conform.json` | 0.8.0 是证据版本；共享 current 仍 0.7.0，V5-A2 平台采纳波未启动 |
| 5 V3 | **DONE-PILOT** | `PHASE5/v3-pilot.json`、`test/module-replacement-pilot-runtime.test.mjs` 2/2 | 74/74 contract-tested；3 个显式 pilot adapter；生产 real-replacement=0；全量 74 仍 `INFEASIBLE-WITHIN-BUDGET` |
| 4 V7 | **DONE-REAL-STAGE** | `PHASE4/v7-trace.json`、`PHASE4/traces-v7-final/spans.jsonl`、`<workspace-root>\doubao\runtime\runs\v7-trace-1794752053609` | 真实 `runs:start` 执行一个 script stage（exit 0、271681 ms），stage 后 stop；最终 trace 3 spans 同 traceId、`ok=true`；不代表整条 workflow 完成 |
| 6 D-175/D-176 | DONE（按声明范围） | `PHASE6/d175-final.json`、`d176-final.json`、`ACCEPTANCE.md` | 仅关闭重复额外副本/非 registered 残留；备份本体保留 |

## V 表结论

| V | 状态 | 判定依据 |
|---|---|---|
| V2 | DONE | 78 modules / 83 DAG edges / 0 环 / 44 coupling 全 allowlist |
| V3 | DONE-PILOT | 74 contract-tested、4 protected、3 pilot adapter；0 生产 real replacement |
| V4 | DONE | 真实第二窗口 + 销毁 sender + 销毁 child frame 负例；handler 1 次 |
| V5 | DONE | 0.8.0 真实 jail error 0；v5-gate ok=true；MCP current 3.1.0/3.2.0；conform 614/609/0/5；共享 current 0.7.0 保留边界 |
| V6 | DONE | 真实生产 probe；第二次 reused、writePerformed=false、同 Path/SHA |
| V7 | DONE-REAL-STAGE | 生产 `runs:start` 真实执行一个 script stage；首 stage 后 stop |
| V8 | DONE | 589/585/0/4、axe/人工/对比度、docs 双档 11/0/0 |
| V9 | REGISTERED-DONE-LIMIT | qoder 74,193 文件恢复 0 mismatch；726MB 回收；33 条非 registered 链接清零；全局 prune 未执行 |
| V10 | REGISTERED-BLOCKED-AUTH | 七平台只读包；nativeVerified=0、cliBusinessVerified=0 |
| V11 | EXCLUDED | 不在本轮范围 |

## 未完成项与严格证明

### V5 — 已闭合（0.8.0 证据版本）

- 旧 `software/nmap/versions/1.0.1/recipes/windows.json` 的 3 条 `SW5 recipe-shape` 仍在，但没有改已发布字节；新发 `repo-lint 0.8.0` 只在 schema 的 `verify.files.items.properties` 增加 `note`，0.7.0 的 45 条 sums 全部未变。
- 新 live lint：`PHASE3/v5-final/live-lint.json`，`exitCode=0`、`errorCount=0`、`warningCount=19`、`checkedFiles=341`、`reportSha256=231bacd6…`；三根只读、共享写探针 denied。
- `v5-gate.json ok=true`，两候选 exports/liveLint/r3/rollback 全 PASS；`architecture-manager-mcp 3.1.0`、`ai-novel-platform-mcp 3.2.0`，`switchVerified=true`、`restoreVerified=true`。
- 共享 `tool/repo-lint/current.json` 仍 0.7.0；七平台 `scannerRelease=0.7.0` 未翻，V5-A2 平台采纳波是单独决策。

### V3 — pilot 已完成，生产 real replacement 仍 0

- `module-replacement-status.json`：74 contract-tested、4 protected、0 real-replacement、3 pilot，`pilotReplacementIds=[domain-runs, panel-runs, domain-git]`。
- 真实 pilot 证据：`PHASE5/v3-pilot.json`；`domain-runs` 用真实 `doubao/runtime/runs/v7-manual-20261115-2/run-lock.json` 与 `summarizeRunLock` 等价；`panel-runs` 通过已注册的 `panel-runs-alt` loader；`domain-git` 在临时仓库真实 commit 后 revert，`changed=true`、`restored=true`；缺 adapter 返回 `REPLACEMENT_ADAPTER_MISSING`。
- 生产 `application.mjs` 仍不注入 adapters，`module-overrides.json` 仍为空；这是“pilot 激活”与“生产替换”的分界。
- 74 个全量真实替换仍按 V 表 `INFEASIBLE-WITHIN-BUDGET`，不得写成 74/74 real replacement。

### V7 — 真实首 stage 已执行，非整条 workflow

- 生产 `runs:start` 已在 doubao 平台执行 `repo-lint@0.7.0` 的 `inspect` script stage：`runId=v7-20261115134430`、`exitCode=0`、`processTreeEnded=true`、`runStatus=stopped`；生产 trace 的最终真实 run 为 `v7-trace-1794752053609`，`exitCode=0`、`elapsedMilliseconds=271681`、`landlockAbi=3`、`stopRequested=true`。
- 生产 Electron + 生产 preload + 生产 `registerOperations` 的 trace 证据见 `PHASE4/v7-trace.json`；trace 包装点已移到 `ipc-router` 统一 dispatch，避免 backend 操作被 `runTask` 分流绕过；run span 带 `runId=v7-trace-1794752053609`、`stageId=inspect`、`stageStatus=executed`；回归 `test/ipc-router-trace.test.mjs` 5/5。
- 一次未成功的平台探针：qoder `v7-manual-20261115-1` 的 `prepare`/`next` 成功，但 `execute` 返回 `ENVIRONMENT_VERIFY_TIMEOUT`（`verifyTimeoutSeconds=120`），真实 stage 未执行，已 stop；成功证据只来自 doubao，不能写两个平台都通过。
- 只执行第一个 script stage；prompt stage 拒绝执行；run 在 stage 后主动 stop。整条 workflow 多阶段完成仍未执行；`runs.jsx` 启动表单只过 `build:ui`/preload 编译，未做人工 GUI 点击，生产 trace 走 Electron harness 的 IPC 调用。

### D-175/D-176 — 已关闭但保留备份本体

- D-175：qoder 三组重复 drill 共 726,105,692 字节，逐文件 SHA-256 证明 uniqueBytes=0；删除后规范 `host` 2,853 / `sealed` 2,445 未动；qoder 备份 74,469 文件/3,393,045,477 字节 → 63,884/2,666,939,785；全备份 64,112 文件/3,167,402,044 字节。`manager-resources/restore-drill` 9,131/364,301,949 按 RESTORE-VERIFIED + 缺 REBUILD/wheels 保留（uniqueRightBytes=1,736,648），未删除。
- D-176：11 个非 registered `restore-drill` 目录 33 条 `bin/python*` 链接删除前 33 / 删除后 0；全平台复扫 TOTAL=33 / REGISTERED=33 / PHASE2=0 / NONREGISTERED=0；qoder 先前 9 条 + 本轮 33 条 = 42 条。剩余 33 条全部在 `registered-` 备份本体，不是残留。
- 缺陷簿 `versions/缺陷状态簿.json` 两条均写入 `status=closed`、`closureScope`、证据；机检 `ok=true`、rows=173、redRows 6 条（不含 D-175/D-176）。

### V9/V10 — 已登记，不是已 DONE

- V9 按用户指令登记：`v9-final-audit.json` 64,112 文件/3,167,402,044 字节，唯一 `restore-drill` 9,131/364,301,949、`RETAIN-BY-POLICY`、`deletePerformed=false`、`prunePerformed=false`。全局 prune 仍需政策例外。
- V10 按用户指令登记：`V10-P1/summary.json` 7 平台、`nativeVerifiedCount=0`、`cliBusinessVerifiedCount=0`、`status=BLOCKED-AUTH`；未登录、未 UAC、未调用真实模型。
- 登记文件 `V-TABLE-v5-V9-V10-REGISTER.md`。

## 回归与 Git

- 2026-11-15 V7 最终回归：`PHASE4/npm-test-v7-final.tap` **618 tests / 613 pass / 0 fail / 5 skipped**、退出码 0；`build-ui-v7-final.stdout.txt` 退出码 0；`PHASE4/conform-v7-final/conform.json` `ok=true`、`sourceStable=true`、digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`；MCP 导出面基线重算为 **407 exports** 且 `mcp-binding ok`；模块契约/注册表为 **78 modules / 119 channels / 83 edges / 44 coupling / 1 SCC**，digest `915799977fd8e5c601c536efa83a2a1964f6f6e14835c28b3c32222fe6d49e05`。
- 最终 V5 conform 基线（历史）：`PHASE4/conform-v5b/conform.json` `ok=true`、`sourceStable=true`，**614 tests / 609 pass / 0 fail / 5 skipped**，Node v24.18.0，digest `1d3f779ba9181243e16b4610752a09dfbf9e83daa44018a92c5289ae96de673c`；`PHASE4/conform-v5/conform.json` 与 `PHASE4/conform-final/conform.json` 同读数保留为历史基线。
- 失败现场：`conform-final-pathfail` 为直接启动 node 时 PATH 缺 Git 的 92 条环境假失败；`conform-r3` 宿主 `Doubao.exe` 崩溃；`conform-r3b` 提交内存/句柄耗尽 16 条环境假失败；`fail-rerun3.tap` 36/22/14、`fail-rerun4.tap` 未完成。均保留，不覆盖。
- `release-gate-v5-postpush.json`：`ok=true`、HEAD `07fbd9d1474250093e206c9214300cc9315bc07c`、ahead=0、behind=0、remoteConsistent=true、waiting=[]；docsSite 11/0/0，sourceLock/generated 匹配。
- 推送：`3a7c1e3b..2d1b9cfa`、`2d1b9cfa..9de7c4d2`、`9de7c4d2..004a4340`、`004a4340..07fbd9d1`（V5 证据版本与 V 表），均未 force、未 amend；远端 main 回读 `07fbd9d1474250093e206c9214300cc9315bc07c`，与本地一致。
- 工作树仅保留三组在途排除项：`qoder/bridge/client-adapter.json`、`zcode/bridge/software-gateway-config.json` 修改；`software/PacketTracer 8.0/` 未跟踪。未暂存、未提交。

## 推送

- 阶段 4 后第一次 push：`PHASE4/push1-result.json`、`push1-retry2.stdout.txt`。
- 全部阶段后第二次 push：`PHASE6/push2-result.json`、`push2.stdout.txt`、`push2.stderr.txt`、`release-gate-postpush.json`。
- `_connector` 指针修复后第三次 push：`PHASE6/push3-result.json`、`push3.stdout.txt`、`push3.stderr.txt`、`release-gate-pointer-postpush.json`、`release-gate-final.json`。
- V5 证据版本与 V 表第四次 push：`PHASE4/push4-result.json`、`push4.stdout.txt`、`push4.stderr.txt`、`release-gate-v5-postpush.json`；`004a4340..07fbd9d1`。

## 剩余未完成项

- V5 已闭合，`nmap 1.0.1` 的 3 条 `note` 仍保留但被 0.8.0 checker 接受；V3 pilot 已完成但生产 realReplacement=0；V7 已执行真实首 stage 但不等于整条 workflow；V10 `nativeVerified=0`/`cliBusinessVerified=0`；V9 已登记，全局 prune/唯一 restore-drill 删除仍 `RETAIN-BY-POLICY`。
- 精确到文件、命令、任务与完成判据的逐项路径，见 `CLOSURE/REMAINING-COMPLETION-PATHS.md`（2026-11-15 19:45 落盘）。
