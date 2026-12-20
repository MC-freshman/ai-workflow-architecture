# 锁与续跑事实链

GitHub: #4
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: research
Status: resolved
Blocked by: —

## Question

把 `tool-lock` → `run-lock` → 续跑校验的完整链条查清，回答“新调用边界必须钉住什么、哪些漂移必须显式拒绝”。只列事实，不给方案。

至少覆盖：

1. **专家锁**：`agent/<id>/versions/<v>/tool-lock.json` 的 v1/v2 形状；`manifest.json` 如何引用 `toolLock`；`skills` / `workflows` / `packs` / `profiles` 各钉什么；举一个现行专家例子（路径 + 字段）。
2. **run-lock**：一次 run 的 `resources[]` 里 `version`、`contentManifestSha256`、`dependencies[].source`（`kind` / `path` / `sha256`）如何生成；`selection`、`execution`、`input.files`、`expandedGraphSha256` 等字段的角色。
3. **续跑校验**：`wf-kernel verify`、runner 的 `VERSION_CONFLICT` / `REVISION_CONFLICT`、BP-4“不一致即拒绝”分别在哪个文件、哪个函数里实现；什么条件下续跑被拒、什么条件下允许。
4. **漂移形态**：字节原地覆盖、`current` 指针移动、`tool-lock` 变化、平台 config 换版、`SOURCE.json` 快照标签变化，分别会在锁的哪个字段上体现，是否会触发拒绝。
5. **当前已知的漂移**：用户 2026-12-10 明示的“六个技能旧哈希已变”在锁上如何呈现；哪些旧 run 已无法续跑；不得把它们重新定义为缺陷。

输出格式：一条从“专家发布”到“run 落盘”再到“续跑判定”的字段流；每个判定点带 `路径:行号` 证据；最后列“新边界若要可续跑，至少必须钉住的字段清单”（只列事实来源，不做设计）。

## Answer

（research，2026-12-10；只读实勘，未执行 run）

### 1. 专家锁 → manifest

- `agent/software-engineer/versions/1.8.2/tool-lock.json:2` 是 `ai-tool-lock/v2`：`skills` 13 条精确版本、`workflows.se-pipeline:1.3.0`、`packs` / `profiles` 为空。
- `agent/agent-team/versions/1.0.4/tool-lock.json:2` 是 `ai-tool-lock/v1`：只有 `workflows.team-group:1.0.4`，无 `profiles` 键。
- `manifest.json:8` 用 `"toolLock":"tool-lock.json"` 绑定；`repo-lint 0.8.1` 在 `scripts/repo_lint.py:944-946,957-959,582-640` 做存在性、schema（v1/v2）与依赖解析校验。

### 2. 生成 run-lock

字段流：

1. `resolution.py:24-50` 选版（显式 > 平台 `defaults` > 共享 `current.json`），`source()` 记 `kind/path/sha256`。
2. `resolution.py:62-66` 读 `manifest["toolLock"]` 展开 workflows/skills/packs；`:69-72` 要求 `runnerWorkflow` 在锁内；`:102-110` 用 `profiles` 对平台能力。
3. 每个闭包行在 `:156` 变成资源：`key,kind,id,version,path,manifestSha256`（manifest 文件哈希）、`contentManifestSha256`（`SHA256SUMS` 哈希）、`resolvedFrom`、`dependencies[]`（`:142-145`，`source{kind,path,sha256}` 是锁定它的 tool-lock / 依赖 manifest 哈希）。
4. runner 行 `:157-162`、contracts 行 `:175-179`、环境行 `:200-212`、`selection` `:215-216`。
5. `engine.py:1075-1101` 生成 `input.files[]`（path/sha256/size）与 `parametersSha256` / `manifestSha256` / `snapshotSha256`；`:1131-1156` 生成 `execution`（stages、rigor、gated/frozen、execPath、scenario、`expandedGraphSha256`、contextSkills、contextBudget）；`:1157-1158` 校验并写锁。
6. `run-lock.schema.json` 要求的顶层字段：`schemaVersion,recordType,runId,parentRunId,platform,createdAt,runRoot,canonicalization,selection,resources,input,execution`。

### 3. 续跑到底校验什么

- runner 的 `verify()` 在每次 `status/next/submit/stop` 进入（`engine.py:1336`；写者租约 `:1372`），比对：
  - 锁哈希 vs `state.lockSha256`（`:1211`）；
  - runner 行路径 vs 当前 runner/config（`:1213-1216`，`VERSION_CONFLICT`）；
  - scanner（`workflow:repo-lint`）路径（`:1217-1218`，`VERSION_CONFLICT`）；
  - 输入快照文件（`:1219`）；
  - 已完成输出与门禁证据（`:1220-1221`）；
  - 每个发布资源的 `manifestSha256` / `contentManifestSha256`（`:1224-1226`，`HASH_MISMATCH`），再做逐文件 `SHA256SUMS` 完整性（`:1227-1230`）；
  - 环境快照文件哈希（`:1231-1232`）。
- `plan()`（`:1255-1277`）再比 contracts 代际（`VERSION_CONFLICT`）、重算 `expandedGraphSha256`（`VERSION_CONFLICT`）、`plan.json` 字节一致（`HASH_MISMATCH`）。
- `REVISION_CONFLICT` = 状态修订过期（`:1373-1374`）、已有受管尝试在跑（`:1409,1436`）、或另一 OS 写者（`runtime_core.py:252-258`）。
- **`wf-kernel verify` 不是 run-lock 校验器**：`kernel.py:1029-1048` 只比项目状态里的选择摘要与交接包的 `selectionSha256` + 修订单调性；`cmd_status` 只是给可续跑性打标签（`:524-535`）。

**续跑不复检的项**：

- `selection.agent/workflow` 与当前指针 / 平台默认值；
- `resolvedFrom` 与 `dependencies[].source.sha256`（旧 tool-lock 哈希只记录，不重算）；
- 平台 config 文件本身（`capabilitiesSha256` 只在 `reports/prepare-diagnostics.json`，`engine.py:1163`）；
- `SOURCE.json` 的 `snapshot` 字符串；
- 技能正文只经 `manifest.json` 与 `SHA256SUMS` 间接覆盖，不单独比。

### 4. 漂移形态

| 漂移 | 锁上表现 | 续跑结果 |
| --- | --- | --- |
| 技能字节原地覆盖 | `contentManifestSha256` 变；若 `SHA256SUMS` 未重算，逐文件校验也失败 | `HASH_MISMATCH`（`engine.py:1225-1230`）→ 拒绝 |
| `current.json` 指针移动 | 锁不变（仍钉旧 path/version） | 旧 run 不受影响；新 run 解析新指针（`resolution.py:46-47`）→ 不拒绝 |
| `tool-lock` 原地改 | agent 的 `manifest/contentManifestSha256` 变；`dependencies[].source.sha256` 只记录 | 原地改 → `HASH_MISMATCH`；发新版本 → 旧 run 保持旧锁 |
| 平台 config 换版 | runner/scanner 路径变 → `VERSION_CONFLICT`；contracts 代际变 → `VERSION_CONFLICT`；config 文件本身不入锁 | 会拒绝，但只能看见路径/代际，看不见 config 字节 |
| `SOURCE.json` 标签改 | 若未重算 `SHA256SUMS` → 完整性失败；若重算 → `contentManifestSha256` 变 | 拒绝；`snapshot` 字符串从不被解析 |

### 5. 已接受的六个技能漂移

- 工作树 diff 显示六个已发布 `1.0.0` 被原地重写：`tool/skills/{matt-domain-modeling,matt-grilling,matt-prototype,matt-research,matt-setup-matt-pocock-skills,matt-wayfinder}/versions/1.0.0/SKILL.md`，并重算了 `SHA256SUMS`（例：`matt-wayfinder` SKILL.md `fee6e1d0…` → `5faf3fc7…`，`manifest.json` 未变）。
- 锁上的表现：`manifestSha256` 不变、`contentManifestSha256` 变 → `engine.py:1225` 的 `HASH_MISMATCH`。
- 实测覆盖 374 个 live + 496 个 archived + 318 个其他 run-lock：**没有一条含 `skill:matt-*` 行**；目前首个显式钉点是 `agent/software-architect/versions/1.0.2/tool-lock.json:12-27`（未跟踪、新）。
- 同形历史样本：`workbuddy/runtime/runs/wfat-20261117-130107-ce8a25/run-lock.json` 钉 `team-group@1.0.0`，其 `contentManifestSha256` 为 `7c89b8cf…`，但盘上 `SHA256SUMS` 已在 2026-11-17 原地重写；用钉住的 runner 0.13.1 续跑会在 `:1225` 失败，用当前 0.13.4 会更早停在 `:1215`。
- 其他 live 不一致样本：`expert-task@1.2.0`（2 run）、`framework-pipeline@1.0.0`（3）、`repo-lint@0.2.1/0.3.0`（13）、`team-sw-dev@1.0.0`（1）。

### 6. 新边界若要可续跑，至少必须钉住（事实清单）

- `selection.{agent,workflow,runner,environment}`；
- 每资源 `key/kind/id/version/path/manifestSha256/contentManifestSha256`；
- `dependencies[].{key,version,source.{kind,path,sha256}}` 与 `resolvedFrom`；
- `input.files[].{path,sha256,size}`、`parameters(+Sha256)`、`manifestSha256`、`snapshotSha256`；
- `execution.{rigor,rigorSource,gated,frozen,execPath,environmentSealed,hostConsent.agreementSha256,maxParallel,resume,scenario,expandedGraphSha256,contextSkills,contextBudget,stages[]}`；
- 信封 `schemaVersion/canonicalization/runId/parentRunId/platform/createdAt/runRoot`；
- `state.lockSha256` 作为可变侧绑定。

**明写的缺口**：`dependencies[].source.sha256`、平台 config 字节、`SOURCE.json` 标签、`selection` 与当前指针的一致性，目前都不在续跑校验里；新边界要把“哪些必须补进校验、哪些明确不比”写成决策，不能默认 kernel `verify` 已经覆盖。
