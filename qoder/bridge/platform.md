# Qoder 平台章


> **2026-10-30 读盘现行钉版**：`wf-runner 0.13.1` / `runtime-contracts 1.6.0` / `repo-lint 0.7.0`（本平台 `qoder/bridge/qoder-config.json` 实测）。下方早期段落按日期为历史读数。
> **2026-11-05 现行命名基线**：`versions/架构3.7.0.md`；本页下方早期段落按日期为历史读数。
> 维护者：仅 qoder 会话改本文件。

> **〔2026-09-22 治理口径更正（由 qoder 会话依用户「连平台章一起校订」的一次性授权代为登记；本章任何机检读数一字未改）〕** 三条复述型条款在本章的旧措辞请按此读法：① 凡「数模求解链（`math-solver-chain`）不承接」「交稿级须先确认目标平台已声明并验证」「不要默认转 zcode 交稿」一类句子，保留为**当时的实测快照**，不再是调用规则——用户 09-22 裁决**数模与其它 agentic workflow 等同**，`math-solver-chain` 不再是各平台需声明的能力项，环境需求按 BP-1 §1.6 三选一归属（见 `versions/架构基本原则.md` §9 第 11 条、`invocation-adapters-spec.md` §3.1）。② 凡「跨平台资源仲裁未满足 / 需用户单独授权」，该项自同日起**已从必需项中撤销**：续跑只需「版本一致性校验 + 带 sha256 的可回读交接载体」两项，平台内锁表即正确形态；代价明写在条文里（同一项目被两客户端同时开工不会被发现、会互相覆盖）。③ 判据 harness 的现行合法路径是 `tool/architecture-ops/versions/1.2.0/architecture_ops/invocation_matrix.py`（或本平台自己 `bridge/ops/` 那份）——旧 `zcode\workspaces\agentic-workflow-implementation\` 工作区 2026-09-17 已删除，任何指向它的命令行都跑不通。本节不改动本章任何 baseline 数字；如与本节冲突，**以本平台 baseline 件为准并回改本节**。总框架：[../../HANDOFF.md](../../HANDOFF.md)；架构基线：**现行 [../../versions/架构2.0.0.md](../../versions/架构2.0.0.md)**（配套 `-迁移指南.md` / `-恢复手册.md`；[../../versions/架构1.0.0.md](../../versions/架构1.0.0.md) 为已冻结的上一基线）；接口与判据：[../../invocation-adapters-spec.md](../../invocation-adapters-spec.md) §8 / §9 / §10。

## 状态

**第 5 运行平台**（2026-09-15 经用户决定升格；根级同步见 `../../HANDOFF.md` §一/§三 与 `../../AGENTS.md`）。接入判据仍是规范 §8 的机械验收：**invocation 矩阵第四轮 `PASS 38 / NEEDS-INPUT 0 / EXPECTED 2 / FAIL 0`，退出码 0**（`../runtime/matrix-smoke/qoder-matrix-20260915-r4.json`；补脚本环境与 `profiles.renderer` 之后。前三轮 r1/r2/r3 留档，r3 是共享默认换代后的复跑）。

钉版（本平台自决，不动共享默认）：引擎 `wf-runner 0.6.0`（共享 current 0.5.2）、契约 `repo-lint 0.2.1`、脚本环境 = 本平台自建 WSL2 Ubuntu2204 钉版 venv（`../runtime/wsl-py-env` + 逐文件快照 `script-environment.json`）。历史：09-12 曾因 0.1.1 枚举拒绝而自发自钉 0.1.2 候选，0.2.x 已含 `qoder`，0.1.2 退役留档。

**现行生产面（2026-09-18，收口波 2.0-C）**：上面那段是 **1.0 判据面的历史读数，保留以免回归**；本平台**当前**生产三件已切到完整 2.0 栈——`qoder-config.json`（`b953ada7…`）= `wf-runner 0.7.6` + `contracts runtime-contracts/1.1.0` + `scannerRelease repo-lint/0.3.0` + `executionBackend`（`bridge/backends/wsl2-ubuntu.json`，含用户单独授予本平台的 D04 只读绑定 `tool`+`agent`）+ `projectWriteRoots` + peer 两键；`capabilities.json`（`e5d31985…`）= 13 checks 含 `peerDispatch` + 双 `permissionAdapters` + `ai-platform-descriptor/v2`（peer 面 mediated），**顶层不填 `permissions`**（见规范 §9 权限声明）；`bridge.json`（`3c5ae9cb…`）新增平台作用域 `defaults.workflowVersions["repo-lint"]=0.3.0`。**按最终字节复验 14 份证据 / 219 项机检全绿**，矩阵生产面 `PASS 38 / NEEDS-INPUT 0 / EXPECTED 0 / FAIL 1`（唯一 FAIL = `repo-lint@0.2.1` 那格，根因缺陷③）。**共享 `current` 三项未动**（`wf-runner 0.5.2` / `repo-lint 0.2.1` / `runtime-contracts 1.0.0`）、其它平台目录零写入。接入前逐字节备份 `../runtime/maintenance/2.0-C/pre-adoption/`；小结 `../runtime/maintenance/2.0-C/PLATFORM-STATUS.md`；**观察窗口起算 2026-09-18 16:51(+08)**。

**现行生产面（2026-09-19，2.0-G 收口轮后）**：上面两段（09-15 的 1.0 判据面读数与 09-18 的 2.0-C 生产面）都是**历史账面**——09-19 约 01:25 本平台 `bridge/` 与 `runtime/` 灭失，其一手证据永久不可回读（清单 §8.7、基本原则 §7）。配置面 2.0-F 已从 transcript 还原，能力面 2.0-G 已重出证：**0.7.7 栈 + venv 形态密封环境（2545 件）+ jail 25/25 + 门1 真 script 阶段到 succeeded + 门2 两条失败关闭 + conform 9/9**，声明面 `checks` 13 项全真、`declaredAbsent` 剩三条（`mcp-tool-surface` / `hostEnvironmentManifest` / `math-solver-chain`）。**门3、门4 本轮未重出证**（P 表漏项，登记 D-21）。观察窗口：原窗口随灭失作废，**自 2.0-G 起按新字节重新起算**（2026-09-19 15:0x +08）。台账 `../runtime/maintenance/2.0-G/G-LEDGER.md`。

## 架构 2.0 候选轮（2026-09-17）

用户指令「你来完成第二平台验证」→ qoder **替换承担** §3.3 的第二参考平台角色（正式文档原点名 codex；此 substitution 待 `versions/` 侧登记）。按 `zcode\runtime\maintenance\2.0-unlock\qoder-A-handoff.md` 的 A 类六项全部在**本平台自己的会话与目录内**自证完成：契约自检 **74/0**、platform-conformance **9/9**、矩阵 **PASS 38 / NEEDS-INPUT 0 / EXPECTED 1 / FAIL 0**（分母 39，`wf-runner` 改由 ENTRY-04 按类型排除）、切换演练 **10/10**（workflow + agent 各一次 `plan→apply→verify→revert`，`bridge.json` 逐字节复原，CAS 漂移被阻断）、C5 项目锁 **9 PASS + 1 NOT_RUN**（§10.4 用例 7 写回接线未发布）、脚本隔离**绑定 0.7.3 重认证 10/10**（`landlockAbi 3`、`/release` 绑定只读、chroot 内主机不可见、jail 内真实出图；快照 `verified 2401 / mismatches 0 / 25.0s`）。

**生产钉版不变**：`qoder-config.json` 仍 `0.6.0` / `repo-lint 0.2.1`；0.7.3 只在候选配置 `qoder-config-rc073.json` 上跑（与 zcode「0.7.x 为候选、正式选版在 V7 复认证后」同口径）。共享 `current.json`、`tool/agent` 发布、`registry.json` 零改动。证据与发现：`../runtime/maintenance/2.0-A/`（`PLATFORM-STATUS.md` 为小结，含 5 条共享侧发现与 3 条 1.0 上报项在 0.7.3 上已闭合的复测）。

## 架构 2.0 收口轮（2026-09-18，项5 qoder 自证）

按 `zcode/runtime/maintenance/2.0-unlock/remaining-worklist.md` 项5 的 qoder 段，在**本平台自己的目录内**对候选 `wf-runner 0.7.6` 自证三配置键，并按用户本轮授权**自写本平台 peer dispatcher 出证**（peer 结论不可互抄）。候选配置 `bridge/qoder-config-rc076.json` + 能力面 `bridge/capabilities-pilot.json` + 后端声明 `bridge/backends/wsl2-ubuntu.json`：

- **契约键**（G-B 在第二平台落地）：`contracts` 由 repo-lint 0.2.1 legacy 布局改指独立包 `runtime-contracts/1.1.0`，另声明 `scannerRelease = repo-lint/0.3.0`；16/16 绿，含三项篡改负例（杂散文件 / 改字节 / 目录名不符）与「缺 scannerRelease → CAPABILITY_UNAVAILABLE 且零副作用」。
- **脚本键**（C2d 注入路径）：本平台首次取得**真实脚本阶段业务闭环**——`repo-lint@0.3.0` 的 live 扫描经 `prepare → next(claim script) → --execute（WSL2+Landlock jail，单趟 34 分钟）→ submit → succeeded`，报告 `resourceCount 1824 / checkedFiles 6879 / errors 0`，脚本自带 `sharedWriteProbe={tool:denied,agent:denied}`。jail 复认证绑 0.7.6 重跑 26/26：`/shared/tool`、`/shared/agent` **可见且拒写**（本轮用户单独授予本平台 D04 只读绑定）、主机盘不可见、无网络、无 shell、jail 内真实出图、快照 `verified 2401 / mismatches 0 / 26.3s`。
- **写回键**（C5/ADR-4）：`projectWriteRoots` 只指向本平台 2.0-B 夹具项目；本平台写回守卫 `bridge/ops/project_writeback.py` 与 runner 用同一归一化项目互斥。22/22 绿，含 **2.0-A 曾 NOT_RUN 的 §10.4 用例 7**与 junction 别名同键阻断。**（2.0-C 自纠）** 原记该用例为「两并发写回副本无撕裂写」——**「两并发都成功」的措辞作废、不得复述**：那条断言与互斥的「争用即拒」语义矛盾，只在两趟复制未真重叠时才侥幸通过；生产轮真重叠走 `RESOURCE_BUSY`＋被拒者零落盘，断言已改为速度无关三格（分支合法 / 无撕裂 / 被拒者不留文件）。「无撕裂」这一结论本身不受影响。见 Q14③ 与 `../runtime/maintenance/2.0-C/baseline/K3-writeback-key.json`。
- **门4 peer**：`bridge/ops/peer_dispatcher.py`（`qoder-peer-dispatcher/1.0.0`）经 0.7.6 cli 为每个 peer 建**真实子 run**（`parentRunId` 指回 + 精确钉版 + 本平台事先撰写的阶段证据，缺内容即判失败、不伪造）。五锚全绿共 60 项：父子闭环、血缘逐子机检、同幂等键回放零追加、四拒绝面零副作用、受限面结构化。pilot `checks.peerDispatch` 与 v2 描述符 `actions.peer` **在全绿后才翻转**（验收期由 tmp 覆盖承载）。
- ~~**仍未接入生产**：`qoder-config.json` 仍 `0.6.0` + `repo-lint 0.2.1`、生产 `capabilities.json` 未动；共享 `current.json` 与 `tool/agent` 发布目录在本会话窗口内零写入（已机检）。观察窗口 ≥48h 未起算 → **不支持也不产出 `versions/架构2.0.0.md`**。~~ **【本节为 2.0-B 当日快照，已被 2.0-C 取代】** 下一轮（2026-09-18 收口波 2.0-C）**已执行生产接入**、观察窗口**已起算**，且 `versions/架构2.0.0.md` **已按用户明示授权产出**——但属**带偏差定稿**（四门未在两平台全绿），偏差登记在 `../../versions/平台接入清单.md` §8.5。"共享 current 与 tool/agent 在本会话窗口内零写入"仍然成立且未因后续轮次改变。
- **入口与套件（2.0-B 原文，口径已更正）**：`platform-conformance` Ran 9 / OK；入口解析三序（显式 > 本平台覆盖 > 共享 current）在真实 CLI 入口上各跑一遍并核对 run-lock 的 `resolvedFrom.kind`；矩阵 `PASS 38 / FAIL 1`（唯一 FAIL = `repo-lint@0.2.1` 那格）。**原写该格成因为「schema 交叉污染」——已更正**：现象描述正确（按 0.2.1 形状传参在 claim 处被拒、`stop` 亦被同一 `plan` 重校验而永久卡 `prepared`），但根因是**缺陷③：依赖锁把显式请求的 0.2.1 静默换成 0.3.0**，不是给旧版本装了新 schema。见 Q14① 与 `../../versions/平台接入清单.md` §8.4。故 `invocation-exceptions.json` 的 repo-lint 能力缺口条目按实况收口。
- 证据与自纠（含一次「清理 glob 过宽误删自己证据源件」的重跑记录、三处断言错线、dispatcher 破坏性删除改拒绝）：`../runtime/maintenance/2.0-B/PLATFORM-STATUS.md` 与 `baseline/*.json`。

## 架构 2.0-G 收口轮（2026-09-19，qoder 重出证最小闭环）

09-19 约 01:25 接入面灭失（清单 §8.7）→ 2.0-F 从 transcript 还原配置面（91/101 件，钉法回 0.7.7 栈）→ **本轮 2.0-G 把 2.0.0 合表里空缺的 qoder 列重出证**。P 表与冻结判据：`../../versions/平台接入清单.md` §8.12；台账 `../runtime/maintenance/2.0-G/G-LEDGER.md`。

- **矩阵（判据驱动已收回本平台自有副本 `ops/invocation_matrix.py`）**：修三格 FAIL 后 `PASS 35 / NEEDS-INPUT 1 / EXPECTED 3 / FAIL 0`（分母 39）。**三格 `game-*` 的 FAIL 定因**不是入参也不是能力缺口，而是共享侧 D-15/D-16：`cli.py` 以宿主代码页交付 `ensure_ascii=False` 的协议 JSON，提示词里的 emoji 使 `print` 抛 `UnicodeEncodeError`，又被 `except ValueError` 误报成 `INVALID_REQUEST / phase=request / retryable:false`——**而事务此刻已提交**。本平台侧以 UTF-8 stdio 启动绕过（这正是灭失前 Q9① 记过的规避，重建时丢了）。证据 `baseline/G1-three-cells.json`（含盘上 12 份同类诊断的逐件 sha256）。
- **密封脚本环境**：重建为**文档原形态 venv**（`bin/python` + `pyvenv.cfg` + `lib/python3.10/site-packages`）并加装渲染栈（matplotlib 3.10.9 / numpy 2.2.6 / pillow 12.3.0 / pymupdf 1.28.2 + 0.7.7 八件锁内包），清单由本平台原生成器 `runtime/tools/make-script-environment.py` 重出：**2545 件 / 193 MB**，`renderer=matplotlib/Agg`。全量重哈希实测 **暖 22.6–27.9 s、冷 72.7 s**，与灭失前 2.0-A 记的 `2401 件 / 25.0 s` 同量级 ⇒ `verifyTimeoutSeconds=120` **未超、未上调**。两条纠正：`python3 -m venv --without-pip` 在这台 WSL 上可用（缺的只是 `ensurepip`）；2.0-F 那版没有 `bin/python`，而 jail exec 的正是 `/environment/bin/python` ⇒ **那版环境起不了 jail**（当时未称已验证，无谎报）。
- **jail 边界复认证 25/25**（`baseline/G3-jail-boundary.json`）：两共享绑定可见且拒写、`/release` 与 **`/environment` 均只读**、主机盘不可见、connect + DNS 双探 denied、无 `/bin/sh`、chroot 根只剩 jail 目录、**jail 内 Agg 真出 PNG**、快照 2545 件零失配、跑完后环境与共享仓见证集逐字节不变。
- **门1**：`repo-lint@0.3.0` 的 live 选择扫描（`--select workflow:game-sprint-plan@2.1.1`）经 `prepare → next(claim script) → --execute → submit → succeeded` 走通，单趟派发 **29.4 分钟**、`exitCode 0 / landlockAbi 3 / processTreeEnded`、`errors 0`、D04 探针双 denied、幂等回放零追加、哈希链一致（`baseline/G3-gate1.json` + 封存字节复核 `G3-gate1-reread.json` **20/20**）。**门2**：无 `executionBackend` ⇒ `--execute` 结构化 `CAPABILITY_UNAVAILABLE` 且零进程零产物、run 仍可停；缺 `scannerRelease` ⇒ 构造期拒绝且**不落 run 目录**（`baseline/G3-gate2.json` **10/10**）。
- **声明面 seal-on-green**：R-P4 下调的 `script-environment-isolation-jail` 与 `renderer-matplotlib-agg-in-jail` 在 jail 电池全绿后翻回 `checks`，`descriptor.actions.script.supported` 转 `true`；`configDigest` / `environmentDigest` 按"该文件字节 sha256"复算刷新，runner 两项标注为继承值（D-11：无人复核）。`platform-conformance` **9/9**（正确调用是 `discover -s conformance -t .`；README 少写 `-t .` ⇒ D-20）。`invocation-exceptions.json` 三条 matplotlib `pendingGaps` **已删除**（取消免罪符；改前备份 `baseline/G4-invocation-exceptions-pre-G2.json`）。
- **本轮未做（登记不代宣）**：门3（一句话切默认 / 逐字节回滚）与门4（父子委派真闭环）的 qoder 侧新证据——§8.12 的 P 表只在 G-P3 排了门1/门2，G-P4 判据却要求四门每格有指针，属**方案自身切块漏项**，登记为 D-21；两格在 §8.8 合表中如实写"待补"，指向 §7 台账而不是绿灯。**〔后记：门3 的 qoder 列已于同日晚些的 2.0-X 轮补证（见下一节），门4 仍待补，本行原记录不改。〕**三家平台的 0.7.x 采纳、`dsh` 接入、48h 观察窗口、D-10/11/12/15/16 的共享侧修法同样不在本轮。

## 架构 2.0-X 修复轮（2026-09-19，框架侧共享仓写入 · 三个发布件 · 门3 出证）

判据载体：`../../versions/架构2.0.x-框架收口与修复方案.md` 乙部 X-P1…X-P6（台账的逐行读回另有一件机器复测：`../runtime/maintenance/2.0-X/baseline/X-LEDGER-readback.json` **13/13**）（授权来自用户同一指令里的"起草 2.0.x 修复方案的 P 表，然后执行完成修复方案"，含共享仓写入与 `current` 指针切换）。逐行读回台账：`../runtime/maintenance/2.0-X/X-LEDGER.md`。

- **三个发布件（全部新建目录，零改写已发布字节）**：`tool/wf-runner/versions/0.7.9`（相对 0.7.8 只有 5 件差异 + 重算 `SHA256SUMS`；封 D-15 交付编码、D-16 错误分类、D-12 的可分类半、D-23 钉版漂移）、`tool/architecture-ops/versions/1.1.0`（把 invocation-matrix 判据 harness 收进共享仓，D-10 组）、`tool/platform-conformance/versions/1.1.0`（新增 `test_evidence_bindings.py` 使 `evidenceBindings` 可机器回读，D-11；顺带修 D-20 运行命令、D-29 硬编根路径）。
- **共享 `current` 切换**：`wf-runner 0.7.8→0.7.9`（同时补齐该指针此前缺失的 `hashManifest` 键，D-22）、`architecture-ops 1.0.0→1.1.0`、`platform-conformance 1.0.0→1.1.0`。切换前逐字节 checkpoint 在 `../runtime/maintenance/2.0-X/pre-switch/`，且**真做过一次全量 `revert` 演练再重新 apply**（X6-05/06 绿）。`repo-lint` 与 `runtime-contracts` 两个指针未动。
- **门3 的 qoder 列自此有盘上锚**（D-21 的一半闭合）：在**已发布的 0.7.9 字节**上跑三序解析——显式请求压过平台默认、平台默认压过共享 `current`、无覆盖时随 `current`——三次 `resolvedFrom.kind` 各不相同、三份 run-lock 摘要可回读（三次 run 用独立 `runsRoot`，落在 `../runtime/maintenance/2.0-X/gate3/runs/`，不进生产 `runtime/runs/`）；再用**共享 `switch_defaults`** 在真 `bridge.json` 上走 `plan→apply→verify→revert` 翻一次平台默认并**逐字节复原**（X6-17/18/18b/19）。证据 `../runtime/maintenance/2.0-X/baseline/X6-gate3-switch-drill.json` **27/27**。**门4（父子委派真闭环）仍待补**：本轮 P 表未排，且其 fixture 缺口（D-26）未回。
- **判据 harness 不再各平台各持一份**：本平台 `ops/invocation_matrix.py` 的 377 行本地副本已退役为 `runpy` 启动器，唯一判据源是 `<toolRoot>/architecture-ops/current.json` 指向的共享件；原副本存档 `../runtime/maintenance/2.0-X/retired-platform-copy/`，`ops/` 下的 PROVENANCE 记 `sharedHarnessDigest` `8ea873f8f284…`、启动器自身 `e0297a78334f…`。
- **绑定摘要规则被复原并机器化（D-11 闭合）**：`runnerTreeDigest` / `runnerDigest` / `configDigest` 的算法此前只在口头与旧脚本里流传，本轮复原成可复现代码（对**已发布** 0.7.7 复算得 `a5f6ea1b3f5d…`，与账面逐字相同）；`capabilities.json` 现存的四个绑定在新 CON-04 下**全部对得上** ⇒ 2.0-G 那句"runner 两项标注为继承值"的保留**撤回**（撤回记在这里，不改 2.0-G 原记录，`capabilities.json` 字节未动）。
- **本平台生产钉版不变**：`bridge/qoder-config.json` 仍显式钉 **0.7.7**（用户"不要改变 qoder 的版本"仍然有效）。0.7.9 的全部自证在候选配置 `qoder-config-candidate-079.json` + 独立 `runsRoot` 上完成；共享 `current` 已翻到 0.7.9，本平台按 BP-2 自决不跟随，等自己的补接轮按门1/门2 复跑后再切。
- **电池合计（BP-3 最小量）**：X1 编码与失败关闭 **26/26**、X4 共享 harness **13/13**、X5 绑定回读 **5/5**、X6 门3 与切换 **27/27**、X6C 收口测量 **10/10**——其中五条正是受影响面（`game-launch` / `game-scope-check` / `game-reverse-document` / `game-start` 四格 workflow + `game-builder` 一格 agent）的**逐格**判定：每格"恰有一行且被判定"且 `FAIL 0`——补丁代不重跑 39 格全矩阵；另有 **X6 生产切片补测 5/5**。生产面在 `platform-conformance 1.1.0` 下 `Ran 15 tests OK`，且 0.7.7 是被**真跑到**的（补测件 P-02 从 run-lock 读回 `runner:wf-runner = 0.7.7`）。
- **一类自纠，抓到本方判据两格（写进台账，不留在嘴上）**：共享 harness 的 `--only` 只认单个选择器，逗号多选匹配 **0 行**却仍以 `FAIL 0` + 退出码 0 出口 ⇒ **空报告被读成通过**。① 收尾时 X6C 首次批跑受影响面踩到，改为逐格调用 + 断言"恰有一行且被判定"后重跑才拿到上面的读数；② 复核封存件时发现 **X-P4 的 X4-14（0.7.7 生产切片）是同一形态**。处置守 §6.5：**不回写已封存的 `X4-shared-harness.json`**，另出 `baseline/X6-close-production-slice.json` **5/5** 取代该读数，并把陷阱本身当**负例主动复现**（P-04）。教训：**判据必须能区分"没有失败"和"没有测"**；写判据时顺手问一句"分母为零时这条会不会亮绿"。缺陷登记 D-32。
- **仍开放（登记不代宣）**：门4 的 qoder 列、D-26 空 fixture、D-27（`environmentManifest` 真可选化需要 run-lock 契约代）、D-25（process 门禁每次 submit 由引擎重跑）、D-31（共享侧没有带 checkpoint 切 `current.json` 的工具，本轮以平台侧脚本 + 回滚演练留证）。0.7.7 字节未动 ⇒ 观察窗口仍按 2026-09-19 15:08(+08) 起算，本轮没有新增生产业务 run。

## 架构 2.1-A 框架侧执行轮（2026-09-20，2.1.0 的 P1…P9 · 三个发布件 · 本平台生产未切）

- **判据载体**：`versions/架构2.1.0-定稿实施表-20260919.md`（P1…P9 七字段，定稿即冻结）。台账与逐行读数：`qoder/runtime/maintenance/2.1-A/2.1-LEDGER.md`；机检件在同目录 `baseline/`。
- **本平台代框架写的三件**（全部新目录，零改写已发布字节）：`tool/wf-runner/versions/0.8.0`、`tool/runtime-contracts/versions/1.2.2`、`tool/platform-conformance/versions/1.2.0`。各自的上一代差异写在各自的 `SOURCE.json` 里。
- **发布 ≠ 采纳**：共享 `current` 三项未翻（`wf-runner 0.7.9` / `repo-lint 0.3.0` / `runtime-contracts 1.1.0` / 两个治理包 `1.1.0`），**本平台生产仍显式钉 `wf-runner 0.7.7`**（用户"不要改变 qoder 的版本"在本轮持续有效）。所有自证都在 `2.1-A/runs/` 的独立 `runsRoot` 与 scratch config 上完成，`qoder-config.json` 一字节未动——其 sha256 仍等于 `capabilities.json` 里声明的 `configDigest`（CON-04 面复算通过）。
- **本平台新增的声明键**（只在 scratch 配置里用过，生产未加）：`scriptEnvironmentRungs`（P6 阶梯入口）、`handoffRoot`（P8a 中立层落点，本轮用的是 `2.1-A/runs/p8a-handoff/neutral/` **暂存替身**，合规落点待用户单独授权，见 `2.1-A/HANDOFF-P8b.md`）。**迁移事实**：0.8.0 的脚本派发只走 rungs；只声明旧单键 `executionBackend` 的配置会在脚本阶段拿到 fail-closed 的 `CAPABILITY_UNAVAILABLE`——本平台生产因仍钉 0.7.7 不受影响，采纳 0.8.0 之前必须先补这一声明并自证。
- **本轮实测到的本平台侧待补项**（已写进 `capabilities.json` 的 `gapPlan`，各带路径与整数分钟成本，不得读成"本平台不支持"）：① 第三个 `permissionAdapter`（`platform-runtime-write-shared-read-only/deny/isolated-python`）从未声明，而 jail 内该形态 2.0-G 已实测（G3 25/25）——**30 min**；② `software/` 至今无 `registry.json` ⇒ 能力并集对软件面贡献为零，指向架构 3.0 的 S-P2——**150 min**（非本平台可自补）。`conform` 读数：并集 25 项 / pass 24 / `declaredAbsent` 1 / 未测 0，`unionSha256 6f2d95c093a1…`。
- **一张平台侧新脸**：无密封脚本环境的形状在 0.8.0 上被真跑到（提示词面 `prepare→next→submit→stop` 到 `succeeded`、脚本面结构化 `CAPABILITY_UNAVAILABLE` 且零半截产物）——这是 D-27 的语义半，也是本平台将来"降级形状"的基线读法。
- **矩阵**：按 BP-3 §3.2⑤ 的"引擎/契约大版本升级"时刻，在发布字节上跑了 **一次 39 格全矩阵**：`PASS 38 / NEEDS-INPUT 1 / EXPECTED 0 / FAIL 0`（784.5 s，候选配置 + 本平台异常台账）。此后补丁代不再重跑。

## 与 §9 接口逐项对照

| §9 项 | qoder 状态 |
|---|---|
| `platform` / `platformRoot` / `toolRoot` / `agentRoot` / `runsRoot` | ✅ `bridge/qoder-config.json`；共享仓库只读，产物只落 `../runtime/` |
| `runner` / `contracts` 显式版本路径 | ✅ **现行（2026-09-19，2.0-G 重出证后）**：`wf-runner 0.7.7` + `contracts runtime-contracts/1.1.0` + 2.0 四键 `scannerRelease repo-lint/0.3.0` / `executionBackend` / `projectWriteRoots` / peer 两键。09-18 的 0.7.6 读数与 09-19 灭失前的账面均只作历史；本平台钉版不随共享 `current`（现 0.7.9，2.0-X 轮切换）改动，是**本平台自决**（BP-2）。历史 1.0 面为 `0.6.0` / `repo-lint 0.2.1` legacy 布局 |
| `bridge` / `capabilities` | ✅ `../bridge.json`（§9 要求字段齐备）+ `capabilities.json` |
| `capabilities.checks` 全为真 | ✅ **13 项全真**（2.0-G 后；其中 `script-environment-isolation-jail` 与 `renderer-matplotlib-agg-in-jail` 是本轮 jail 电池 25/25 全绿后翻回的，见上节）。`unverified` 另列四项不充数：`process-gates` / `crash-recovery`（2.0-E 曾实测，一手证据随灭失不可回读 ⇒ 按红线 4 回到未验证位）、`a3-mcp-registration`、`command-registration-A1A2` |
| `capabilities.profiles` | ✅ **已声明** `renderer = {adapters: [matplotlib-adapter-first], requires: [matplotlib]}`，并在 jail 内实测 matplotlib 3.10.9/Agg 出图 → 数模工作流与两专家不再因 profile 被拒（r4 放行） |
| `permissionAdapters` | ✅ 声明业务三元组；evidence 分面写明「脚本阶段=内核强制（unshare --net + Landlock，实测无网/无 shell/看不见共享根），prompt 阶段=会话自律」 |
| `scriptEnvironment` / 环境清单 | ✅ **现行（2.0-G 重建并重出证）**：WSL2 Ubuntu2204 钉版 **venv**（`bin/python` + `pyvenv.cfg`）+ 逐文件快照 **2545 项 / 193 MB**，含渲染栈 matplotlib 3.10.9 / numpy 2.2.6 / pillow 12.3.0 / pymupdf 1.28.2；jail 电池 25 项全绿（含 jail 内 Agg 真出图、`/environment` 只读、跑完后环境逐字节不变），派发前全量重哈希暖 22.6–27.9 s / 冷 72.7 s（预算 120 s 未超）。**协议内 `action: script` 阶段已真跑到终态**：`repo-lint@0.3.0` live 选择扫描 `prepare→next→--execute→submit→succeeded`（29.4 min、`errors 0`）。仍**未**在本轮复测的是 figure 工具的 `--execute` 一格与求解器链（`math-solver-chain` 维持 `declaredAbsent`，是待补项不是能力上限） |
| `peerDispatch` / 派发器 | ✅ **声明位为真**（`checks.peerDispatch` + `descriptor.actions.peer = {supported: true, enforcement: mediated}`），派发器 `bridge/ops/peer_dispatcher.py`（`qoder-peer-dispatcher/1.0.0`）与 config 两键在位。**但本轮未重出证**：09-18 那五锚 60 项（父子真闭环、血缘逐子机检、同幂等键回放零追加、四拒绝面零副作用、受限面结构化）的一手件随灭失不可回读（D-2），2.0-G 的 P 表也未排门4 复跑 ⇒ **门4 的 qoder 列在合表里记"待补"**，本行不得被读成"已闭环"。历史上 0.6.0/0.7.3 的委派拒绝面分版本实测（含"未声明能力位的平台拿结构化 `CAPABILITY_UNAVAILABLE`"）保留为过程记录。`false` 不得写进 `checks`，`all(checks.values())` 会连坐全部 prepare |
| 传输面（CLI 或 MCP 至少其一） | ✅ CLI；MCP 未注册工作流服务 → 不声明该位 |
| 布局 `runsRoot/<run-id>/` | ✅ `run-lock.json`、`state.json`、`events.jsonl`、`commits/`、`transactions/`、`evidence/` |

## 已实证 / 明确不可用

**已实证**：`prepare → next → submit`（`game-sprint-plan 2.1.0` 的 intake / capacity / plan 三阶段连续 `completed`）→ `stop` 终态；错误产物被阶段 schema 以 `GATE_FAILED` 拒绝；同幂等键换内容 → `IDEMPOTENCY_CONFLICT`；阶段不匹配的产物路径前缀 → `UNAUTHORIZED`；**同键同请求重放 `prepare` 只回放旧响应不重复执行；过期 `expectedStateRevision` → `REVISION_CONFLICT` 且 `events.jsonl` 与 `state.json` 逐字节未变（拒绝零副作用）**——见 `../runtime/reports/protocol-guards-20260915/GUARDS-NOTE.md`；`run-lock` 内 `platform=qoder`，契约键 `version`/`path`/哈希自洽（上一版上报的 `resolution.py:139` 字面量缺陷经逐版核对**只存在于 0.5.0**，0.5.2 起即由解析键取版本，本平台钉 0.6.0 不受影响，结案）。

**不可用**：脚本阶段、图表工具（`render-figure` / `record-visual-review`）、`process` 类门禁（如 `plan-integrity` 需执行 `validate_plan.py`）、peer 委派、数模业务。

**并发与解析实测**（`../runtime/reports/entry-and-parallel-20260915/ENTRY-PARALLEL-NOTE.md`）：不同 `runId` 并发 `prepare` 互不影响；同一 run 并发 `next` → 一个 `claimed`、另一个 `REVISION_CONFLICT: Another writer owns this run`（规范 §10 的「同一 run 并发写不可以」首次取得本平台实测证据）；入口版本一律调用时读共享 `current.json`：当天默认从 2.1.0→2.1.1、1.2.0→1.2.1 换代后，本平台未改任何配置即完成 `prepare → status → stop`，`run-lock` 直接钉 **2.1.1**（`path` 指 `versions\2.1.1` + 双哈希）——见 `../runtime/probes/qoder-default-follow-20260915/PROBE-NOTE.md`；同文另有发布侧只读核对：agent 现行 `tool-lock` 的 34 条 workflow 引用与 `tool/*/current.json` 逐条相等、**0 漂移**。真实 `switch_defaults apply` 本身不在本平台执行（那会动共享默认、波及四平台）。

**边界如实说明**：本轮在 review 阶段因产物不合 schema 即被拒，**未触达** `REQUIRED_GATE_MISSING` 判定，所以「必需门禁不可绕过」目前只有契约与代码依据、缺本平台实测证据（→Q6）。

## 入口

| 用法 | 形态 | 状态 |
|---|---|---|
| runner 直调 | `python -B cli.py --config bridge/qoder-config.json --request …` | ✅ 可用（prompt 类阶段） |
| A4 手册直读 | 读 `tool\<id>\versions\<v>\` 自行执行 | ✅ 可用 |
| `/wf` `/wfa` 命令 | 入口包 `../plugins/ai-workflow-hub/`（`.qoder-plugin/plugin.json` + `skills/{wf,wfa}/SKILL.md`，语法与其余平台一致） | **已落地，待安装验证**——需装入 Qoder 用户级并在新会话生效；其底层协议路径（含 submit、并发、幂等）已实测 |
| MCP 工具面（A3） | 客户端支持 MCP，未注册工作流服务 | 不支持（未声明） |

调用手册：[invocation-manual.md](invocation-manual.md)。引擎：[qoder-config.json](qoder-config.json)。环境：[environment.json](environment.json)。能力：[capabilities.json](capabilities.json)。例外清单：[invocation-exceptions.json](invocation-exceptions.json)。

Qoder 用户级配置与凭据在 `<local-user-path>`（含 `mcp-router.json` 密钥），**不迁入、不复制进**平台或共享仓库目录。

## 数模档位

遵守全平台同一档位（规范 §3.1）：未写档位 = **草稿**；写「过图」才跑非严格 QA；写「交稿」才走该问所需阶段并冻结；非交稿不得称已验证或已冻结；禁止 runner INIT 清空已有项目。**数模业务不在 qoder 承接**（`renderer` profile 与科学栈双缺口；比赛备份归 zcode）。

## 待办

| # | 事项 |
|---|---|
| Q2 | 解释器仍为机器级 `D:\...\python3.9`（用户选「暂用现有」）；平台内固定 venv 待授权 |
| Q3 | A1/A2：本地插件包与 `/wf` `/wfa` 注册实测（按 Qoder 实际结构验证，不套 zcode 清单） |
| Q4 | 网络/进程策略是会话自律、非强制沙箱；`network: deny` 类工作流须带此保留 |
| Q6 | `process` 类门禁与脚本阶段实测——前置是本平台建 `scriptEnvironment` + 逐文件清单（现行实现绑 WSL2） |
| Q7 | 崩溃恢复实测（需 `Engine(config, fault=...)` 故障注入；CLI 未暴露该入口，本平台未做）。幂等回放、过期修订拒绝、重复 `prepare` 拒绝已于 2026-09-15 实测通过 |
| Q8 | 根级措辞是否随矩阵结果更新（HANDOFF §一/§三、规范 §2.4）→ 需用户授权 |
| Q9 | 上报共享侧四项：① `ops/invocation_matrix.py` 未显式传 `encoding`，cp936 区域读 UTF-8 输出会崩（qoder 以 `PYTHONUTF8=1 -X utf8` 规避）；② `engine 0.6.0` 仍存两处资源级特例字面量（`engine.py:468`、`engine.py:545` 的 `math-modeling-programmer` 分支），与基线「特例归零」表述不完全一致；③ ~~引擎**未实现 `delegate`**（`engine.py` 零命中），未声明 `peerDispatch` 的平台因此拿到的是响应契约崩溃而非 `CAPABILITY_UNAVAILABLE`——「架构只提供接口、平台按声明被拒」这条在委派面上还没闭环~~ **已闭（0.7.7，见 Q15）**：`delegate` 成为租约状态机内的真操作、回答契约的 `result.delegation` 成员，未声明能力位的平台拿 `CAPABILITY_UNAVAILABLE`；④ 契约 schema 层的违规（多余 `idempotencyKey`、未知 `operation`、`status` 带 payload、delegate 响应缺 `delegation`）一律以原始 `jsonschema` 回溯 + 空 stdout + `exit 1` 出口，建议包成 `INVALID_REQUEST` / `CONTRACT_VIOLATION` 信封，否则自动化只能靠 stderr 文本判别 |
| Q14 | **生产接入轮新增的两条共享侧上报 + 一条自纠（2026-09-18，证据 `../runtime/maintenance/2.0-C/baseline/Q6d-*.json`）**：① **新缺陷③——`scannerRelease` 静默覆盖调用方的显式版本**：声明 `scannerRelease=repo-lint/0.3.0` 后，显式 `prepare repo-lint@0.2.1` 引擎答 `ok:true`，但 run-lock 内该键**只剩一条** `0.3.0 / resolvedFrom=dependency-lock`（同锁 `runner:wf-runner` 正常记 `explicit`）⇒ **不存在 0.2.1 的 run**。只读核对 zcode 封存件 `zcode/runtime/runs/v6g-repo021`（prepare-request 明写 0.2.1）→ 同一形态，两平台一致。后果：AGENTS「固定版本并入 run-lock」与「显式 > 本平台覆盖 > 共享 current」在该资源上失效，自动化只有回读锁才发现。**并据此更正缺陷②的定性**：原写「0.2.1 被套上 0.3.0 阶段 schema」，现象对（按 0.2.1 形状传参在 claim 被拒、stop 被同一 plan 重校验而永久卡 `prepared`），根因是**版本被换**不是 schema 被换。连带：本平台 `bridge.json` 新置的 repo-lint 平台默认**在 provenance 上不可观测**（对照 `Q6a-04`：`game-sprint-plan` 同引擎能解析出 `platform-default`），只记「已置入、效果被遮蔽」。② **发现④——`capabilities.permissions` 的迟到强校验**：该顶层字段只在委派路径被 `permissions.py`（0.6.0 同代码同位置，只是从未可达）按闭合词表校验（`network∈{deny,egress-allowlist}` / `process∈{isolated-python,allowlisted-only}` / `filesystem∈{project-scoped,platform-runtime-write-shared-read-only}`），本平台第一次真派发即以 `UNKNOWN_PERMISSION` 拒整次委派；且它是**单一全局三元组，结构上无法表达分面**。qoder 处置=不填该字段、分面由 `permissionAdapters` + `descriptor.actions` 承载；建议共享侧把取值域写进契约并在 `prepare` 早检。③ **自纠——用例 7 是速度侥幸**：2.0-B 记「两并发副本无撕裂写通过」中的「两并发都成功」与互斥「争用即拒」语义矛盾（同驱动 T6/T11 自证），只在两趟复制未真重叠时成立；生产轮真重叠走 `RESOURCE_BUSY`＋被拒者零落盘。断言已改为速度无关三格（分支合法 / 无撕裂 / 被拒者不留文件）并记录本轮实际分支。**「两并发都成功」不得复述**，「无撕裂」不变。 |
| Q15 | **框架闭合波（2.0-D，2026-09-18 晚；本平台自己动手改共享引擎并发版，经用户明示授权「开始完成 2.0.0 的任务，切到 0.7.7」）**：① **发现（读码 + 实跑，不是文档推演）**——`engine.py` 里 `dispatch_delegation` **有实现、零调用点**，顶层 `delegate` op 被无条件拒 ⇒ 契约 `protocol.$defs/delegate` 与 `result.delegation` 成员自 1.1.0 起**从来没有生产者**，本平台 2.0-C 的 Q4 五锚只能靠驱动脚本 import 引擎进程内出证（当时已如实记为「受限面」）；另一条是 Q14① 的静默改写，且它还有第二半：**被选中的 repo-lint 连 `resolvedFrom` 都被改写成 `dependency-lock`**，所以 Q12② 记的「平台默认已置入、效果不可观测」根因就在这里。② **发布 `tool/wf-runner/versions/0.7.7`**（新目录、不覆盖、`current.json` 未翻仍 0.5.2；22 文件里 16 个与 0.7.6 逐字节同，改动 = `engine.py`/`resolution.py`/`environment_guard.py`/`manifest.json`/`SOURCE.json` + 重算 `SHA256SUMS`；**契约包零改动**，`VERSION_CONFLICT` 与 `ENVIRONMENT_VERIFY_TIMEOUT` 本就在 error-envelope v2 枚举内）。③ **本平台自己的锚又抓出两条**：delegate 响应原先直接把内部 `ai-peer-dispatch/v1` 回执塞进 `result.delegation`，被协议拒（`ok/permissions/results/...` 不匹配 `^x-`）⇒ 补契约形状（整数 ordinal 封进派发记录以便回放同值、完整回执走 `x-dispatchReport`）；权限拒绝原先重抛 `PERMISSION_EXCEEDED`/`UNKNOWN_PERMISSION`，**不在错误码枚举内**，导致引擎连自己的错误响应都构不出来（裸 jsonschema + 通用 EXECUTION_FAILED）⇒ 改以 `UNAUTHORIZED` 出信封。④ **验收按 BP-3 最小量**：38 项电池在**暂存件 / 发布件 / 生产栈**三组字节上各全绿一遍（树摘要同 `a5f6ea1b…`）+ `platform-conformance` 9/9 + 生产入口 prepare→stop 6 项；**未**重跑 35 分钟 live 扫描与 39 格全矩阵（补丁代不属两个全量时刻），也**未**重跑 2.0-C 的 K1a/K1b/K2/K3（未触及的面）。⑤ **电池自纠两条**：证据新增 `stagedTreeSha256`（绿后再动候选件即失效，发布脚本据此拒绝）；「零泄漏 run」锚原先把 `runsRoot` 里任何新目录算成本平台泄漏，同日另一会话的 `/wfa` run 撞出假阳性 ⇒ 改为只认派发器命名形状（`d<12hex>-<peer>`）+ 本驱动自己的 `q2d-` 前缀。⑥ **接入后果**：本平台生产 `runner` 切 0.7.7（约 23:00 +08；切前四件逐字节备份 `../runtime/maintenance/2.0-D/pre-adoption/`），`capabilities.json` 的 `evidenceBindings` 随字节刷新并新增 `runnerTreeDigest`；**repo-lint 平台默认自此可观测**（省略版本 → run-lock 记 `platform-default`，显式对齐版本 → 记 `explicit`，显式错版 → 落盘前 `VERSION_CONFLICT` 拒），Q12② 的「效果不可观测」保留原记录、由本条结清；**观察窗口因引擎字节变更而重新起算**。⑦ **仍开放（本平台不代宣）**：全量→**增量哈希**未做（⑥ 的另一半，也是密封求解器链的真约束；「120 s 接口上限」是本平台此前的误记，已按 BP-2·2.7 改成成本口径）；`delegate` 的 wire 面只有本平台一台出证，zcode/codex/doubao/workbuddy 生产仍 0.6.0；`repo-lint@0.2.1` 那格仍 FAIL（形态变了、可调用性没变）。证据 `../runtime/maintenance/2.0-D/{w077_framework.py,patches/,staging/,baseline/W-framework*.json,baseline/W-prod-smoke.json}` 与 `tool/wf-runner/versions/0.7.7/SOURCE.json` |
| Q16 | **能力账补格轮（2.0-E，2026-09-19 凌晨；用户「开跑」批准 ① 0.7.7 上真 script 阶段 ② process 门禁 ③ 崩溃恢复）**：证据全在 `../runtime/maintenance/2.0-E/`（驱动 `e1_script_stage.py` / `e1b_script_stage.py` / `e1b_recheck.py` / `e2_process_gate.py` / `e3_crash_recovery.py` / 只读盘点 `r2_inventory.py`）。**① 三轮结果**：`E2-process-gate-077.json` **29 项全绿**（run `q2e-e2-gate-18161506`：一条 run 用 `onFail: repair` 同时吃通过面与抓失败面，另钉一条陈旧门禁绑定先于执行被拒）⇒ `unverified.process-gates` 闭合；`E3-crash-recovery-077.json` **61 项全绿**（四个 fsync 提交边界各崩一次、全部由新 Engine 实例收敛，同幂等键重试一次即「恢复 + 重放」；孤儿派发不重放、只能停 `blocked/unknown-outcome`）⇒ `unverified.crash-recovery` 闭合；`E1b-script-stage-077.json` + `E1b-recheck-077.json` 合计 **35 项全绿**（25 项 live + 10 项对已封存字节的复核）⇒ **0.7.7 字节上第一条走完的 script 阶段**（run `q2e-e1b-clean-18163609`，exitCode 0 / landlockAbi 3 / succeeded），同轮 `q2e-e1b-blocked-18163609` 把失败路径钉成锚（非零退出 ⇒ run 判 failed ⇒ submit 被 `TERMINAL_RUN` 拒 ⇒ 不重放）。**② 本轮最重要的产出是一条真缺陷而不是绿数**：把 live 扫描 `--select` 到本平台自己刚发布的 `workflow:wf-runner@0.7.7` 上，repo-lint 0.3.0 的 **R2 `definition-mismatch`** 报 error——`tool/wf-runner/versions/*/workflow.yaml` **从 0.7.0 起每一版都写 `version: 0.6.0`**（0.7.5 连 manifest 都是 0.7.4，多一条 `manifest-mismatch`）。只读盘点：**两仓 173 个释放 / 107 个 workflow 在 R2 域内 / 命中 8 条且全部集中在 wf-runner**，`agent`/`skill`/`pack` 不在域内（`repo_lint.py:669` 只在 `kind=='workflow'` 分支调 `validate_definition`），共享 `current=0.5.2` 干净。为什么 2.0 之前从没现形：**R2 的 definition 检查只对显式 `--select` 的释放或 current 生效**，2.0-C 的全仓 live 扫描（K1b，无 select）当时报 `errors=0` 而 0.7.0..0.7.6 已全 stale。本平台**不改任何已发布字节**，只出移交单 `HANDOFF-r2-runner-definition.md` + 清单 `R2-definition-drift.json`，并登记为共享侧待议（推荐修法：发布一个把 definition 版本对齐的新释放，而不是把判据降级或给 runner 开特例）。**③ 新实测到的引擎语义（别再用直觉写断言）**：`stateRevision` 按**事件数**递增（一次 commit 两条事件就是 +2）；script 阶段按设计有**两条 `stage-claimed`**（`next` 领取 + 派发提交，后者 transactionId 前缀 `process-`），判「有没有重放」要看 `process-intents` 只有一份；崩溃后第一个租约内操作会在同一次调用里先跑 `reconcile_processes` 推进状态 ⇒ 按旧 revision 发的那次拿 `REVISION_CONFLICT`(retryable)，重读后再发才被接受（乐观并发的设计行为，不是缺陷）；`--execute` 的出口信封**不带 `ok`**，真判据在派发控制根的 `result.json`；**被拒的请求同样在 `transactions/` 留收据**，故拒绝可事后审计；`status` 的状态在 `result.state` 而非 `result.status`；算 `outputManifestSha256` 必须用 `sha256(json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False))`。**④ 自纠三条（都是驱动断言写错，不是引擎改口）**：E1 第一趟的 `E1-03`（拿 `"runtime-contracts" in json.dumps(lock)` 当契约绑定判据——锁内根本没有该字面量，正确判据是 scannerRelease 行的 `path`/`manifestSha256` 与 config 一致 + `canonicalization`/`schemaVersion` 常量）、E1b 的 `A-01`/`A-07`/`B-04`（见上）、以及**长驱动重发前要查有没有活实例**（第一次重定向因父目录不存在「看似失败」而进程其实活着，导致两趟 18 分钟扫描抢同一份 I/O）。**⑤ 验收口径（BP-3）**：未跑全矩阵、未做全仓 live 重认证；两趟 live 扫描本身就是被测对象（各约 18 分钟，并发在同一窗口内完成，`/mnt/e` 上 I/O bound），E1b 的三条错断言改用**已封存字节复核**而不是重跑 36 分钟扫描；`capabilities.json` 只动四格（`unverified.process-gates` / `unverified.crash-recovery` / `attested.loop` / `attested.evidence`），改前验证过文件是 `indent=2` + 末尾换行 + CRLF 的可复现形状、改后做逐键差分自证（脚本 `../bridge/ops/apply-2.0-e-capabilities.py`），随后生产入口冒烟 `2.0-D/prod-077-smoke.py` 复跑 **6/6 全绿**。**⑥ 观察窗口进度（不当代成业务成功数）**：钉 0.7.7 的 run 累计 **52 个 / `succeeded` 12 个**，其中含并行会话的 `/wfa` run 与本平台派发出的子 run，窗口仍按 2026-09-18 23:00(+08) 起算至 2026-09-20 23:00；共享 `current` 三项未动，其他平台的 0.7.7 采纳与本轮结论**一律不代宣** |

## 2026-10-21 精简 A：research-analyst 的 prompt 原生工具面（qoder-only）

- **范围**：只对 `research-analyst` 的 `paper-reader` / `paper-analysis` 场景；其他 agent 与平台不跟随。
- **原生工具**：会话的 Read/Glob/图片读取与三个钉版脚本（`prepare_paper.py` / `audit_paper_card.py` / `validate_reader_math.py`）。读取限 `runRoot` / `inputs` / `skillRoot`，写入限 `runRoot/work`；不联网、不写共享路径。
- **allowedTools 语义**：runner-mediated `allowedTools` 仍只有 `submit-evidence`；原生工具是 qoder 会话能力，不写入 `allowedTools`，也不由 runner 中介。工具调用证据落在产物（source_map 哈希、audit-report）与会话维护证据，不是 runner tool-call 日志。
- **自证**：`../runtime/maintenance/20261021-research-agent/native-tool-probe/probe.json`（sha256 `08155ac7091e201467a73dcaf1125f05fa978fbff9137d996f6caf74f23f2916`）记录了资源 Python 3.12.4 + PyMuPDF 1.26.4、`prepare_paper.py` exit 0、14 页渲染、文本读取与 PNG 视觉读取（观察到 `1017 VISION PROBE 42`）。
- **边界**：这是 qoder 的时间差能力，不写成平台无关或全平台对等；其他平台要各自声明并自证，结论不互抄。`research-analyst` 的新版本只新建目录、不切共享 current；已发布 1.0.0/1.1.0 字节不动。

## 明确不做

不改 `tool/`、`agent/` 任何发布内容与共享 `current.json`（**两次例外已登记，二者均为"新建不可覆盖版本目录 + 经用户授权翻指针"，从未改写已发布件**：① 2.0-D 轮经用户明示授权「切到 0.7.7」，在 `tool/wf-runner/versions/` 下**新建** `0.7.7/` 一个不可覆盖版本目录并重算其 `SHA256SUMS`——零覆盖已发布件、零改动任何 `current.json`、零触及其它释放与其它两共享仓；② 2.0-X 轮（2026-09-19，同一授权指令）新建 `tool/wf-runner/versions/0.7.9/`、`tool/architecture-ops/versions/1.1.0/`、`tool/platform-conformance/versions/1.1.0/` 三个发布件，并把这三个共享 `current.json` 指针翻到新版本（逐字节 checkpoint 在 `2.0-X/pre-switch/`，含一次真 revert 演练；清单 §8.14）；此外的共享仓写入仍需逐次授权）；不改其他平台目录（含 zcode 的 ops 脚本，只读执行）；不 fork 共享契约进平台目录；不把未验证能力写成已具备（`checks` 只增实证项，负面能力一律进 `declaredAbsent`）；不伪造门禁证据来「跑通」门禁；不把草稿写成已冻结。

---

## 架构 3.0.0 平台侧采纳轮（3.0-Q，2026-09-21：本平台从「发布未采纳」变成「已采纳」）

判据载体：`versions/qoder接入3.0.0-实施表-20260921.md`（Q-P1…Q-P6 六行，七字段齐备，定稿后未加码）。
台账：`qoder/runtime/maintenance/3.0-Q/Q-LEDGER.md`（逐行状态 + 口径 + 登记 D-53…D-64 + 红线核对 + 停手点）。
机器读回：`qoder/runtime/maintenance/3.0-Q/baseline/q6-readback.json`（8/8，一条命令 `python -B qoder/runtime/maintenance/3.0-Q/q6-check.py`）。

**本轮之前**：3.0-A 只完成框架侧——六件已发布、共享 `current` 一处未翻、本平台生产仍显式钉 `wf-runner 0.7.7` 且 config 不声明任何 software 键（`versions/架构3.0.0.md` §9 的「发布 ≠ 采纳」）。
**本轮之后（只说 qoder）**：本平台生产 config 采纳 3.0 栈，软件面第一次在本平台出现真绿格。

| 面 | 现在的状态（全部来自机检件） | 证据 |
|---|---|---|
| 引擎栈 | `runner 0.9.0` + `contracts 1.3.0` + `scannerRelease repo-lint/0.4.0` + 平台默认 `repo-lint 0.4.0` **一批落地**（缺一即 `VERSION_CONFLICT`，D-52 已被重放证实：负对照答 `Selected workflow:repo-lint@0.3.0 conflicts with …` 且不建 run 目录） | `baseline/q2-switch.json`（8/8） |
| 脚本执行阶梯 | `scriptEnvironmentRungs = [kernel-sandbox]` + 密封环境（D-35 迁移要求）；派发前 `environment_guard.verify_script` 实测 55.9 s 干净，改一字节即 `HASH_MISMATCH` 拒发 | `baseline/q1-environment.json`（6/6） |
| 密封脚本环境 | **重建 + 重新出证**（不是恢复）：venv 形态、1896 件清单正反两向复算 0 不一致、19 包、Python 3.10.12、matplotlib/Agg + DejaVu Sans；渲染栈在 jail 内出 PNG/PDF 并被回读 | 同上 + `checkpoint/script-environment.json.09-21-before-rebuild` |
| BP-1 三根 | 生产 backend 文档声明 `tool / agent / software` 三根只读；jail 内三根可见且非空（36 / 16 / 9 条目），每根 `O_CREAT\|O_EXCL` 被内核拒 **errno 30 EROFS**，`/proc/mounts` 三行 `9p … ro,nosuid` | `runs/q2-switch/jail-probe-report.json` |
| 软件面采纳 | 七件 software 键在生产 config 落地；网关 = **已发布且逐字节合封**的 `_gateway/1.0.0`；六配方本体路径全部解析 | `baseline/q2-switch.json` |
| 快照冻结（D-47 半闭） | `dirsearch / mysql-cli / wireshark-cli` 各发 **1.0.1**（新增目录，六份 1.0.0 的 80 个文件逐哈希未动），快照 `frozen: true` 且能力清单**来自对真本体的只读 live 询问**（7 个可执行文件的 `--version` + usage，横幅含配方钉的上游版本）；指针 `version→1.0.1`，`available` 等于枚举，双向密封 | `baseline/q3-freeze.json`（8/8） |
| 拒得对的地方 | **nmap 不冻结**：配方在 `scan`/`serviceScan` 的 base argv 里写 `-oJ`，而实测 nmap 7.95 只有 `-oN/-oX/-oS/-oG`（D-61）；`veracrypt`（GUI 子系统、文本模式实测 0 字节 stdout）与 `burp-suite`（`127.0.0.1:9876` 连接被拒）**明知不可问就明写**。三格留在 EXPECTED，各带点名原因与整数成本 | 同上 + `runs/q3-freeze/live-text.json` |
| 能力地板 | `conform`：**27 项 / pass 26 / declaredAbsent 1 / unverified 0**，digest `2a7163b22c85 → f4f388a2bda6`，平台无关并集 `2c1cd2890b68` **未变**。补上的两条都是"已实测却没写下来"：jail 三元组 `platform-runtime-write-shared-read-only/deny/isolated-python`（逐件绑证据摘要，只声明 script 阶段）与 `profile:python>=3.8`（版本取自密封环境实测 3.10.12，按 C-3 用字面键）。**剩的一条 `profile:administrator` 有意保留**：常驻提权属红线 5，不为凑零而声明，带 90 分钟路径与"每次当次同意 + 一次实测"的闭合形态 | `baseline/q4-floor.json`（7/7）、`runs/q5/conform-close.json` |
| 动作面 | `action:software-call` 按 3.0-A 自记的 20 分钟采纳路径**激活为已声明**（旧"未采纳"措辞原文保留在 `capabilities.json` 的 `notes_q5`）；只声明"动作可用"，**不声明可派发**（见下方 D-60） | `baseline/q5-software-call-declaration.json` |
| 全量验收 | **生产 config 下 45 格矩阵：`PASS 41 / NEEDS-INPUT 1 / EXPECTED 3 / FAIL 0`**（26 workflow + 13 agent + 6 software）。非 PASS 逐条有名：`workflow:repo-lint=NEEDS-INPUT`（harness 参数模板缺 `report`，历史同款）+ 三条 software。首跑曾 `FAIL 1`（harness 钉 0.3.0 撞 `scannerRelease`），报告整份留档不删 | `runs/q5/matrix-production.json`、`-attempt1.json` |
| 三个面不回退 | 提示词面：`expert-task` 真 claim 到 `INTAKE`（`action=prompt`、113 字提示词、带输出契约）。委派面：`mastermind-bug-bounty@3.5.0` 走 `delegate`，本平台 dispatcher 开出真子 run `dd315df072911-mastermind-recon`、裁决 `accepted`、留 `peer-dispatch/<seq>/response.json`。数模档位：未写档位的请求 `rigor=balanced / frozen=false / execPath=kernel-sandbox`，9 阶段 | `baseline/q5-acceptance.json`（7/7） |
| 崩溃恢复 | 真 script 阶段（repo-lint 0.4.0）宿主被 kill 时仍在跑 → 状态停 `running`、attempt 1；`next` 答 **`REVISION_CONFLICT: A managed attempt is already running`＝不重复派发**（**不是**自动回收，D-64），显式 `stop` 收 `stopped`；事件序号连续、`evidence/**/output.json` 一件没留、`run-lock` 摘要可回读 | 同上 |
| 两形锁 | 真 run 里都读到：`ai-run-lock/v1.2`（提示词面 / 脚本面）、`ai-run-lock/v1.3`（含 `software-call` 的 run，`execution.software` 记 `gateway.sha256=70af94a36363…`（正是已发布 `_gateway/1.0.0`）+ `mysql-cli@1.0.1` + 快照摘要 `9d6a2d1c4fb7…` + `callsRoot`），该 run **停在 prepare，未派发任何本体** | 同上 |
| 共享默认 | **一个都没翻**：`wf-runner 0.7.9` / `repo-lint 0.3.0` / `runtime-contracts 1.1.0` / 两个治理包 `1.1.0`，50 件共享指针与切换前同摘要，`tool/`、`agent/` git 零行。本平台采纳 ⇒ **D-52 的本平台一半已履行**（config 的 `scannerRelease` 与平台默认同步抬到 0.4.0），共享抬针仍属各平台自证的采纳波 | `baseline/q6-readback.json` |

**本轮登记（非阻断，收口后并入统一修复方案）**：**D-53** `sandbox.start_script` 本身不复验密封清单（密封在引擎里）；**D-54** Windows→WSL 的 `sh -lc` 变量不生效导致 pip 静默改装到 `~/.local`（E: 盘外残留 19 包，是否清理由用户决定）；**D-55** 提交必须落有序不可变 attempt 证据；**D-56** `start_script` 不校验 environment 根路径，拼错要到内核挂载才炸；**D-57** repo-lint 0.4.0 入参是闭集且 schema 拒绝只落 `diagnosticRef`；**D-58** 电池中途失败会把生产留在已切换态（已在电池内加机械护栏）；**D-59** 判据 harness 读**运行器 config** 的 `interpreters` 起网关（本轮按此补键）；**D-60** 参考网关向 `cli-wrapper` 问 `--tools`，真实第三方 CLI 答不出 ⇒ **矩阵行可以绿、真派发必失败**，软件面"可派发"到 3.0.0 仍未真实成立；**D-61** nmap 配方声明 7.95 不存在的 `-oJ`；**D-62** 未写档位时提示词文本不出现档位字样（"草稿"目前只是平台自律，机器不可复核）；**D-63** `dependencies.software` 缺钉版时引擎先问网关、错报 `SOFTWARE_NOT_INSTALLED`；**D-64** 被杀 attempt 的判定仍是"有 attempt 在跑"，需显式 `stop`。

**仍未完成（只列事实，不代他平台申报）**：① `profile:administrator` 一条地板缺口（要用户授权提权会话）；② `nmap / veracrypt / burp-suite` 三格快照未冻结（各带 D-61 / GUI 无 stdout / 端点未监听）；③ **可派发性**（D-60）；④ 跨平台资源仲裁与中立层落点（C-8，承 `2.1-A/HANDOFF-P8b.md`，需单独授权）；⑤ **48 h 等待型观察窗口按 BP-5 §5.6 归入完成后的维护期**，不作为本轮判据，也不得用它否定本轮完成；⑥ 其余平台的 3.0 采纳各自自证——**workbuddy 的采纳由它自己的会话登记（见 `workbuddy/bridge/platform.md`），本平台不复核、不代答**。

## 执行器落地 P5 轮登记（2026-10-28）

本段由「AgenticWorkflow 共享执行器落地」P 表 P5 轮登记。读数来源 `workbuddy/runtime/maintenance/20261027-executor-adoption/p5-readback.json`（只读扫描：只判存在性与文件自身 sha256，**不跑业务、不跨读别平台 runtime 私有项**）。

### 阶梯三件读数

- 阶梯档位：`execPath=kernel-sandbox`，`requiresSealedEnvironment=True`
  - backend `qoder/bridge/backends/wsl2-ubuntu.json`：**存在**（kind=`wsl2`，sha256 前 16 位 `e95485aad8a878c7`）
  - 密封环境 `qoder/runtime/manager-environments/5966c276-0f80-4d2e-bb19-441e4a5befdd/sealed`：**存在**
- 环境清单 `qoder/runtime/manager-environments/5966c276-0f80-4d2e-bb19-441e4a5befdd/script-environment.json`：存在（`files` = 3831 条）
- 钉版解释器 `.py`：`qoder/runtime/manager-environments/5966c276-0f80-4d2e-bb19-441e4a5befdd/host/Scripts/python.exe`（存在）

### 脚本 stage 真跑状态

未验证：本轮只做阶梯三件只读回读，**未在本平台跑任何脚本 stage**；不得据此写成「支持」。

### 边界声明（BP-2）

本段的回读读数是本轮统一扫描产出，**不等同于本平台自己发起的复验**；本平台自己的结论必须由本平台用自己的 config 独立跑出，结论不互抄。未验证的平台一律如实记「未验证」，不写成「支持」。

## 2026-11-18 原生智能体与专家团同构导入

> 用户 2026-11-18 指令：把 qoder 的 agent 与智能体团队改成和 qoder-cn 一样，**模型选择默认跟随系统**。

- **来源（只读）**：`agent/registry.json`（36 条，排除 `agent-team` 编排器——由 `/wfat` 承担）与 `tool/team-group/versions/1.0.0/teams/{sw-dev,research,novel}.yaml`（角色与描述）。与 qoder-cn 完全同构：40 件（写软件团 5 / 文献研究团 4 / 小说创作团 4 角色 + 27 独立专家），文件尾部带来源 `id@version` 与 prompt sha256。
- **生成物（平台自有，勿手改）**：`qoder/agents/`（40 .md + manifest.json + README）；生成器与 install/verify 同 `qoder-cn/runtime/maintenance/agent-import-20261118/build-import.mjs`（`--platform qoder`）。插件 `qoder/plugins/ai-workflow-hub`（wf/wfa/wfat）**保持原样未改写**；用户级技能 `~/.qoder/skills/{wf,wfa,wfat}` 已在位。
- **默认配置**：**模型跟随系统（不写 model 字段）**；`permissionMode: auto`；`skills` 6 项（wf/wfa/wfat/office-docx:docx/office-excel:excel/Presentations:pptx）；`plugins` 3 个 marketplace 引用（尝试写入，客户端档案为准）。
- **旧件迁移（可回滚）**：`~/.qoder/agents/` 原有 29 个旧式英文 slug 智能体（此前旧导入，非用户自建中文智能体）已备份至 `qoder/runtime/maintenance/agent-import-20261118/backup/legacy/` 并在用户目录移出，使集合与 qoder-cn 对齐；备份逐文件保留原字节。
- **实测读数（2026-11-18）**：`build --platform qoder` 40 件 OK；`install` 40 件、legacyMoved 29；`verify` = `VERIFY_OK qoder agents=40`（frontmatter/无 model 字段/来源哈希/清单哈希/安装一致性/平台配置键全过）；用户目录现 40 件。
- **边界**：共享仓零写入；不改 `bridge.json` / 平台选版；客户端 UI 是否即时刷新与档案缓存（执行位置/生效范围/插件勾选）须用户肉眼确认，不谎报。

