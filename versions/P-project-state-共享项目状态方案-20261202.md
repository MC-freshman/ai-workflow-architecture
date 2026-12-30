# P-project-state — 共享项目状态方案（2026-12-02）

> 状态：**已实施（P1–P4，2026-12-02；执行记录见 §8）**。本文保留设计与 P 表原文，不再作为待批提案。
> 上位：`versions/架构基本原则.md`（BP-1~BP-7）。BP-4"用户指定共享路径"与 BP-1"新增一级目录须授权+审计"是本方案的两条依据；`<workspace-root>\share` 已由用户 2026-12-02 指令授权并预建。
> 判据来源：sw-dev 团队 run `wfat-20261202-165742-d336e0`（INTAKE/FANOUT_1/SYNTHESIS/ARCHITECT 四阶段完成，方案口径后 stopped）；架构契约见 [ARCHITECT output](../workbuddy/runtime/runs/wfat-20261202-165742-d336e0/evidence/ARCHITECT/1/output.json)。

## 0. 解决什么

用户高频用法是**多客户端对同一项目直接开工、不走交接**。现状 `project_state.py` 的 owner 单端模型使第二端必被 `UNAUTHORIZED` 拒；改走 handoff 又把高频动作变成强制仪式。本方案把项目状态收敛为共享侧单一副本：所有端读写同一 `state.json`，一致性由乐观并发与名册机制从结构上保证。

## 1. 现状盘点（实测）

| # | 事实 | 出处 |
| --- | --- | --- |
| F1 | `project_state.ROOT` 硬编码 `workbuddy/runtime/tmp/4.0.0-p6/projects` | project_state.py:16 |
| F2 | owner 单端：init 设 owner=actor，checkpoint/commit/record/handoff 四处 `actor!=owner → UNAUTHORIZED` | project_state.py:78-79, 128-129, 169-171 |
| F3 | 并发保护已实现：`STALE_REVISION`（expected_rev 校验）、`LOCK_BUSY`（O_CREAT\|O_EXCL 锁）、`os.replace` 原子提交 | project_state.py:30-34, 130-131, 143-153 |
| F4 | `handoff()` 血缘交接已实现（lockSha256/done/remaining） | project_state.py:195-220 |
| F5 | `kernel.POLICY_PATH` 硬编码 workbuddy p12 policy.json；guard 白名单语义（只读拒→写区放→其余拒） | kernel.py:593, 611-620 |
| F6 | 统一委托：八端 skills 全指 workbuddy 宿主，runs 全落 workbuddy/runtime/runs | 各端 SKILL.md |
| F7 | `<workspace-root>\share` 已建（`memory/`、`projects/` 空目录），**未登记**进 AGENTS.md/系统提示词/HANDOFF 三处一级目录清单 | 2026-12-02 实测 |
| F8 | `collect_artifacts` 已把 evidence 产物摘要（path+sha256+size）收进检查点——跨端可读载体现成 | project_state.py:62-73 |
| F9 | 缺陷账 open=2：D-185（peer 角色映射）、D-186（complete-peer 信封 schema）——影响团队驱动，不影响本方案内核改动 | versions/缺陷状态簿.json |

## 2. 设计

### 2.1 落点与布局

```text
<workspace-root>\share\
├─ projects\          ← 项目状态单一权威副本（本方案）
│   └─ <pid>\
│       ├─ state.json  （schema project-state/v0.1：新增 owners 名册）
│       └─ commit.lock
└─ memory\            ← 共享记忆库（另见 P-share-memory，目录隔离互不串写）
```

- 状态文件保持 `project-state/v0` 结构，**新增** `owners` 数组与 `roster` 事件记录；`rev`/`checkpoints`/`records`/`handoffs` 语义不变。
- run 产物不进 share：各端 run 落本端 `runtime/runs`（用户裁决"各自走自己的 run"）；检查点只收产物**摘要**（F8），他端读状态即得，全程不触他端 runtime。

### 2.2 owner 自助名册（核心改动）

- `state.owners = [端名...]`（合法端 = 六端 + qoder-cn/trae 等已登记委托端）。
- 名册内任意端可 `record/commit/checkpoint/handoff`；名册外**合法**端首次写入自动加入并记 `roster` 事件（自助加入制，不设管理员审批）；非法端名拒 `ROSTER_INVALID`。
- `STALE_REVISION` / `LOCK_BUSY` / 原子提交全部保留——两个客户端同时开工的裁决依据。

### 2.3 kernel 1.0.3（新版本目录 + 切指针，1.0.2 字节零改动）

| 改动 | 语义 |
| --- | --- |
| `--state-root` | 全命令参数化，默认 `<workspace-root>\share\projects`；省略用默认，不回退旧路径 |
| owner → 名册 | 见 2.2 |
| `--policy` | 参数化 `POLICY_PATH`，默认仍 workbuddy policy.json，为按端策略留位 |
| 记忆命令面留位 | 本版只加只读 `memory-check` 形态位，写路径不实现（记忆库另轮） |

发布形态：`tool/wf-kernel/versions/1.0.3/` + manifest/SHA256SUMS/SOURCE.json + `current.json` 切换。

### 2.4 入口与迁移

- 八端 SKILL.md 重写：runsRoot=本端 config、state=`share\projects`、保留 `[client:<端>]` 标记；旧副本备份 `orig-N/`。
- 存量迁移：workbuddy p6 projects → `share\projects`，逐项目 sha256 复算，`mismatch=[]` 才删源；迁移前备份，旧路径只读保留一轮。
- git：share 整体出白名单（运行态不入库，BP-1 发布态语义）。

## 3. 三轮审计

### R1 可行性审计（设计 ↔ 事实逐条映射）

| 设计 | 依据事实 | 结论 |
| --- | --- | --- |
| 状态单一副本可行 | F1 现路径即单副本，机制已在跑 | pass |
| 名册化可行 | F2 阻断点就是四处 owner 检查，改动局部 | pass |
| 并发保护保留 | F3 机制已实现且经 P8 负例实测 | pass |
| run 分端可行 | F6 各端 config 已含 runsRoot，kernel 已按端读 | pass |
| 跨端可读性 | F8 摘要载体已实现 | pass |
| share 落位可行 | F7 目录已在盘，剩登记义务 | pass |

### R2 最优性审计（三方案对照）

| 维度 | A 本方案（run 分端+状态共享） | B 全分端+强制 handoff | C 维持统一委托 |
| --- | --- | --- | --- |
| 用户用法（多端直接开工） | 天然支持 | 每次先交接，违背习惯 | 支持 |
| 磁盘分布 | run 分摊各端，状态 KB 级集中 | 全分摊 | workbuddy 单点膨胀 |
| BP-2 对等 | run 各端对等，状态为共享载体 | 对等 | workbuddy 宿主特殊角色 |
| 实现成本 | 内核 1.0.3 + skills 重写 + 迁移 | 同左 + handoff 强制化 | 零 |
| 一致性保障 | 结构性（单副本+并发裁决） | 依赖每次交接纪律 | 结构性 |

结论：A 在四个维度无劣势、在"用户用法"与"磁盘"两维最优；B 把成本压给使用习惯；C 与用户裁决相悖。**选 A**。

### R3 风险与负例审计

| 风险/负例 | 动作 |
| --- | --- |
| 两端并发同写 | `LOCK_BUSY` 拒后重试；`STALE_REVISION` 拒后重读——实施轮做并发负例复测 |
| 迁移中途断电 | 原子替换 + 逐项目 sha 复算 + 备份优先，失败回滚到备份 |
| 旧引用漂移 | 1.0.2 与 p6 旧路径只读保留一轮；kernel 不静默回退旧路径 |
| 凭据/私有内容误入状态 | 检查点只收摘要（path/sha/size），不做内容拷贝——负例检查进实施验收 |
| git 白名单误收 share | 白名单排除 + 收口报告核对 `git status` |
| share 成为新单点 | BP-7 备份登记与演练：memory 侧按用户 2026-12-02 裁决推迟至 V2；**项目状态侧保留在 P3**（单一权威副本、不可由他处重建，不随 memory 裁决推迟；若用户要求一并推迟，改一行即生效） |

## 4. 实施 P 表（待批）

| P | 内容 | 档 | 判据 | 停手/回退 |
| --- | --- | --- | --- | --- |
| P1 | 设计冻结 + share 登记三处清单 + BP-1 四项审计落纸（git 白名单排除按 2026-12-02 用户裁决推迟至好用性验证后，见 P-share-memory §7） | T0/T1 | 三处清单含 share；审计四项有结论 | 改文本即可回退 |
| P2 | 发布 `wf-kernel 1.0.3`（--state-root/名册/--policy/记忆留位）+ 指针切换 + workbuddy 冒烟 | T2 | 1.0.2 哈希不变；1.0.3 select/status/record 冒烟过；STALE/LOCK 负例复现 | 回滚锚+旧指针值 |
| P3 | 迁移存量项目到 share + BP-7 备份登记 + 一次真实恢复演练 | T2 | 迁移 mismatch=[]；演练复算一致 | 备份整目录还原 |
| P4 | 八端 SKILL.md 重装（runsRoot 分端 + state 指 share）+ 逐端 select/status 冒烟 + 治理文本回写 + git 提交 | T1/T2 | 八端冒烟 PASS；跨端双写负例（A 写 B 读同 rev）通过 | orig-N 整批复制回去 |

**等待型观察项**（归维护期）：按端 guard 策略的实际分发、name 册自助加入的审计样本。

## 5. 本方案不做

不做跨机仲裁（BP-4 同机口径）；不在本轮实施任何一步；不动 team-group 的 D-185/D-186（独立修复轮）；记忆库见 P-share-memory。

## 6. 待批事项

1. 批准本 P 表（一次批准，阶段内不逐段批；新增写对象另批）
2. share 目录登记生效（P1 执行即视为登记落地）
3. 远端推送另批（BP-6）

## 7. BP-1 四项审计（P1 落纸，2026-12-02）

| 审计项 | 结论 |
| --- | --- |
| ① 职责边界 | share 只承载**跨端共享的运行态文本**：项目状态（`projects/` 的 state.json + commit.lock）与记忆（`memory/` 的 global.md/wiki/notes/index.json）。不承载已发布资源（归三仓）、不承载平台私有产物（runs/凭据/缓存归平台 runtime）、不承载治理文本（归 versions）。 |
| ② 是否重复现有职责 | 不重复。三仓管"可冻结可发布的资源字节"，平台 runtime 管"平台私有运行产物"，inbox 管"待整理"，share 管"跨端共享的活状态"——此前该职责由 `workbuddy/runtime/tmp/4.0.0-p6` 临时承载，share 是其正式化落点，非新增职责面。 |
| ③ 与既有仓的边界 | 不在三仓内（运行态可变、不可发布）；不在任何平台 runtime 内（BP-4"用户指定共享路径"的合法形态）；与 versions/ 平行、互不引用内部结构；git 白名单默认拒绝式不入库（显式放行才入库，同 `测试集` 先例，本方案按用户裁决推迟显式排除确认至 V2）。 |
| ④ 依赖方向是否成环 | kernel（tool/wf-kernel，共享侧）→ 读写 share；share 不依赖任何平台 runtime、不回写三仓；平台 runtime 的证据以**摘要**（path+sha256+size）单向进 share；无环。 |

**登记读数（P1 判据）**：AGENTS.md §目录清单 / AI_ARCHITECTURE_SYSTEM_PROMPT.md §一级目录 / HANDOFF.md §正式一级目录 三处均含 `share`（2026-12-02 编辑落地，grep 验证见执行记录）。

## 8. 执行记录（P1–P4，2026-12-02，run wfat-20261202-174814-4f2b98）

| P | 判据 | 结果 |
| --- | --- | --- |
| P1 | 三处清单含 share；BP-1 四项审计有结论 | **达成**（§7 落纸；三处 grep 命中） |
| P2 | 1.0.2 字节不变；1.0.3 冒烟过；STALE/LOCK 负例复现 | **达成**（1.0.2 五文件 SHA256SUMS 逐条复算一致；select 六端 OK；run 落 share 默认根；STALE_REVISION / LOCK_BUSY / ROSTER_INVALID 三负例均拒 exit 2；memory-check EMPTY_LIBRARY；guard --policy 生效） |
| P3 | 迁移 mismatch=[]；演练复算一致 | **达成**（64 文件 backup→share 逐 sha 复算 mismatch=0；p-demo4 还原演练 sha 一致；BP-7 登记 `inbox/backup/workbuddy/p6-projects-pre-migration-20261202/MANIFEST.json`） |
| P4 | 八端冒烟 PASS；跨端双写负例通过 | **达成**（21 份 SKILL 重装、备份 `runtime/tmp/p-project-state-p4/orig/`；六配置端 select 全 accepted/OK 且业务闭包一致 `bb148d18a6b5f50f`；跨端证据：workbuddy 写 rev1 → qoder 自助加入写 rev2（roster 事件落盘）→ codex 跨端读到同 stateRev=2；git 本地提交 `b11d5174`，工作树干净，**未推送**） |

**owner 名册放宽的实测证据**：`p-p2-smoke` owners=[workbuddy,qoder]、roster 含 qoder 加入事件（rev 1 时点）；非法端名 `hacker` 被 ROSTER_INVALID 拒。

**边界与登记**：

- `wf-kernel 1.0.3` 新版本目录 + 指针切换；1.0.2 字节零改动（判据见上）。**发布 ≠ 全端采纳**：其余端的 runner/scanner 采纳仍按各自自证。
- run 分端后 `qoder-cn` 委托 qoder、`trae` 委托 doubao（skill 模板内明写）；`.zcode/skills` 与 `doubao/skills` 本就不入 git（白名单外），改动仅盘上生效。
- 误触登记：本轮 step 曾误抓历史 novel run `wfat-v2-193349-968` 签发一张 DRAFT 工单，该 run 属 2026-11-28 登记的 VERSION_CONFLICT 不可停历史 run，未强行处理。
- 待办移交：P-share-memory M1–M4 未启动（用户裁决先验证 memory 好用）；git 推送另批；kernel `memory-check` 已留位待 M4 实装对齐。
