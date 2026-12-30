# 专家团质量门外部只读审计脚本集

本目录存放 3 个参数化、外部只读审计脚本、外置 JSON Schema（`schemas/`）及其单元测试（非架构核心、非引擎门禁、不进任何团队封存树、零团队名硬编码）。

> **四条醒目提示**
> 1. **`g9_receipt_check.py` 没有 `--report-only` 参数**：只有 `--enforce` 开关（不传 `--enforce` 即默认 report 模式；传 `--report-only` 会被 argparse 拒退 `rc=2`）。report 模式输出 `mode: "report"`、`gateVerdict: "REPORT_ONLY"`、`completed: true`（不含顶层 `ok`/`pass`/`passed`/`gatePass`）；**即使 `failures` 非空，`rc` 也为 `0` 且 `completed` 也为 `true`**！仅参数缺失或文件/JSON 异常返回 `rc=2`。汇报时必须：① `rc==2` 判 **`G9=ERROR`** 暂停交人；② `rc==0` 查 `failures`，空数组写「G9 各项检查通过（当前为 `REPORT_ONLY` 观察模式，非强制门禁拦截）」，非空必须如实列出失败码，**绝不可把 `REPORT_ONLY` / `completed:true` 冒充门禁通过**。
> 2. **G9 stage 模式必须在子 run `WORK` `submit` 成功之后调用**：脚本从 `state.json.completed` 中查最新 `WORK` 条目并校验 `outputs` 里的 `evidence/WORK/<attempt>/skill-receipt.json`；在 `WORK` `submit` 前调用必误报 `RECEIPT_NOT_IN_WORK_OUTPUTS`。
> 3. **`gate_audit.py` 既无 `--report-only` 也无 `--enforce`**：分三个子命令挂载——`g3`（`WORK` 产物落盘后、`--workdir` 必传隔离目录）、`review`（仅 `REVIEW` 盲审材料齐备后）、`g10`（`REVIEW` 外层循环每轮 critique 后/提交前，`--rounds-dir` 放隔离目录 `B/g10-rounds/`，用 `--expect-*` 必同传 `--parent-run-dir`）。退出码：`0` = PASS、`1` = 业务未通过/熔断、`2` = 用法或输入错（一律暂停交人）。`budget.maxRepair` 仅展示不参与熔断。
> 4. **`tool/wf-runner/reference_reader.py` 已兼容 flat lock**：支持 `{kind, id, sha256}` 锁定资源（`--resource-key kind:id` 或 `--resource-kind`/`--resource-id` 搭配 `--resource-root`/`--tool-root`/`--agent-root`）并保留 legacy lock 兼容，输出 `ai-reference-read/v1` 辅助回执；从菜单按需发现但未锁定的技能卡仍统一走 `skill-receipt.json` 的可选 `catalogLoaded` 四字段（`id`/`sha256`/`purpose`/`evidenceQuote`，不含本机绝对路径 `path`）。

## 1. 外置 JSON Schema（`schemas/`）

- `schemas/stage-skills-v1.schema.json`：`ai-team-stage-skills/v1`（保留兼容，含 `len<=2` 约束）。
- `schemas/stage-skills-v2.schema.json`：`ai-team-stage-skills/v2`（按 `(stage, scenario)` 声明 `expectedRequired`/`expectedAllowed`，未命中回落 `defaultScenario` 默认 `standard`；无 `stage-skills.json` 的团队被 `team_spec_lint.py` 正常跳过）。
- `schemas/skill-receipt.schema.json`：`ai-skill-receipt/v1`（必填 4 键 `schema`/`stage`/`appliedSkills`/`skippedSkills`，可选 `catalogLoaded[]`）。
- `schemas/host-invocations-v1.schema.json`：`ai-host-invocations/v1`（`disable-model-invocation: true` 技能显式宿主调用 sidecar，零团队名硬编码）。

## 2. 脚本与 CLI 参数

| 脚本 | 必选参数 | 可选参数 |
|---|---|---|
| `team_spec_lint.py` | `--team-root <team-root>`、`--target-list <targets.json>` | `--skip-stage-skills`、`--baseline-json <hashes.json>`、`--team-graph <path>`、`--report <out.json>` |
| `g9_receipt_check.py`（阶段） | `--run-dir <child-run>`、`--expected-stage <STAGE>`、`--expected-parent-run-id <pid>`、`--child-run-lock-sha256 <64hex>`、`--stage-skills <stage-skills.json>` | `--enforce`、`--catalog-snapshot <path>`、`--team-root <dir>`、`--skills-root <dir>`（隔离 run 下传 `<agent_root_store>/skills`）、`--host-invocation-log <path>`（可重复，禁 `--report-only`） |
| `g9_receipt_check.py`（汇总） | `--closure`、`--parent-run-dir <parent-run>`、`--child-run-dir <child-run>`（可重复） | `--closure-candidate <cand.json>`、`--enforce` |
| `gate_audit.py g3` | `--work-output <output.json>`、`--script <check.py>`、`--workdir <isolated-dir>` | `--report <out.json>` |
| `gate_audit.py review` | 按需组合 `--blind-pack-dir`+`--blind-manifest`（可配 `--critique`）、`--must-verify-file`+`--reconciliation-file`、`--fanout-output`+`--runs-root`+`--expected-parent-run-id` | `--expected-impl-root`、`--snapshot-before`+`--snapshot-after`、`--report` |
| `gate_audit.py g10` | `--team-root <team-root>`、`--rounds-dir <isolated-rounds-dir>` | `--parent-run-dir`、`--expect-uncommitted`/`--expect-committed`、`--out-escalation-card`、`--report`、`--evidence-base-dir` |

## 3. 示例命令（占位参数）

```powershell
python -B 测试集/team-quality-gates/team_spec_lint.py --team-root <team-root> --target-list <targets.json> --baseline-json <hashes.json>
python -B 测试集/team-quality-gates/g9_receipt_check.py --run-dir <child-run> --expected-stage <STAGE> --expected-parent-run-id <parent-id> --child-run-lock-sha256 <64hex> --stage-skills <stage-skills.json>
python -B 测试集/team-quality-gates/gate_audit.py g10 --team-root <team-root> --rounds-dir <isolated-rounds-dir>
```

## 4. `catalogLoaded` 四字段与诚实边界

- `id`：仓内技能目录名（与菜单 `<id>` 一致，唯一对账主键）；
- `sha256`：该技能 `SKILL.md` 完整 64 位小写 hex sha256（照抄菜单 `<sha256>`）；
- `purpose`：一句话非空用途说明；
- `evidenceQuote`：摘自该卡 `SKILL.md` 非 frontmatter 正文的连续原文片段（去首尾空白后 ≥ 20 字符，且不得仅命中菜单 `name`/`description`）。
- 诚实边界：能机械证明「卡属钉版菜单、锁后未篡改、上下文出现了该卡正文原文片段」，不夸大为密码学意义上的注意力证明。

## 5. 主要 Failure Code 表

- **`team_spec_lint.py`**：`STAGE_SKILLS_INVALID`（`--team-graph` 三方一致/缺失/重叠/`coreSkill`/`dmi` 失败均归此码，细分名写 `details.teamGraphErrors`）、`TARGET_SKILL_NOT_FOUND`、`TARGET_SKILL_AMBIGUOUS`、`BASELINE_ENTRY_MISSING`、`C_ORIGINAL_BYTES_CHANGED`、`MANIFEST_CHANGED`、`CARD_OVER_500_LINES`、`FRONTMATTER_INVALID:*`、`SIX_H2_INVALID`、`REFERENCES_NOT_FLAT_MD`、`REFERENCES_INDEX_MISMATCH`、`REFERENCES_SECTION_EMPTY_INVALID`、`SCRIPTS_INDEX_MISMATCH`、`SCRIPTS_INDEX_INCOMPLETE`、`SCRIPTS_SECTION_EMPTY_INVALID`（`rc=2`：`BASELINE_REQUIRED_FOR_C`）。
- **`g9_receipt_check.py`**：`RECEIPT_NOT_IN_WORK_OUTPUTS`、`RECEIPT_HASH_MISMATCH`、`RECEIPT_FORMAT_INVALID`、`RECEIPT_STAGE_MISMATCH`、`SKIPPED_REASON_INVALID`、`APPLIED_SKIPPED_OVERLAP`、`APPLIED_NOT_IN_CONTEXT`、`CONTEXT_NOT_ACCOUNTED`、`REQUIRED_SKILL_NOT_APPLIED`、`SKILL_NOT_DELIVERED`、`UNEXPECTED_CONTEXT_SKILL`、`CATALOG_SNAPSHOT_INVALID`、`CATALOG_SKILL_NOT_IN_MENU`、`CATALOG_HASH_MISMATCH`、`CATALOG_OVERLAP_CONTEXT`、`CATALOG_OVERLAP_RECEIPT`、`CATALOG_SKILL_FILE_MISSING`、`CATALOG_DISK_HASH_MISMATCH`、`CATALOG_EVIDENCE_QUOTE_MISMATCH`、`CATALOG_NOT_MODEL_INVOCABLE`、`STAGE_NOT_IN_STAGE_SKILLS`、`SCENARIO_FALLBACK_FORBIDDEN`、`PARENT_RUN_ID_MISMATCH`、`CHILD_RUN_LOCK_SHA_MISMATCH`、`CLOSURE_CONTEXT_SKILLS_MISMATCH`（`details.scenarioFromLock` 记录回落前锁内原值）。
- **`gate_audit.py`**：`G3_CHECK_FAILED`、`G2_*`、`G8_*`、`G10_*`。

## 6. 卡片第 6 格书写禁忌

- 无 `references/` 或 `scripts/` 子目录时，第 6 格固定写 `- \`references\`：无` 与 `- \`scripts\`：无`（反引号内不带斜杠）。
- 严禁在卡片正文任意位置写出以反引号包裹的 references 或 scripts 示例假路径。

## 7. 运行测试

```powershell
python -B -m pytest -p no:cacheprovider 测试集/team-quality-gates/test_checks.py
```
