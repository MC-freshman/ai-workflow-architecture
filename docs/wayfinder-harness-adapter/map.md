# 环境环 harness 外置适配层 — Wayfinder 地图（草案）

Tracker: local-markdown（本图落在 `docs/wayfinder-harness-adapter/`；未创建 GitHub tracker，创建需用户授权）
Label: wayfinder:map
Status: draft · 2026-12-14

## Destination

让环境环以**一个版本化的 harness 适配包**接入每个客户端：环境环更新时，只替换适配包/重渲染入口；客户端只加载插件或入口技能，不再由每个 AI 手工改自己的壳。适配层保持“薄”：不拥有模型推理、上下文、harness 内部执行；只负责根解析、共享记忆读取、`bridge.py summary/call` 与客户端标记。

判断标准：

- 同一份适配源 → 每个 harness 一个安装描述符；
- 适配包有 `id + sha256`、bridge 协议兼容范围、`sourceSha256`；
- 客户端升级 = 换包 + 重载；不产生 per-AI 手工修改；
- 更新失败时 fail-closed，不静默回退旧壳。

## Notes

**任务性质**：只做架构决策，不做实现。任何实现另立 P 表并经用户授权。

**当前事实（2026-12-14 实测）**：

- 入口生成壳 **25 份**：12 tracked（architecture-manager 3、codex 3、dsh 3、qoder 3）+ 13 ignored（`.zcode` 4、`.workbuddy` 3、`workbuddy` 3、`doubao` 3）。
- C/私有入口：qoder-cn 3 份旧壳（已替换为 `platform: qoder / client: qoder-cn` 的委托壳，用户级也已同步）；codex-home 2 份私有壳未动。
- qoder-cn 实际工作路线是**用户级** `<local-user-path>`；插件缓存路线历史上未加载（D-162 未闭）。同一客户端存在“仓库插件 / 用户级技能 / 插件缓存”三个潜在落点。
- 单一模板：`tool/environment-bridge/migrate_entry.py`；壳内带 `generated/rendererVersion/platform/sourceSha256`；客户端副本不自动同步。
- 环境环本体：`bridge.py`（summary/call/notice）、`wf-kernel`、`wf-runner`、`share/projects`、`share/memory`、run-lock/evidence。适配层只调这些公开面，不复制内核逻辑。
- 客户端的硬问题不是“壳代码”，而是**安装/激活**：用户级 vs 插件缓存 vs 客户端内置目录；qoder-cn 已验证“插件装了但没加载”，用户级技能才是可用路线。

**术语**：

- **适配包**：一个 harness 的 SKILL/plugin、安装描述符、bridge 协议兼容声明、sourceSha。
- **安装描述符**：目标客户端路径、加载方式、重载方式、回滚方式。
- **桥协议**：`bridge.py summary/call` 与 `ai-call/v1` 的公开面。
- **激活**：客户端真的把适配包加载进会话，而不只是文件落盘。

## Options

### A. 现状：生成壳 + 手工同步

- 优点：已工作；无新资源。
- 缺点：25 + 用户级/插件/私有副本多落点；qoder-cn 旧壳/缓存问题就是实例；每次模板改动都要手工追。

### B. 每 harness 一个适配包资源

- `tool/harness-adapter-<harness>/`（或一个 `tool/harness-adapters/` 下按 harness 分目录），带 `manifest.json`、`SKILL.md`/`plugin.json`、`install.json`、`sourceSha`。
- 优点：`id + sha256` 可钉；更新可校验；每个 harness 独立回滚。
- 缺点：资源数量增加；registry/安装器要认识新 kind；codex-home 私有落点仍特殊。

### C. 一份适配源 + 每 harness 安装描述符

- 适配源只有一份（模板 + 协议声明），每个 harness 只多一个 `install.json`（路径、重载方式、回退）。
- 优点：不复制壳逻辑；与当前 `migrate_entry.py` 最接近；“环境环更新 → 适配源更新 → 重渲染”路径最短。
- 缺点：安装描述符仍是平台私有；qoder-cn 用户级/插件缓存二选一必须定。

### D. 薄 stub 插件 + 远端控制面

- 插件只做 `bridge.py` 调用和版本握手；所有逻辑在环侧。
- 优点：插件最小；环升级对插件影响最小。
- 缺点：依赖客户端插件 API/加载器；qoder-cn D-162 证明“加载”本身是风险；不能只靠插件。

**当前倾向**：B/C 混合——**一份适配源**（C）产出**每 harness 一个版本化适配包**（B）；D 作为长期方向，不作为第一版。

## 关键问题（未决）

1. **资源身份**：适配包是 `tool/harness-adapters` 一个资源，还是 `tool/harness-adapter-<id>` 多个资源？registry 的 kind 是否新增 `adapter`？
2. **安装落点**：qoder-cn 是用户级技能、插件缓存还是两者？codex-home 私有目录是否纳入？`.zcode`/`.workbuddy` 隐藏目录如何登记？
3. **更新与同意**：环境环更新后，谁触发客户端更新？管理台 onboarding？用户确认？能否自动重载？不能静默写客户端。
4. **版本兼容**：适配包版本与 bridge 协议版本如何握手？环升级但适配包旧，应该拒绝还是降级？
5. **激活验收**：如何证明“插件真的被加载”，而不是文件落盘？qoder-cn 需要一个可重复的 `/wf` 实测。
6. **C 类遗留**：codex-home 2 份私有壳是声明不支持，还是给等价适配包？谁维护？
7. **副本收敛**：25 份生成壳是否最终收敛为“一份源 + 安装描述符”，还是保留每端生成物？生成物可以保留，但必须由同一源重渲染。

## Acceptance（未来实现的门）

1. 适配源只有一份；25 份生成壳 + qoder-cn 用户级 + codex-home 的 `sourceSha256` 可对比。
2. qoder-cn 新会话 `/wf`：加载适配包、读 `share/memory/global.md`、`bridge.py summary` 返回四段、真 run 落 `qoder/runtime/runs`；无 `current.json/versions`。
3. 适配包有 `id + sha256` 与 bridge 协议兼容范围；不兼容时 fail-closed。
4. 客户端更新有安装描述符和回滚点；不产生 per-AI 手工修改。
5. 25 份生成壳不再各自承载宿主硬编码；只保留根解析 + 桥调用 + 客户端标记。
6. codex-home/C 类有明确 disposition。

## Not yet specified

- 适配包的具体资源 kind 与 registry 字段；
- 管理台/安装器的同步 API；
- 客户端重载机制；
- 兼容范围的具体版本矩阵；
- GitHub tracker 与票号（本图暂用 local-markdown）。

## Out of scope

- 重写 `wf-kernel`/`bridge.py`/`wf-runner`/contracts；
- 改变 `share/projects`、`share/memory` 的权威边界；
- 接管 harness 的模型、上下文、MCP 本体；
- 自动写客户端目录、自动部署、自动升级；
- 用本图直接实施；实现另立 P 表。

## 与现有修复的关系

- 2026-12-14 已完成：25 份生成壳补共享记忆；`.zcode`/`.workbuddy` 7 份重渲染；qoder-cn 仓库 3 份替换、用户级 3 份同步（旧壳备份在 `inbox/backup/qoder-cn-user-skills-20261214/`）。
- 本图不重复上述修复；它讨论“如何让下一次更新不再需要这种手工同步”。
