# 平台中立宿主

GitHub: #5
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 01, 02

## Question

新边界要求“调用方只提供身份与输入，不提供宿主”，那么内核/引擎跑在哪个 Python、哪套环境、由谁声明？

现状矛盾：

- 平台入口壳把解释器硬编码为 workbuddy 的管理器环境（`<workspace-root>\workbuddy\runtime\manager-environments\4c30aa9c-…\host\Scripts\python.exe`）。
- 各端 config 其实各自声明了 `interpreters['.py']` 或 `bridge.json` 的 `runner.python`（codex、qoder 等）；实测只有 workbuddy 自己与硬编码一致，另五端不一致。
- `kernel.py 1.0.5` 还硬编码了 `RUNNER = …\wf-runner\versions\0.13.4` 和 `WORK = …\workbuddy\runtime\tmp\4.0.0-kernel`。
- `ENDS` 表在导入期读取六端 config；任一 config 缺失就拖垮所有子命令（含 `guard` / `memory-check`），因此“按端懒读、只读本次调用端”本身也是本票的一部分。

候选：

- **A. 各端自声明**：每端在 config 里声明 kernel host；kernel 只依赖标准库 + 共享 `wf-runner` 代码；缺声明即 fail-closed。
- **B. 共享密封环境**：在 `tool/` 或新位置建一套跨端共用的内核环境。
- **C. 过渡共用 workbuddy 宿主**：承认 workbuddy 是临时宿主，登记为时间差。
- **D. 管理台托管宿主**：由管理台提供常驻内核服务。

➡️ 推荐 **A**：宿主归平台，`config` 声明，kernel 不猜；`ENDS` 改为按调用端懒读（只解析本次 `--end` 的 config），不再导入期全量读六端。在找到“各端 Python 缺什么依赖”的实测证据前，允许按端回退到已有的 workbuddy 宿主，但必须由该端 config 显式写出来，不能由 SKILL.md 硬编码。B 与 BP-1 §1.6 的“环境三选一归属”冲突，且会制造新的共享单点，除非用户另行授权；C 只能作为登记的时间差，不能写进新契约；D 把执行宿主和消费面混在一起，违反 4.0 的“管理台只是消费面”。

待定：kernel 对 `wf-runner` 代码的依赖是否收敛为“按 run 选中的 runner 版本动态加载”；如果是，宿主只需标准库，A 的成本会显著下降。

## Comments

（待议）
