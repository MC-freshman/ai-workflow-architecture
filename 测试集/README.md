# <workspace-root>\测试集

架构相关测试的集中存放处。**2026-11-30 经用户授权设立**，用于把散在 `<platform>/runtime/tmp/4.0.0-*` 的验证脚本收拢成一处可查目录。

## 一、怎么跑

解释器统一用本平台环境：

```bash
<workspace-root>\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe -B <脚本>
```

跑之前先设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONDONTWRITEBYTECODE=1`。全部脚本**只读或只写本机临时区**，不写共享仓、不改平台配置。

## 二、清单

| 目录 | 脚本 | 验的是什么 | 对应 r1 段 |
| --- | --- | --- | --- |
| `p2` | `test_deadlock.py` | REVIEW 死锁：1.0.4 读不到 REVIEW 输出、候选能读到；含回归与负例 | ⑨ ⑩ |
| `p5` | `resolve4.py` | 4.0 选版判定树十例（显式/策略/锚点/默认 + 四类拒绝 + 确定性） | ⑯ |
| `p5` | `probe_closure.py` | 真实 `Contracts/Resolver` 两端业务闭包比对（codex vs workbuddy） | ⑰ ⑱ |
| `p6` | `project_state.py` | 项目状态：init/checkpoint/read/commit/handoff + 独占锁 | ⑲ ⑳ ㉑ ㉖ |
| `p6` | `race_test.py` | 两进程同期望修订争用 | ㉖ |
| `p7` | `handoff.py` | 双进程交接：写端出基线 sha、读端校验、篡改即拒 | ㉕ |
| `p7` | `run_entry_check.py` | 入口技能检查包装器（捕获 stdout） | ㉔ |
| `p9` | `history_probe.py` | 历史 run 四类判定（可读/可恢复/需迁移/受阻）+ 停止护栏 | ㉗ ㉘ |
| `p10` | — | 网关调用只有请求 JSON，无脚本；见 r1 ㉙–㉜ | ㉙–㉜ |
| `p11` | `scan_configs.py` | 六端重复选版字段与漂移盘点 | ㉝ ㉞ |
| `audit` | `check_bundle.py` | 候选单入口：两项检查一次跑完并落 sha | ㊱ |
| `audit` | `apply_bp345.py` | BP-3/4/5 子款补落（一次性改写，非测试） | ㊲ |

## 三、与临时区的关系

- 本目录是**规范存放处**，后续新增测试只写这里。
- `<platform>/runtime/tmp/4.0.0-*` 里的同名文件是**当时那次运行的现场快照**，r1 段落引用的路径指向它们；**不删、不改**，避免已写证据失效。
- `4.0.0-p4` 下的 `apply_bp.py`、`apply_agents.py` 是正本与入口的一次性改写脚本，不是测试，留在原处。

## 四、边界

- 这些脚本验证的是**候选设计**，不代表架构 4.0.0 已完成；完成判定见 `versions/架构4.0.0-多阶段实施方案-20261130.md` §5.0 与 C §14。
- 任何脚本都不得用于真实项目数据或已安装软件本体。

## 五、统一入口（4.0.0 L0–L3）

范围为 **L0–L3 + ADV 对抗层**；入口/平台 L4 仍不做。两个入口都只读盘面，**只有 `--apply` 才写证据**，证据只落 `runtime/tmp`。

### 5.1 P0 复判：`4.0.0/gap_check.py`

```bash
python 4.0.0/gap_check.py --all
python 4.0.0/gap_check.py --gap P0-1 --gap P0-3
python 4.0.0/gap_check.py --all --dry-run   # 本脚本始终只读，dry-run 仅显式声明
```

输出 `{gap, status: pass|open|not-applicable, evidence[], remediation}`；**退出码 0 仅当全部被请求项为 pass 或 not-applicable**。七项判据以盘面事实为准（config/current/文件内容），不采信文档自述。

### 5.2 分层测试：`4.0.0/run_all.py`

```bash
python 4.0.0/run_all.py --layer L0 --dry-run
python 4.0.0/run_all.py --layer L0 --apply --out <workspace-root>\workbuddy\runtime\tmp\4.0.0-tests-<UTC>
```

- 默认 dry-run：只打印用例计划，不建目录、不写盘。
- `--apply`：写 `<out>/<layer>/<caseId>.json` 与 `<out>/summary-<layer>.json`；缺省 `<out> = <workspace-root>\workbuddy\runtime\tmp\4.0.0-tests-<UTC时间戳>`。
- 用例状态：`pass|fail|blocked|not-run`；有 `fail` 退出码 1。
- 每条证据含脚本与输入文件的 sha256。

| 层 | 用例数 | 内容 |
| --- | --- | --- |
| L0 只读基线 | 4 | 三仓 current 指针 semver；六端 config 路径存在；`share/projects`+`share/memory`；六端 `bridge.json` 可解析 |
| L1 内核协议 | 3 | `kernel.py select --end doubao` 正例；未知 ident 负例（非 0）；`kernel.py status` 只读 JSON |
| L2 项目状态 | 3 | `init→record→read`（`--state-root` 语义）；`STALE_REVISION` 负例；`ROSTER_INVALID` 负例 |
| L3 团队图 | 3 | map 的 workflowId/Version 对 team current；map agents ⊆ `peer-lock`；plannedStages 含 INTAKE/CLOSURE |

L2 的状态根固定落在 `<out>/L2/_state/`，不写 `share/projects`。脚本自包含，不复制/改写 `p2`、`p5`、`p6` 等既有脚本。

## 六、P0 现状（2026-12-02 实测）

| 项 | 状态 | 依据 |
| --- | --- | --- |
| P0-1 文档滞后 | pass | `AGENTS.md`、`HANDOFF.md`、`AI_ARCHITECTURE_SYSTEM_PROMPT.md` 均已同时含 4.0.0 与当前 wf-runner `0.13.4`；`架构4.0.0.md` 已不写“实施未开始” |
| P0-2 选版链 | pass | `wf-kernel current=1.0.4`；六端 config 可解析，runner `0.13.4` / contracts `1.6.0` / scannerRelease `0.8.1` 路径均存在 |
| P0-3 配置重复面 | pass | 六端根 `bridge.json` 与 config 已对齐 runner `0.13.4` / scanner `0.8.1`；`codex/dsh/workbuddy` 的 `bridge/bridge.json` 影子副本已同批同步（2026-12-02，前后副本与 sha 见各端 `runtime/maintenance/20261202-repolint-081/`） |
| P0-4 项目状态/策略路径 | pass | `share/projects` 存在、65 个 state.json 可解析；kernel 1.0.4；`--state-root` 在 `kernel.py`，`owners` 由同版本 `project_state.py` 实现 |
| P0-5 旧路径退役 | **not-applicable** | `versions/anchor.json` 仍有 8 处活消费者（`architecture-manager/src|scripts|test`）；退役前提不成立，需独立项目改造消费者 |
| P0-6 repo-lint 采纳 | pass | 共享 `repo-lint current=0.8.1`；六端 config `scannerRelease` 均为 `0.8.1` |
| P0-7 未登记根目录 | pass | 三处治理文本均含 `share` 与 `测试集` |

复判命令与逐项证据：`python 4.0.0/gap_check.py --all`；终次证据见
`<workspace-root>\workbuddy\runtime\tmp\4.0.0-final-tests\`（`gap-check-all.json` + `L0/`…`L3/` 与 `summary-L*.json`），
首次运行快照保留在 `<workspace-root>\workbuddy\runtime\tmp\4.0.0-tests-20261202T220500Z\`，不删不改。

## 七、ADV 对抗层（2026-12-02 新增，bug hunting）

目标是用负例、越界与损坏输入找真实缺陷，不追求全绿。**ADV 的 fail 表示发现缺陷，不是测试脚本自身错误**；缺陷逐条登记在 `versions/缺陷状态簿.json`。所有探针只在临时根内构造并清理，不碰 `share` 与平台真实状态。

```bash
python 4.0.0/run_all.py --layer ADV --apply --out <workspace-root>\workbuddy\runtime\tmp\4.0.0-adv-<日期>
```

| 用例 | 目的 | 修复前结果 |
| --- | --- | --- |
| ADV-01 | `wf-kernel ENDS` 与六端 config 的 runner/contracts/scanner 对比 | **fail → D-187**（scanner 仍 0.7.0/0.7.2，config 已 0.8.1） |
| ADV-02 | 项目 id `../` 是否越出状态根 | **fail → D-188**（在根外创建 state.json） |
| ADV-03 | `memory-check` 的 index 路径 `../` 是否读库外 | **fail → D-189**（读到库外并返回 OK） |
| ADV-04 | 未登记进 index 的额外页面是否被检出 | **fail → D-190**（orphan 页面漏报） |
| ADV-05 | index `pages` 结构错误是否干净失败 | **fail → D-191**（AttributeError 栈） |
| ADV-06 | 项目 `state.json` 损坏时 `kernel status` 是否干净失败 | **fail → D-192**（JSONDecodeError 栈） |
| ADV-07 | `commit.lock` 被占用时是否报 `LOCK_BUSY` | pass |
| ADV-08 | `team-group 1.2.0` 的 peer 映射与 `parentOutput` 提取 | pass |

修复前读数：**2 pass / 6 fail**；6 条已登记缺陷簿 D-187–D-192。修复后（`wf-kernel 1.0.5`）：**8/8 pass**，证据
`<workspace-root>\workbuddy\runtime\tmp\4.0.0-adv-after-fix\summary-ADV.json`；修复前证据保留在
`<workspace-root>\workbuddy\runtime\tmp\4.0.0-adv-20261202\ADV\` 与同目录 `summary-ADV.json`。

## 八、最小复现（D-187–D-192）

```bash
python 4.0.0/repro/repro_all.py --out <workspace-root>\workbuddy\runtime\tmp\4.0.0-repro-<日期>
python 4.0.0/repro/repro_D189.py --out <workspace-root>\workbuddy\runtime\tmp\4.0.0-repro-<日期>
```

退出码口径：**0 = 复现成功（缺陷仍在）**，1 = 未复现（可能已修或环境不符）。脚本只写 `runtime/tmp`，每个探针在独立临时根内构造并保留证据。

| 缺陷 | 复现脚本 | 触发 | 实际观察 |
| --- | --- | --- | --- |
| D-187 | `repro_D187.py` | 对比 kernel ENDS 与六端 config | 六端 scanner 为 0.7.0/0.7.2，config 为 0.8.1 |
| D-188 | `repro_D188.py` | `init("../escape-relative")`、绝对路径、`..` | 三种都在状态根之外创建 state.json |
| D-189 | `repro_D189.py` | index 路径 `../outside-secret.txt` 与绝对路径 | 均读到库外文件并返回 `OK` |
| D-190 | `repro_D190.py` | index 未登记 `notes/orphan.md` | 仍返回 `OK` |
| D-191 | `repro_D191.py` | `pages` 写成对象 | `AttributeError: 'str' object has no attribute 'get'` 栈 |
| D-192 | `repro_D192.py` | `{not-json` 与 `[]` 两种 state | JSONDecodeError / `'list' object has no attribute 'get'` 栈 |

连续两轮实测：**run1 6/6、run2 6/6**，缺陷顺序与复现状态一致；证据：
`<workspace-root>\workbuddy\runtime\tmp\4.0.0-repro-run1\summary.json` 与 `...\4.0.0-repro-run2\summary.json`。

修复后（`wf-kernel 1.0.5`）复跑：**0/6**（六个脚本均退出 1，表示未复现）；证据：
`<workspace-root>\workbuddy\runtime\tmp\4.0.0-repro-after-fix\summary.json`。同一脚本可用作修复回归判据。
