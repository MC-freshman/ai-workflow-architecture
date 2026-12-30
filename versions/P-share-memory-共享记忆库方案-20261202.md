# P-share-memory — 共享记忆库方案（2026-12-02）

> 状态：**已实施（M1–M4，2026-12-02；执行记录见 §8）**。本文保留设计与接口契约原文，不再作为待批提案。
> 上位：`versions/架构基本原则.md`（BP-1~BP-7）。落位依据用户 2026-12-02 指令：共享记忆库放 `<workspace-root>\share\memory`。
> 架构蓝本：Anthropic《The components of agent memory》（2026-11-06 发布；2026-12-02 实抓全文存档于 workbuddy runtime toolcall 输出 `call_Bi3wq9Orhf4H5KbtRbKOpEvs.txt`）。**诚实声明**：抓取在 Harvey LAB 一节后被截断，其后小节未得，本方案不引用未核实内容。
> 关联：`versions/P-project-state-共享项目状态方案-20261202.md`（状态共享化是本方案的地基：记忆条目的 evidence_ref 与项目状态共用 share 登记面）。

## 0. 解决什么

当前架构**没有跨端/跨专家的共享记忆设施**：28 专家各自 prompt.md 自带指引、Trae 客户端 memory 属单一客户端私有。用户的经验教训（项目偏好、踩坑规则、已验证结论）散落各次会话，换端即失。本方案按 Anthropic 已验证的组件形态建一个共享记忆库：**谁都可以写，但只有"环境不会自动再供给"的东西值得写；写下的东西定期被对照底料校正**。

## 1. Anthropic 架构要点 → 本架构映射

| Anthropic 组件 | 原文要点（实抓） | 本架构落点 |
| --- | --- | --- |
| memory notes | 经验知识跨会话保留为可读文件；排除 weights/ICL/compaction | `share/memory/notes/` 纯文本笔记 |
| memory 是预测 | 写规则=预测未来相关；闭环=失败→理论→验证→规则（含"怎么知道它是真的"+陷阱） | 笔记模板字段：`rule / evidence_ref / status(confirmed|unconfirmed) / traps` |
| salience 判断 | 只写环境不会自动再供给的（策略/计划/已验证规则）；小而专注胜过全量归档（9 文件 vs 413 文件的实验对照） | 写入判据条款化；`global.md` 仪表盘放当前目标/计划/记忆使用规则 |
| steering | 告诉模型 memory 是什么用，不规定怎么写；强模型固定规则反降收益 | 专家 prompt 只注入"记忆库位置+用途+salience 原则"，不注入固定写入清单 |
| dreaming | 离线对照原始 transcript 校正错误、合并重复、修剪、建 wiki | 对照底料 = **run evidence**（本架构已有 sha256 的授权摘要面）；私有会话原文不出库 |
| wiki 表示 | 主题互联页面=记忆地图，增量建设；search+wiki 组合最佳 | `share/memory/wiki/<主题>.md` + 页面互链 + `index.json` |
| global.md | 顶层仪表盘：当前目标/计划/记忆规则 | `share/memory/global.md` 单文件 |

## 2. 设计

### 2.1 布局（Anthropic 形态，文件优先，零新依赖）

```text
<workspace-root>\share\memory\
├─ global.md            ← 仪表盘：当前目标 / 进行中计划 / 记忆使用规则
├─ wiki\                ← 按主题的互联页面（记忆地图）
│   └─ <主题>.md
├─ notes\               ← 记忆笔记（模板：rule/evidence_ref/status/traps）
│   └─ <主题>\
│       └─ *.md
└─ index.json           ← 页面清单：path + sha256 + updatedAt + links
```

- 不用 SQLite/向量库：与 Anthropic 实验形态一致、与 skills/专家读文件习惯一致；向量检索留按需演进（rejected 记录于架构契约）。
- 与 `share/projects/` 目录隔离，互不引用内部结构。

### 2.2 写入判据（salience 条款化，防全量归档反模式）

**只写三类**：① 经验证的规则（含"怎么知道它是真的"）；② 计划与目标（环境不会重述的）；③ 陷阱与失败教训（含复现条件）。
**不写**：环境每回合自动再供给的（当前文件内容、盘面状态、可重查的读数）；全量对话摘要；凭据与私有会话原文（硬边界）。
每条写入**必须带 `evidence_ref`**（run evidence 路径或用户指令引用），缺者拒 `NO_EVIDENCE_REF`。

### 2.3 dreaming（离线整理轮）

- 触发：维护轮或用户显式发起（`空闲时段`的判定属实施期裁定，本轮只登记形态）。
- 动作：对照 run evidence 校正 `status=confirmed/unconfirmed`、合并重复页、修剪过期条目、补 wiki 互链；每次校正留 before/after 与依据引用。
- 输出：dreaming 记录（哪页改了、依据哪条 evidence）——本身也是可审计产物。

### 2.4 读写接口契约（本轮只锁契约，不实现）

| 接口 | 签名 | 错误码 |
| --- | --- | --- |
| read | `read(scope, topic) -> notes[]`（scope∈{global,wiki,notes}） | `SCOPE_UNKNOWN` |
| write | `write(note{scope,topic,body,evidence_ref}) -> {path, sha256}` | `NO_EVIDENCE_REF` / `READ_ONLY_VIOLATION` |
| dream | `dream(trigger) -> {plan}`（只登记形态） | — |
| memory-check | kernel 只读命令（kernel 1.0.3 留位）：校验 index.json 与盘面 sha 一致 | `INDEX_MISMATCH` |

实现载体首推**文件约定 + kernel 只读校验**：28 专家与八端 skills 均可直接读文件，写路径经约定入口（后续可选 MCP 化）。

### 2.5 集成面

- 专家注入：各专家 prompt 的记忆指引段改为指向 `share/memory`（注入位置与篇幅实施期定，遵守 steering 原则——只给用途与 salience 原则）。
- 客户端：八端 SKILL.md 增补记忆库位置说明（与 P-project-state P4 的 skills 重装同批）。
- 排除边界：不含模型 weights、不含 compaction、不含凭据、不含私有会话原文。

## 3. 三轮审计

### R1 可行性审计

| 设计 | 依据 | 结论 |
| --- | --- | --- |
| 文件形态可行 | Anthropic 原文实验即文件夹+页面；本架构 skills/专家均读文件 | pass |
| dreaming 底料可得 | run evidence 已带 sha256 且为授权摘要面 | pass |
| evidence_ref 强制可执行 | run-lock/检查点机制已在产证据路径 | pass |
| 跨端读写可行 | share 目录同机同文件系统（BP-4 口径） | pass |
| 与状态共享化无冲突 | 目录隔离；登记/git 边界共用一套 | pass |
| 文章截断影响 | 未引用未核实小节；截断不影响七组件完整性 | pass（边界明写） |

### R2 最优性审计（记忆库实现形态对照）

| 维度 | A 文件+wiki（本方案） | B SQLite/向量库 | C 各端私有 memory（现状） |
| --- | --- | --- | --- |
| 与 Anthropic 架构一致性 | 完全一致（实验形态即此） | 背离 | 背离 |
| 跨端共享 | 天然（同目录） | 需并发层 | 无 |
| 新依赖 | 零 | SQLite/嵌入模型 | 零 |
| dream 可实现性 | 对照 evidence 直接改文件 | 需导入导出 | 无共享底料 |
| 可审计性 | 每页有 sha256+evidence_ref | 需额外日志 | 分散 |

结论：A 四维无劣势；B 的检索增强留作 wiki 索引不够用时的演进项而非首版。**选 A**。

### R3 风险与负例审计

| 风险/负例 | 动作 |
| --- | --- |
| 全量归档反模式（记忆库膨胀自噬） | salience 条款 + dreaming 修剪；负例：无 evidence_ref 写入被拒 |
| 错误记忆被后续会话信任 | dreaming 对照 evidence 校正；模板 `status` 字段强制区分 confirmed/unconfirmed |
| 凭据/私有会话误入 | 硬边界条款 + 实施负例（含凭据路径写入被拒） |
| 并发写同一页 | 与状态同策略：约定入口 + 原子替换 + sha 校验（实施期复测） |
| wiki 与 notes 重复生长 | dreaming 合并职责；index.json 记 links |
| share 目录损坏 | BP-7 备份登记与演练**按用户 2026-12-02 裁决推迟至 V2**；过渡期缓解：体量为小文本、内容源头可重建（notes 源自 evidence/会话沉淀） |
| 专家 prompt 注入膨胀 | 只注入位置+原则（steering 原则），注入预算实施期冻结 |

## 4. 实施 P 表（待批；依赖 P-project-state P2 完成后启动）

| P | 内容 | 档 | 判据 | 停手/回退 |
| --- | --- | --- | --- | --- |
| M1 | memory 布局落盘（global.md 骨架 + wiki/notes 目录 + index.json） | T1 | 布局与契约图一致 | 删骨架即可退 |
| M2 | 写入规则落地：evidence_ref 强制 + salience 负例（无 ref 拒、凭据路径拒）+ 首批真实笔记（来自本会话沉淀） | T1 | 负例全拒；首批笔记每条带 evidence_ref | 删首批笔记 |
| M3 | 专家/客户端集成：prompt 记忆指引改指向 + 八端 SKILL 增补（与 P-project-state P4 同批）+ 一次 dreaming 演练（对照 run evidence 校正一条历史笔记，留 before/after） | T1/T2 | 注入预算冻结内；dreaming 记录可回读 | prompt/SKILL 备份还原 |
| M4 | memory-check 只读命令实装（kernel 下一版）+ index 一致性负例 + 治理文本回写 + git 提交 | T2 | INDEX_MISMATCH 负例复现；三处清单同步 | 回滚锚+旧指针 |
| **V1** | **好用性确认**（用户裁决 2026-12-02：先确认 memory 好用，防护再加）：真实任务中记忆条目被实际读取并影响输出，取用记录可回读，用户明示确认"好用" | — | 取用记录 ≥1 次可回读 + 用户确认 | 未确认则维持现状，V2 不启动 |
| **V2** | 好用确认后补防护：git 白名单显式排除确认 + BP-7 备份登记 + 一次真实恢复演练（与 P-project-state 的 share 项一并收口） | T2 | 演练复算一致；git status 白名单读数正常 | 常规回滚锚 |

## 5. 本方案不做

不做向量检索与模型权重级学习；不做跨机共享；不在本轮实施；dreaming 的自动调度时机留实施期裁定（首版为手动/维护轮触发）；不替代三仓 registry（记忆是经验层，不是资源层）。

## 6. 待批事项

1. 批准本 P 表（M1–M4 一次批准；M4 涉及 kernel 新版本，发布时另按 BP-6 给入库读数）
2. 首批笔记的采集范围（建议：本会话沉淀的架构事实 + 用户已明示的偏好，全部带 evidence_ref）
3. 远端推送另批

## 7. 用户裁决记录

**2026-12-02（用户）**：`git 白名单排除 share` 与 `BP-7 备份登记 + 恢复演练` 两项防护**先不加**——先确认 memory 好用了再加；本节即方案内登记。

- **触发条件**：V1 好用性确认通过后，V2 一次补齐两项。
- **技术核（为什么推迟无入库风险）**：根仓 `.gitignore` 为默认拒绝式白名单（先例：`测试集` 经显式放行才入库），share 未放行即天然不入库——推迟"排除确认"没有入库风险，过渡期只有 `git status` 未跟踪噪声。
- **过渡期风险明写**：V2 之前 share/memory 无正式 BP-7 登记；缓解 = 体量小、全部纯文本、源头可重建。
- **适用边界**：本裁决直接适用于 memory；P-project-state 的 git 排除项同批推迟（同一 `.gitignore` 动作），但**项目状态的 BP-7 登记保留在其 P3**——项目状态是单一权威副本、不可由他处重建，与 memory 不同；若该项也想推迟，说一声即改。

## 8. 执行记录（M1–M4，2026-12-02，run wfat-20261202-182124-2c44c8）

| M | 判据 | 结果 |
| --- | --- | --- |
| M1 | 布局与契约图一致 | **达成**：`share/memory/global.md` + `wiki/` + `notes/` + `index.json`；`rebuild-index` 产出 7 页（global 1 + wiki 2 + notes 4） |
| M2 | 负例全拒；首批笔记每条带 evidence_ref | **达成**：候选写入器 `memory_tool.py`；负例 N1 `NO_EVIDENCE_REF`、N2 `EVIDENCE_NOT_FOUND`、N3 `SALIENCE_VIOLATION`（kind=archive）、N4 `CREDENTIAL_FORBIDDEN`（body 含 password）全部按预期拒绝；首批 4 条笔记均带 evidence_ref（share-state / wfat-driver-defects / anthropic-components / share-selection-chain 种子） |
| M3 | 注入预算冻结内；dreaming 记录可回读 | **达成（带一处明写偏差）**：21 份八端 SKILL.md 追加共享记忆指引（约 4 行/份，备份 `runtime/tmp/p-share-memory/orig-m3/`）；dreaming 演练把 `share-selection-chain` 从 `unconfirmed` 假设校正为“已核实仍走 Resolver、resolve4 未进内核”，日志 `share/memory/dreaming/20261202-182322-dream.md` 含 before/after。**偏差**：专家 prompt 属已发布字节，未逐个改版；记忆指针经入口技能层注入，等价覆盖全部专家；逐专家 prompt 改版登记为后续 agent 版本轮 |
| M4 | INDEX_MISMATCH 负例复现；三处清单同步 | **达成**：发布 `wf-kernel 1.0.4`（新目录+切指针，1.0.3 五文件逐 sha 复算一致）；真实库 `memory-check` 返回 `status=OK`（7 页）；篡改索引副本返回 `status=INDEX_MISMATCH` exit 1；AGENTS.md / 系统提示词 / HANDOFF 三处 `share` 登记含 `memory/`；git 本地提交 |

**边界与登记**：

- M2 的写入器是 T1 候选（`workbuddy/runtime/tmp/p-share-memory/memory_tool.py`），未发布为共享工具；生产入口待 M4 之后按接口契约演进（候选：kernel 命令 / 共享 skill / MCP）。
- V1 好用性确认**尚未发生**；V2 两项防护（git 白名单显式排除确认 + BP-7 备份登记/恢复演练）继续按 §7 裁决推迟。
- M3 的八端 SKILL 改动中，`.zcode/skills` 与 `doubao/skills` 在 git 白名单外（盘上生效）；codex/dsh/qoder/qoder-cn 的副本随 git 提交。
- 本轮 push 前置已完成：P-project-state 两提交经代理 7897 推送，远端 main = 本地 `26f41542`。
