# docs-site 术语与约定（唯一来源）

- **profile**：`internal`（全量）与 `shareable`（脱敏）两档，`--profile` 指定。
- **原文 vs 产物**：`content/` 是原文（人写）；`docs/`、`generated/`、`static/img/synced/` 是产物（脚本生成，不改）。
- **来源锁**：`data/source-lock.json` 记录每个原文的 SHA-256 与 digest，conform 用它判断漂移。
- **conform 摘要**：`[docs-conform] profile=X → PASS/FAIL（PASS n / FAIL m）`，摘要 digest 可回溯。
- 标题层级：页面只用 `#` 一级，节用 `##`；不跳级。
- 术语统一：写「平台」不写「平台目录」；写「run」不写「任务实例」。
