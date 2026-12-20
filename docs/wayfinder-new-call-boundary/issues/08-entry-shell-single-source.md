# 入口壳单一来源

GitHub: #9
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 01, 05

## Question

盘上 28 份入口壳、管理台模板和三个委托端，如何从“各自手写/各自生成”收敛到一个来源，使它们不再携带宿主路径、不再出现三代协议？

现状（研究票实测）：

- **G1 直调 runner**：管理台 `src/runtime/entry-skills/{wf,wfa,wfat}` 模板、`workbuddy/skills/*`、`.workbuddy/skills/*`；协议是 `cli.py --config … --request …`，未提 kernel。
- **G2 走 kernel**：codex / dsh / `.zcode` / doubao / qoder / qoder-cn 六组共 18 份；把解释器硬编码为 workbuddy 的一个 UUID 环境，另五端与本端 config 不一致。
- **G3 旧壳**：`.zcode/skills/workflow-hub` 仍钉 runner 0.6.0 / repo-lint 0.2.1。
- 管理台渲染器按本端 `interpreters['.py']` → `bridge.json runner.python` 取宿主，但**从不覆盖已存在槽位**；doubao / dsh / qoder 的槽位是 `none`；doubao / qoder-cn 的导出缺 `wfat`。
- qoder 卡片是用户手工按原模板重建；生成器目录已不存在，重跑导入器会按旧规则覆盖。

需要裁定：

1. **单一来源放在哪里**：`wf-kernel` 资源目录、`runtime-contracts`、管理台模板，还是新的 `ai-call` 资源？
2. **渲染方式**：占位符来自哪里（平台 config / bridge），渲染后是否带源哈希与生成器版本？
3. **管理台导入器**：是否必须从同一来源渲染，禁止另一套模板；导入器缺失时如何 fail-closed。
4. **一致性检查**：`repo-lint` / `conform` 如何验证“生成物 = 源 + 平台参数”，以及如何发现手改。
5. **迁移**：现有 28 份壳如何替换；G1 / G3 是补齐还是退役；旧壳是否保留一轮；委托端 qoder-cn / codebuddy / trae 如何跟随。

➡️ 推荐：单一来源放 `wf-kernel` 的一个 `entry-skill` 模板资源（或 `runtime-contracts` 的 schema 旁），由一个小渲染器按平台 config 生成；每份生成物头部写 `sourceSha256` / `rendererVersion` / `platform`；管理台导入器只允许调用该渲染器，找不到即拒绝生成；`conform` 增加一条“生成物与源一致”的单格检查。迁移先覆盖六端 + 管理台模板，委托端随后跟随；旧壳保留一轮并标 `deprecated`。

## Comments

（待议）
