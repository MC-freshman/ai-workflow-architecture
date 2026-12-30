# 剩余未完成项完成路径（2026-11-15 20:55 +08，V5 已执行后更新）

## 0. 当前已核验状态

- Git HEAD：`0f89eacabc3330d88dab15e92594babf9fac27e2`；远端 `refs/heads/main` 回读同一 SHA；ahead/behind `0/0`；第五次 push `07fbd9d1..0f89eaca main -> main`，未 force、未 amend；本轮后续 V3/V7 代码与文档变更未提交、未推送。
- 共享 `tool/repo-lint/current.json` 仍 `0.7.0`；`tool/repo-lint/versions/0.8.0` 已作为 V5 证据版本提交，未抬共享指针。
- 新 live lint：`PHASE3/v5-final/live-lint.json`，`exitCode=0`、`errorCount=0`、`warningCount=19`、`checkedFiles=341`、`reportSha256=231bacd6b08e7a8700781ad7d527521af73d41c0e40e54ab6b53ef4d5f2bbfeb`；3 条 nmap `note` 仍在但被 0.8.0 schema 接受。
- V5 已 `DONE`：`v5-gate.json ok=true`，两个 MCP current `architecture-manager-mcp 3.1.0` / `ai-novel-platform-mcp 3.2.0`，`switchVerified=true`、`restoreVerified=true`；V5 自身 conform 614/609/0/5；V3/V7 后最终 conform 618/613/0/5、digest `0c3238084f09531756f2e2a333205c2c594a20445c5d3de5ab1abb7b18507eba`。
- V3 `realReplacement=0` 但 3 个显式 pilot adapter 已真实出证；V7 生产 `runs:start` 已执行真实 `inspect` stage；V10 `nativeVerified=0`/`cliBusinessVerified=0`；V9 只关闭了 D-175/D-176 的声明范围。

## 0.1 2026-11-15 增量（覆盖下方历史路径）

| 项 | 现在状态 | 本轮证据 | 还需要什么 |
|---|---|---|---|
| V3 | `DONE-PILOT` | `PHASE5/v3-pilot.json`；3 个显式 adapter（domain-runs/panel-runs/domain-git）；74 契约、0 生产 real-replacement | 若要做全量 74，按下方 §3.3 分批另立 P 表；本轮不冒充 |
| V7 | `DONE-REAL-STAGE` | 生产 `runs:start` 真实执行 `repo-lint@0.7.0` 的 `inspect` stage，`runId=v7-20261115134430`、exit 0；最终生产 trace run `v7-trace-1794752053609`（exit 0、271681 ms）与 `PHASE4/v7-trace.json`（3 spans 同 trace、`ok=true`）；最终 conform 618/613/0/5、digest `0c323808…` | 整条 workflow 多阶段执行仍未做；prompt stage 仍拒绝 |
| V9 | `REGISTERED-DONE-LIMIT` | `PHASE6/v9-final-audit.json`：64,112 文件/3,167,402,044 字节；restore-drill 保留；`deletePerformed=false` | 全局 prune 需 BP-7 政策例外 |
| V10 | `REGISTERED-BLOCKED-AUTH` | `V10-P1/summary.json`：7 平台、nativeVerified=0、cliBusinessVerified=0 | 逐平台登录/UAC/GUI/模型调用与当次授权 |
| V5-A2 | 未启动 | 共享 `repo-lint/current` 仍 0.7.0；七平台 `scannerRelease` 仍 0.7.0 | 七平台成对改默认 + scannerRelease，另立 P 表 |

登记文件：`V-TABLE-v5-V9-V10-REGISTER.md`。下方 §3、§4 保留为执行前的精确路径历史，不再表示当前未执行。

## 1. 总表

| 项 | 现在卡在哪 | 完成判据 | 需要谁授权/动手 | 量级 |
|---|---|---|---|---|
| V5 | 已闭合；仅共享 `repo-lint current` 未抬针（有意保留） | live lint exit 0 / error 0；gate `ok=true`；final current 3.1.0/3.2.0；真实 r3 6 请求；conform 614/609/0/5 | 已完成，无额外授权；V5-A2 平台采纳波需另立 | 已完成 |
| V3 | `DONE-PILOT`：74 个可替换模块仍为 contract-tested，3 个显式 pilot adapter 已真实出证；生产 `application.mjs` 不注入、`module-overrides.json` 空 | 74/74 真实 replacement（不是 contract-tested）；健康检查、依赖闭包、回退执行器；P5.2/P5.3 事务/权限/审计/故障/回滚 | 全量 74 需改生产代码并另立 P 表；pilot 已完成 | 单 pilot 已做；74 个 3–6 周 |
| V7 | `DONE-REAL-STAGE`：`runs:start` 已真实执行 `repo-lint@0.7.0` 的 `inspect` script stage，run 已 stop；trace 的 run span 来自执行 | 整条 workflow 多阶段推进/输出封存；prompt stage 仍拒绝 | 新增产品执行面多阶段，需功能实施授权 | 首 stage 已完成；多阶段 2–4 天 |
| V10 | 登录/UAC/厂商 GUI/真实模型调用未做 | 每平台 11 步 + native 或声明缺失 + 真实业务模型回执 | 必须用户逐平台登录、点 UAC、开厂商 GUI；真实模型调用需当次授权 | 每平台 0.5–2 小时 |
| V9 | 全局 prune、其他平台备份清理、restore-drill 删除未执行 | 逐文件哈希证明重复后删除；或按 BP-7 明确保留 | 删除是破坏性动作，需逐目录授权；restore-drill 当前按规则应保留 | 先盘点 1–2 小时；删除另批 |

## 2. V5 — 已执行完成（2026-11-15）

### 2.1 实际执行结果

- `tool/repo-lint/versions/0.8.0`：46 文件、45 条 `SHA256SUMS`、`mismatches=[]`；只新增 `verify.files.items.properties.note`；`manifest.json` / `workflow.yaml` / `scripts/repo_lint.py` / `SOURCE.json` 均为 `0.8.0`；0.7.0 的 45 条 sums 全部未变。
- 真实 WSL jail：`PHASE3/v5-final/live-lint.json`，`exitCode=0`、`errorCount=0`、`warningCount=19`、`checkedFiles=341`、`reportSha256=231bacd6b08e7a8700781ad7d527521af73d41c0e40e54ab6b53ef4d5f2bbfeb`；三根 `/shared/tool` `/shared/agent` `/shared/software` 均 `readOnly=true`，共享写探针 denied；`elapsedMilliseconds=243639`。
- `PHASE3/v5-final/v5-gate.json`：`ok=true`；两候选 `exports/liveLint/r3/rollback` 全 `PASS`；`architecture-manager-mcp` 57 条逐项排除、`hashSumsVerified=true`；`ai-novel-platform-mcp` 31 个声明工具、`hashSumsVerified=true`；r3 6 请求、serverVersions `3.1.0/3.2.0`；rollback previousCurrent `3.0.1/3.1.1`、`switchVerified=true`、`restoreVerified=true`。
- `PHASE3/mcp-current-final.json`：`ok=true`；两个 current 已切 `3.1.0` / `3.2.0`。
- `PHASE4/conform-v5/conform.json`：`ok=true`、`sourceStable=true`、614 tests / 609 pass / 0 fail / 5 skipped、digest `1d3f779ba9181243e16b4610752a09dfbf9e83daa44018a92c5289ae96de673c`；`PHASE4/release-gate-v5-postpush.json` `ok=true`。
- 提交 `07fbd9d1`，push `004a4340..07fbd9d1 main -> main`，远端回读同一 SHA；三组在途排除项未提交。

### 2.2 唯一保留边界

`tool/repo-lint/current.json` 仍 `0.7.0`；七平台 `scannerRelease=0.7.0` 未翻。这是 V5-A2 平台采纳波的单独决策，不影响 V5 自身的 live lint / gate / MCP current / 全量回归判据。

### 2.3 若要把 0.8.0 抬为共享默认（V5-A2，未执行）

这是共享发布动作，需另立 P 表与授权。七平台必须成对改两处：`<platform>/bridge.json` 的 `defaults.workflowVersions["repo-lint"]` 和 `<platform>/bridge/<config>.json` 的 `scannerRelease`；只改一处会触发 `VERSION_CONFLICT`。七组路径：

- `<workspace-root>\codex\bridge.json` + `<workspace-root>\codex\bridge\runner-config.json`
- `<workspace-root>\dsh\bridge.json` + `<workspace-root>\dsh\bridge\runner-config.json`
- `<workspace-root>\workbuddy\bridge.json` + `<workspace-root>\workbuddy\bridge\workbuddy-config.json`
- `<workspace-root>\zcode\bridge.json` + `<workspace-root>\zcode\bridge\zcode-config.json`
- `<workspace-root>\qoder\bridge.json` + `<workspace-root>\qoder\bridge\qoder-config.json`
- `<workspace-root>\doubao\bridge.json` + `<workspace-root>\doubao\bridge\doubao-config.json`
- `<workspace-root>\qoder-cn\bridge.json` + `<workspace-root>\qoder-cn\bridge\qoder-cn-config.json`

执行顺序：先改共享 `tool/repo-lint/current.json` 到 `0.8.0`，再同批改七平台两处，逐平台 `conform --only ...` 复验；任一处 `VERSION_CONFLICT` 即回滚该平台。此路径未获授权、未执行，不得写成已完成。

## 3. V3 — 精确完成路径

### 3.1 现状

`src/app/composition-root.mjs` 已有 adapter 接口、依赖闭包、activate/deactivate/health/dispose；`src/electron/application.mjs` 第 35 行调用 `loadRuntimeComposition({sourceRoot})` 时**没有传 adapters**，`module-overrides.json` 默认是 `{}`，所以 74 个 replaceable 全部只是 `contract-tested`，生产没有真实替换。`scripts/v3-pilot.mjs` 通过显式注入已验证 3 个 pilot adapter（`domain-runs`/`panel-runs`/`domain-git`），但生产 `application.mjs` 仍不注入；`panel-runs` 的 UI 组件属于 pilot，不是生产全量替换。

### 3.2 第一步：单模块 pilot（可逆、先拿证据）

在 `<workspace-root>\architecture-manager` 执行：

```powershell
cd '<workspace-root>\architecture-manager'
# 1) 编辑 src/app/module-overrides.json，临时写：
# {"overrides":{"panel-runs":{"replacement":"panel-runs-alt"}}}
node scripts/generate-module-registry.mjs
node scripts/generate-module-registry.mjs --check
npm run build:ui
npm start
```

在真实 Electron 窗口打开 `runs` 视图，确认替代面板显示与原台账同数据；截图与 `test/module-replacement-pilot.test.mjs` 一起作为 pilot 证据。**演示后必须把 overrides 还原为 `{}` 并重新生成/构建**；不把临时演示状态提交为默认。

pilot 验收：`panel-runs` 的替代实现不 import `domains/runs`；`test/module-replacement-pilot.test.mjs` 与 `test/module-replacement-audit.test.mjs` 全绿；真实窗口截图；数据逐字一致。

### 3.3 全量 74 个：生产 adapter 注入

1. 新建 `<workspace-root>\architecture-manager\src\app\production-adapters.mjs`，导出 `productionAdapters`，按模块 id 提供真实 `activate/deactivate/health/dispose`；每个 adapter 必须调用真实实现，不能用 test double。
2. 修改 `<workspace-root>\architecture-manager\src\electron\application.mjs` 第 35 行：

```js
composition = loadRuntimeComposition({ sourceRoot, adapters: productionAdapters });
```

3. 每个模块在 `src/app/module-overrides.json` 写 `replacement`，然后 `node scripts/generate-module-registry.mjs`；`module-registry.json` 只作为派生视图，禁止手改。
4. 每个模块新增 `test/module-replacement-<id>.test.mjs`：同一 fixture 上替代实现与原实现 `deepEqual`；再加 `health` 失败、依赖闭包缺失、回退到原实现的负例。
5. 分批推进，推荐顺序：`external` 3 个 → `domain` 14 个 → `panel` 25 个 → `view` 12 个 → `gate` 其余。每批结束必须 `node scripts/generate-module-registry.mjs --check`、`npm test`、`npm run conform`。
6. 只有真实替换被启用并留下窗口/数据证据后，才允许改 `src/app/module-replacement-status.json` 的 `summary.realReplacement` 与对应 `status`；不能先改状态再补证据。

### 3.4 P5.2/P5.3：写域事务、权限、审计、故障注入、回滚

- 写域事务：`<workspace-root>\architecture-manager\src\transactions\` + `src\domains\*\` 的写入口；每个写操作必须有 prepare/apply/verify/rollback 四段。
- 权限：在 `src\app\module-contracts.json` 的 `permissions.read/write` 与 `src\electron\register-operations.mjs` 的通道绑定上逐条断言；未声明写权限的模块不得获得写通道。
- 审计：`<workspace-root>\architecture-manager\src\domains\audit\` 的 `events.jsonl` 封条、`seq/prev/hash` 链；新增 `test/audit-regression.test.mjs` 的断链/缺审计/回滚失败负例。
- 故障注入：在 `test\` 下新增 `module-replacement-fault.test.mjs`，对每个 adapter 注入 `activate` 抛错、`health` false、`dispose` 抛错，断言状态机进入 failed 且可回退。
- 回退执行器：`composition-root.mjs` 的 `deactivate`/`dispose` 已有骨架；补“替换实现失败→原实现恢复”的编排，并在 `production-adapters.mjs` 里逐模块登记 fallback。

### 3.5 V3 完成判据

`module-replacement-status.json` 的 `realReplacement=74`，且每个 id 有真实 adapter、真实 UI/域行为证据、`health` 通过、依赖闭包通过、故障注入与回滚通过；`P5.2/P5.3` 的事务/权限/审计/故障/回滚测试全绿。只做单 pilot 只能写 `DONE-LIMIT`，不能写 V3 DONE。

## 4. V7 — 精确完成路径

### 4.1 现状

`<workspace-root>\architecture-manager\src\electron\register-operations.mjs` 第 210-211 行只有：

```js
handleOperation('runs:ledger', (_event, root) => listRunLedger(root));
handleOperation('runs:detail', (_event, input) => inspectRunTimeline(input));
```

2026-11-16 现状更正：`runs:start` 已存在并在真实 `repo-lint@0.7.0` 的 `inspect` stage 上执行过（exit 0 后 stop）；`runs:start` span 来自执行器，不再是 ledger 读取。整条 workflow 多阶段仍未做。

### 4.2 新增真实执行面（历史指引，已在 2026-11-16 执行）

1. 新建 `<workspace-root>\architecture-manager\src\domains\runs\execute.mjs`：用 `<workspace-root>\tool\wf-runner\versions\0.13.1\cli.py` 或该版本的 `engine.py` 真实 prepare/next/stop；输入必须来自管理台选择的 workspace、platform、workflow，不得用 fixture 冒充。
2. `<workspace-root>\architecture-manager\src\app\operations.json` 增加：

```json
"startRun": {
  "channel": "runs:start",
  "phase": "execute",
  "backend": "startRun",
  "argumentsStyle": "input",
  "taskMode": "owned"
}
```

3. `register-operations.mjs` 增加：

```js
handleOperation('runs:start', (event, input) =>
  owned(input, (registerCancel) => startRun({ ...input, registerCancel,
    onProgress: (progress) => event.sender.send('transaction:progress', progress) })));
```

4. `<workspace-root>\architecture-manager\src\renderer\panels\runs.jsx` 增加“启动运行”按钮，调用生成的 preload 方法；然后：

```powershell
cd '<workspace-root>\architecture-manager'
npm run generate:preload
npm run build:ui
```

5. 扩展 `<workspace-root>\architecture-manager\scripts\electron-operation-trace-check.mjs`：启动真实 Electron，调用 `runs:start`，等待至少一个 stage 完成；断言 trace 里有 `run` span 且带真实 `runId`、`stageId`、`status`，不是 `runs:ledger` 的读取 span。
6. 新增 `test/run-execute.test.mjs`：真实 `wf-runner` 在临时 workspace 建 `run-lock.json`，至少一个 stage 执行成功；失败路径断言不写半截 run。

### 4.3 V7 完成判据

真实 Electron 窗口点“启动运行” → `run-lock.json` 落盘 → 至少一个真实 stage 执行 → `v7-trace.json` 的 `plan/run/mcp` 三 span 中 `run` 来自执行器（`runId`/`stageId` 与落盘 run 一致）→ `ok=true`。2026-11-16 已满足首 script stage；整条 workflow 多阶段仍为 `BLOCKED-MODEL-HOST`，不能把 V7 写成整条 workflow DONE。

## 5. V10 — 精确完成路径

### 5.1 管理台 11 步（每平台一遍）

在 `<workspace-root>\architecture-manager` 执行：

```powershell
cd '<workspace-root>\architecture-manager'
npm start
```

在管理台“平台接入”视图逐平台跑 11 步。每个平台的配置/日志位置：

| 平台 | 配置 | 接入日志 |
|---|---|---|
| codex | `<workspace-root>\codex\bridge.json` | `<workspace-root>\codex\runtime\maintenance\manager-onboarding\automatic.json` |
| dsh | `<workspace-root>\dsh\bridge.json` | `<workspace-root>\dsh\runtime\maintenance\manager-onboarding\automatic.json` |
| workbuddy | `<workspace-root>\workbuddy\bridge.json` | `<workspace-root>\workbuddy\runtime\maintenance\manager-onboarding\automatic.json` |
| zcode | `<workspace-root>\zcode\bridge.json` | `<workspace-root>\zcode\runtime\maintenance\manager-onboarding\automatic.json` |
| qoder | `<workspace-root>\qoder\bridge.json` | `<workspace-root>\qoder\runtime\maintenance\manager-onboarding\automatic.json` |
| doubao | `<workspace-root>\doubao\bridge.json` | `<workspace-root>\doubao\runtime\maintenance\manager-onboarding\automatic.json` |
| qoder-cn | `<workspace-root>\qoder-cn\bridge.json` | `<workspace-root>\qoder-cn\runtime\maintenance\manager-onboarding\automatic.json` |

每平台完成后重跑只读回读：

```powershell
node '<workspace-root>\qoder-cn\runtime\maintenance\20261113-v-round\execution-v2\V10-P1\collect-readbacks.mjs'
```

它只读，不写平台状态；输出 `V10-P1\<platform>.json` 与 `summary.json`。

### 5.2 native 或 declaredAbsent

- 有原生客户端/原生接口的平台：从开始菜单打开厂商客户端，用户登录、完成 UAC/账号验证；在管理台跑 native 探针，直到 `automatic.json` 的 `native` 步骤为 `passed`。
- 确实没有原生面的平台：在 `capabilities.json`/descriptor 的 `declaredAbsent` 写明缺失项和路径，由用户确认；不能把 `nativeVerified=0` 当成全绿，也不能伪造 `passed`。
- 每平台证据必须包含：`platformId`、步骤、`evidencePath`、`evidenceSha256`、时间、执行者。

### 5.3 真实业务模型回执

每个平台从自己的原生客户端/CLI 发一次真实业务请求（不要用 client-tool-loop 冒充），保存：

- 请求与响应原文（不含凭据）
- 模型名/平台名
- 非空业务输出
- `sha256`
- 到 `<workspace-root>\qoder-cn\runtime\maintenance\20261113-v-round\execution-v2\V10-P4\<platform>-business.json`

然后把 `V10-P1\collect-readbacks.mjs` 的 `cliBusinessVerified:false` 改为读取该回执并置 true，再重跑。最终 `summary.json` 必须满足：`nativeVerifiedCount=7`（或每平台 `declaredAbsent` 有明确批准）且 `cliBusinessVerifiedCount=7`；否则 V10 仍 `BLOCKED-AUTH`。

## 6. V9 — 精确完成路径

### 6.1 先只读盘点，不删除

```powershell
@'
import { inspectFileGovernance, buildRetentionDryRun } from 'file:///<workspace-root>/architecture-manager/src/domains/certification/file-governance.mjs';
const inventory = inspectFileGovernance({ workspaceRoot: '<workspace-root>', scanRoots: ['inbox/backup'] });
const dry = buildRetentionDryRun(inventory, { keepDuplicateCopies: 1 });
console.log(JSON.stringify({ summary: inventory.summary, dry }, null, 2));
'@ | node --input-type=module -
```

这是 report-only：不 prune、不 unlink、不删除。输出 duplicateCandidates 与 reviewCandidates，逐项需要授权标记。

### 6.2 其他平台备份

对 `<workspace-root>\inbox\backup\<platform>` 逐平台执行同一盘点，只有同时满足以下条件才可删：

1. 目标路径已 `Resolve-Path` 绑定为绝对路径，且仍在 `<workspace-root>\inbox\backup\` 内；
2. 每个删除候选有 `sha256` 与保留副本；
3. `git status` 不含该目标（备份本不入 git）；
4. 用户逐目录授权。

不能按通配符或“大约重复”批量删除。

### 6.3 manager-resources/restore-drill

当前保留对象：

`<workspace-root>\inbox\backup\qoder\runtime\manager-resources\6b088d89-39c0-482e-9faa-261403425166\restore-drill`

- 9,131 文件 / 364,301,949 字节；`RESTORE-VERIFIED.json` 存在；`REBUILD.json` 与 `wheels` 缺失；`uniqueRightBytes=1,736,648`。
- 按 BP-7，缺重建配方/轮子时它是**不可重建件**，不能当重复项删除；所以这一项在现行规则下应保持 **RETAIN-BY-POLICY**，V9 只能是 `DONE-LIMIT`。
- 要删它，必须先得到你明确的例外授权（并接受“以后无法按配方重建”的风险），或在 `BP-7` 里改规则；二者都不是本轮默认动作。

### 6.4 V9 完成判据

只能是两种之一：
- `DONE-LIMIT`：D-175/D-176 声明范围 closed，`manager-resources/restore-drill` 与其余备份按规则保留，报告写清保留理由与字节数；
- `DONE`：全局 prune 的每个删除候选都有逐文件哈希、保留副本、绝对路径绑定、用户逐目录授权与删除后复扫；不能只写“已清理”。

## 7. 建议执行顺序

1. **V5 已完成**：0.8.0 证据版本、live lint 0、gate ok、MCP current 3.1.0/3.2.0、conform 614/609/0/5；V5-A2 平台采纳波另立。
2. **V3 pilot**（单模块可逆，先证明生产 adapter 注入与回滚；不要一次开 74 个）。
3. **V7**（真实 run 执行面，必须与 V3 的 domain adapter 分开授权）。
4. **V10**（用户登录/UAC/厂商 GUI，按平台逐个做；可与 V3/V7 并行）。
5. **V9**（最后做破坏性盘点与授权删除；restore-drill 默认保留）。

## 8. 我现在还能独立做/不能独立做的

**可以现在做（本地、可逆、不改共享发布）**：
- V3 的单模块 pilot 与生产 adapter 注入骨架；
- V7 的 `runs:start` 代码骨架、测试与 trace 断言（若你授权改产品行为）；
- V5 的新 `repo-lint 0.8.0` 构建与本地 lint 验证（发布/切共享指针前需你授权）；
- V9 的只读盘点报告。

**不能单独完成**：
- V5 的共享 `repo-lint` 发布与 `current` 抬针（需共享仓授权）；
- V10 的登录、UAC、厂商 GUI、真实模型调用（必须你本人操作/当次授权）；
- V9 的删除（破坏性，需逐目录授权；restore-drill 按 BP-7 默认保留）；
- V3 的 74 模块全量真实替换（需要功能实施授权与多轮行为测试）。
