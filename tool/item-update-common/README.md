# tool/item-update-common

`update_team.py`、`update_agent.py`、`update_skill.py` 共用的纯工具库（Map 78 D-A）。

- `mutex.py`：每仓 OS 命名互斥体（Windows `CreateMutexW`，无锁文件、崩溃自动释放）。
- `inflight.py`：跨端只读内核 `inflight-query` 聚合（不直接打开任何平台 `runtime/`）；新入库提供 `skip_for_new_ingest()`。
- `seal.py`：`SHA256SUMS` 确定性生成、双向校验与先子根后根重封。
- `summary.py`：canonical JSON、`summaryDigest`、错误对象封装（不默认输出 `conform: skip`）。
- `third_party.py`：双向重叠检测、双扩展名剥离、冲突 vs 非法架构 schema 分类、只读读取与原子写入。
- `registry_io.py`：四张管理表原子局部更新与引用状态校验（`skills` 无 `enabled`，`packs`/`workflows`/`agents`/`teams`/`tools` 校验 `enabled`）。
- `build_singlefile.py`：开发期确定性单文件 AST 构建与严格 `SHA256SUMS` 重封脚本（Map 103 PA.0；纯 Python 3.9 标准库、不 import/执行目标 `src/`、对 `__pycache__`/`.pyc`/symlink/junction/空格/非 ASCII fail-closed；支持 `--package` `--write`/`--check` 与 `--check-all`/`--require-all`；不进入任何运行期制品）。

本包属架构工具链，不含任何具体团队、专家、技能名或名单，不可直接作为工作流调用。
