# Domain Docs

工程技能（grilling / domain-modeling / wayfinder 等）在探索本仓时应如何消费领域文档。

## Before exploring, read these

- **`GLOSSARY.md`**（仓库根，**尚未创建**——由 domain-modeling 在第一个术语敲定时懒创建；文件不存在就静默跳过，不要提示、不要预建）。
- **`docs/adr/`**（同样懒创建）：读与将要改动区域相关的 ADR。

## 本仓特有约束

1. **单上下文**：<仓根> 作为整体领域（治理架构工作区）处理，不按平台目录再分 context。
2. **权威词汇不在 GLOSSARY**：本仓架构词汇与规则的现行权威载体是 `AGENTS.md`（唯一启动包）、`README.md`（人读总说明书）、`invocation-adapters-spec.md` 与 `docs/doc-registry.json`（`versions/架构基本原则.md` 与 `HANDOFF.md` 已于 2026-12-13 退役/归档，仅作历史参考）。GLOSSARY.md 只收 wayfinder / grilling 会话中**新沉淀**的领域术语（如某张地图里定死的口径），**不得复制或改写权威文本的定义**；发现输出与权威文本冲突时，按消费规则显式提出矛盾，不静默覆盖，也不改权威文本。
3. **术语与票面一致**：issue 标题、结论 gist、ADR 里命名领域概念时，用 GLOSSARY.md 已定的词；权威文本里的既有词（如 run-lock、交接包、档位）按权威文本的字面使用，不造同义词。
4. **懒创建注意 gitignore**：根 .gitignore 是白名单式（默认全排除）。首次创建根级 `GLOSSARY.md`、`docs/adr/` 下首份 ADR 或 `/triage` 所需的 `.out-of-scope/` 目录时，若涉及新增一级路径（如 `GLOSSARY.md` 或 `.out-of-scope/`）须先经用户授权并在 .gitignore 放行（`docs/` 已整体放行，`docs/adr/` 无需额外条目），否则不入版本历史且违反一级目录约束。
