# E:\ai\测试集

架构相关测试的集中存放处。**2026-11-30 经用户授权设立**，用于把散在 `<platform>/runtime/tmp/4.0.0-*` 的验证脚本收拢成一处可查目录。

## 一、怎么跑

解释器统一用本平台环境：

```bash
E:\ai\workbuddy\runtime\manager-environments\4c30aa9c-387b-4cb2-bf2d-edd1de6c3293\host\Scripts\python.exe -B <脚本>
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
