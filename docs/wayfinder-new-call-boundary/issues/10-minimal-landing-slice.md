# 最小落地切片

GitHub: #11
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 04, 05, 06, 07, 08, 09

## Question

“新调用边界已落地”的最小可判定切片是什么？哪些交给实现工程师，哪些留在图外？

需要裁定：

1. **MVP 范围**：只做 `ai-call/v1` schema + kernel `call` 子命令（包住现有 `run` / `pipeline` / `team`），还是同时改入口壳、宿主、软件面？
2. **必须替换的调用面**：先换几端？六端全换，还是先 codex + qoder 两端验证再铺开？
3. **必须通过的冒烟**：一条 workflow、一条 expert、一条 team，是否足以证明边界可落地；是否必须有一次真实 `/wf` 调用记 `platform=<端>`。
4. **负例集**：缺 config、版本冲突、状态陈旧、锁忙、未授权、宿主不可用，各一条；哪些必须进 `conform` 单格。
5. **交接物**：实现工程师需要什么——接口清单（字段/错误码/路径）、schema 文件、渲染器规范、run-lock 字段表、P 表判据、审计用例。
6. **不做的部分**：管理台 UI、软件顶层调用、令牌化、跨机、历史 run 迁移，哪些明确排除。

➡️ 推荐 MVP：`runtime-contracts` 新版本提供 `ai-call/v1` schema；`wf-kernel` 新增 `call` 子命令（内部复用 `run` / `pipeline` / `team`，不重写执行器）；宿主按「平台中立宿主」票的结论落地，先 codex + qoder 两端；入口壳由单一来源渲染；一条 workflow + 一条 expert + 一条 team 冒烟；六条负例；`conform` 增加一条边界单格（schema 校验 + 一条真实调用 + 一条冲突拒绝）。管理台 UI、软件顶层调用、令牌化、历史 run 迁移明确排除。交接物 = 本图的 Decisions + 一份 `ai-call/v1` 接口清单 + P 表草案；实现与审计共同引用该清单。

## Comments

（待议）
