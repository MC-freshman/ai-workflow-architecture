# environment-probe 0.1.0

环境环的探测与漂移检测资源（P 表 P7 / P8 / P8b / P8c，2026-12-11）。
Python 3.9 stdlib，无新增依赖；所有写入只落平台私有环境侧，不写共享区。

## 契约来源

- `docs/wayfinder-architecture-usability/P表-环境环实施-20261211.md`（P7–P8c 判据）
- `docs/wayfinder-architecture-usability/issues/decision-requires-键名与比较语义.md`
  （`requires` 精确 `id@version`；版本差异只记 notice；能力缺失才 blocking）
- `runtime-contracts 1.7.0`：`environment-snapshot.schema.json`（`domainProfile.requires`）、
  `error-envelope.schema.json`（`ai-run-error/v2.1`、`reason` 8 项）
- 地图 #1 T7：probe 5 键、不记项、三处触发、两道检测、漂移记录 5 键

## 命令

从本版本目录运行 `python -B -m environment_probe <command>`：

| 命令 | 作用 |
|---|---|
| `probe --trigger session-start\|run-start\|pre-upgrade` | P7 采集一条 5 键 probe；落 `<state>/probe/current.json`，旧 current 转上一份 |
| `diff` | P8 规则道：上一份 vs 当前 probe，出 1 条漂移记录（`impact` none/notice/blocking） |
| `model` | P8b 模型道：预期（requires + run-lock 钉版 + 环渲染产物）vs 当前 probe；只报不改 |
| `rerender --spec` | P8c 自动重渲染试行：确定性渲染自动、产物标试行、保留上一份 |
| `reprobe` | P8c 补探核实试行：失败只记事件，不拒 run |
| `action --kind reselect\|skip\|fix-environment\|stop --approver --reason` | P8c 四审批动作记录（可 `--run-dir` 进 run 包） |
| `status` | P8c 状态查询：本机最近 1 条漂移 |

通用参数：`--state-dir`（默认 `~/.environment-probe`，可用 `ENVIRONMENT_PROBE_STATE`；
路径含 `share` 一律拒绝——工具不写共享区）、`--fixture`（固定输入，测试用）、`--now`（固定时间）。
输出固定 UTF-8，机器可读 JSON。

## probe 的 5 键（P7）

```json
{
  "capturedAt": "2026-12-11T10:00:00+08:00",
  "harness": "qoder@1.2.3",
  "native": ["skill:repo-lint@0.3.0"],
  "interpreters": {"python": "3.9.13"},
  "mcp": {"playwright": "ready@1.0.0"}
}
```

不记：能力声明、`platform`、解释器可用性、`schema`、绝对路径、模型。出现第 6 个键或绝对路径即拒收。
probe 不给 run 证据、不进项目状态（T6/T7 边界）。

## 漂移记录（P8）

5 键 `detectedAt / comparedTo / changes / impact / reason`，`reason` 只在 blocking 出现；
只留最新 1 条（`<state>/drift/latest.json`）；同机首次无上一份 → `firstLook`，不判漂移。
分级：版本差异（精确 `id@version` 比较）只记 notice；能力消失或 mcp 报不可用状态记 blocking。

## 模型道（P8b）

- 只读、只报不改，结论措辞「疑似」并带依据（`requires` / `render` / `run-lock` / `environment`）。
- 能对齐（仅 notice）：单行中文通知 ≤80 字，不刷屏、不是四段式。
- 对不齐：`CAPABILITY_UNAVAILABLE` + `reason`（`probe_failed` / `missing_capability` / `render_failed`），
  只拒该 run，不自动选版、不自动改环境。

## P8c

- 四审批动作记录字段：动作、授权人（`approver`）、原因（`reason`）、记录时间；
  `skip` 记 `unverified`（跳过只记未验证，不记通过）。
- 自动重渲染：确定性 spec 才自动；manifest 带 `trial: true`；上一份写
  `render-manifest.previous.json` 保留可回退；失败 `reason=render_failed` 且上一份不动。
- 补探核实：失败写 `events/reprobe.jsonl`，退出码 0，不拒 run。
- `status`：列出本机最近 1 条漂移。

## 状态目录布局（平台私有）

```
<state>/
  probe/current.json  probe/previous.json
  drift/latest.json
  render/render-manifest.json  render/render-manifest.previous.json  render/<artifacts>
  actions.json                    # 无 run 包时的审批记录
  events/reprobe.jsonl
```

## 自测

```
cd versions/0.1.0
python -B -m unittest discover -s tests -t . -p 'test_*.py'
```

覆盖：探一次 → 改输入再探 → 产生 notice 记录 → 只留 1 条 → 首次不判漂移 → 模型道对齐输出通知；
另含 blocking/reason、probe 失败、渲染失败、四动作、重渲染保留上一份、补探只记、状态查询。