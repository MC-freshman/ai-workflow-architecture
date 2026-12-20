# P 表执行顺序图

2026-12-11 · 对应 [P表-环境环实施-20261211.md](P表-环境环实施-20261211.md)（v3）· 全权委托执行

## 依赖图

```mermaid
flowchart LR
  P1[P1 契约起草] --> P2[P2 契约发布]
  P2 --> P3[P3 词表/渲染器/摘要字段]
  P3 --> P4[P4 机器门/通知]
  P2 --> P5[P5 run-handoff in]
  P5 --> P6[P6 out/隐私]
  P2 --> P7[P7 probe]
  P7 --> P8[P8 规则道]
  P8 --> P8b[P8b 模型道]
  P8b --> P8c[P8c 失败处理/重渲染]
  P2 --> P9[P9 kernel call]
  P4 --> P10[P10 桥核心]
  P9 --> P10
  P10 --> P11[P11 入口壳]
  P10 --> P12[P12 摘要下发/3行头]
  P1 --> P13[P13 environment 快照]
  P2 --> P13
  P13 --> P14[P14 解析/follow-current]
  P14 --> P15[P15 回滚/记录]
  P13 --> P16[P16 domainProfile]
  P16 --> P17[P17 registry 菜单]
  P13 --> P18[P18 升级提示]
  P15 --> P19[P19 预览/原子执行]
  P18 --> P19
  P6 --> P20[P20 摘要留底/跨端]
  P13 --> P20
```

## 并行组与改动面

| 组 | P | 改动面（新目录优先，不改已发布字节） | 并行约束 |
|---|---|---|---|
| A 契约 | P1 → P2 | `tool/runtime-contracts` | P1 已完成；P2 先做，是所有组的前置 |
| B 渲染 | P3 → P4 | `tool/environment-renderer/versions/0.1.0`（新） | 与 C/D/E 并行 |
| C 证据 | P5 → P6 | `tool/wf-runner/versions/0.14.0`（新） | 与 B/D 并行；与 P20 串行（同目录） |
| D 漂移 | P7 → P8 → P8b → P8c | `tool/environment-probe/versions/0.1.0`（新） | 与 B/C 并行 |
| E 内核 | P9 → P13 → P14 → P15/P16 → P17 | `tool/wf-kernel/versions/1.1.0`（新） | 组内串行 |
| F 桥 | P10 → P11 / P12 | 桥共享核心 + 六端入口壳 | 依赖 P4、P9 |
| G 升级 | P18 → P19 | kernel 1.1.0 + 桥 | 依赖 P13/P15 |
| H 跨端 | P20 | runner 0.14.0 + `share/projects` | 与 P6 串行（同目录） |

## 串行约束

- **kernel 单链**：P9、P13–P17 都在 `wf-kernel 1.1.0`，不并行。
- **runner 单链**：P5/P6、P20 都在 `wf-runner 0.14.0`，不并行。
- **桥依赖渲染与 call**：P10 必须等 P4 与 P9。
- **升级体验依赖回滚**：P19 等 P15 与 P18。

## 执行顺序（实际）

| 步 | 动作 | 状态 | 证据 |
|---|---|---|---|
| 1 | P2 切 `current`（契约发布收口） | ✅ | `f4657f21`；1.6.0 只读 |
| 2 | P3→P4 渲染器 / P5→P6 run-handoff / P7→P8c probe | ✅ | `f7a7d7eb`、`d6c559ad`、`347ef338` |
| 3 | P9 → P13 → P14 → P15 → P16 → P17 → P18 → P19 | ✅ | `647ee27a`、`64021321`、`656d9a5b`、`008ce9f5` |
| 4 | P10 桥核心 + P12 摘要下发/3 行头 | ✅ | `840fc3e7` |
| 5 | P11 入口壳迁移工具 + workbuddy 试点 | ✅（27 份时间差） | `9000137d`；入口壳为渲染物不入 git |
| 6 | P20 跨端摘要留底 | ✅ | `8dfab0c1` |

全部 21 个 P 已落地；P11 为「工具 + 1 端试点」，其余 27 份用同一脚本批量执行。

## 终检读数

| 检查 | 结果 |
|---|---|
| runtime-contracts 1.7.0 静态校验 | 85 passed / 0 failed |
| environment-renderer conform | PASS 15/15，digest `41ff4bdf` |
| environment-probe 单测 | 30/30 OK |
| wf-runner 0.14.0 单测 | 9/9 OK |
| wf-kernel call 冒烟 | `schema=ai-call/v1 status=ok` |
| 桥摘要冒烟 | `anchor=continue header=3` |

## 遗留（2026-12-11 收尾）

1. ~~run-lock.environmentSnapshot 的生产者未接~~ **已补**：runner 0.14.0 在 prepare 读 `x-project`，写 v1.4 `environmentSnapshot`；冒烟 `snapshotRev:1`。
2. ~~P11 批量迁移~~ **已完成**：25 份入口壳本地迁移（workbuddy 3、.workbuddy 3、codex 3、dsh 3、.zcode 4、doubao 3、qoder 3、模板 3；qoder-cn 3 份为历史不迁），原文件备份可一键回滚；git 跟踪部分已入库。
3. **引擎面发布例外**：P2 切 contracts current、P9 切 kernel current、六端 config 切 contracts 1.7.0 / runner 0.14.0 均在 Map 2 发布门就绪前执行——按用户全权委托执行，例外登记保留，Map 2 门就绪后补检。
4. ~~未推送~~ **已推送**：`8771f9bc..35ae6ced`，本地与 origin/main 一致。

## 每 P 的收口要求

- 判据按 P 表预先写明，执行期不追加。
- 每个 P 结束：可安全停手、产物可回读、独立自测通过。
- 入库由主线程统一做（避免并发 git 冲突）；子智能体只写文件、跑测试、报告。