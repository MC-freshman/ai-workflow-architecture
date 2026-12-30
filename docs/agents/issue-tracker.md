# Issue tracker: GitHub — MC-freshman/ai-architecture-usability-map

<仓根> 工作区 wayfinder 的票仓：**私有仓 `MC-freshman/ai-architecture-usability-map`**（2026-12-11 经 setup-matt-pocock-skills 登记）。

**所有 gh 命令必须显式带 `-R MC-freshman/ai-architecture-usability-map`。** 本工作区 git origin 指向治理仓 `MC-freshman/ai-workflow-architecture-governance`，与票仓无关——gh 的自动推断会选错仓，不得省略 `-R`。

- gh 已登录 `MC-freshman`，版本 **2.92.0**（keyring 认证，repo scope 齐全）。
- **gh 2.92.0 低于 2.94**：`--parent` / `--add-sub-issue` / `--add-blocked-by` / `--blocked-by` 便捷参数**不可用**，子票与阻塞一律走下方 `gh api` 回退（两个端点已于 2026-12-11 在本仓实测可用）。

## Conventions

- **Create an issue**: `gh issue create -R MC-freshman/ai-architecture-usability-map --title "..." --body "..."`（多行 body 用临时文件 `--body-file`）。
- **Read an issue**: `gh issue view <number> -R MC-freshman/ai-architecture-usability-map --json number,title,body,labels,assignees,comments`。
- **List issues**: `gh issue list -R MC-freshman/ai-architecture-usability-map --state open --json number,title,body,labels,assignees --jq '...'`，按需加 `--label` 过滤。
- **Make an issue a sub-issue of a parent**（gh 2.92 回退，实测可用）：`gh api --method POST repos/MC-freshman/ai-architecture-usability-map/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>`。`<child-db-id>` 是子票的**database id**（`gh api repos/MC-freshman/ai-architecture-usability-map/issues/<n> --jq .id`，不是 `#number` 也不是 `node_id`）。
- **Blocking**（GitHub native issue dependencies，gh 2.92 回退）：加边 `gh api --method POST repos/MC-freshman/ai-architecture-usability-map/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`。数未清阻塞：`gh api repos/MC-freshman/ai-architecture-usability-map/issues/<n> --jq .issue_dependencies_summary.blocked_by`（只数 open；0 = 可开工）。
- **Comment**: `gh issue comment <number> -R MC-freshman/ai-architecture-usability-map --body "..."`。
- **Labels**: `gh issue edit <number> -R ... --add-label "..."` / `--remove-label "..."`。
- **Close**: 先 `gh issue comment` 写清结论，再 `gh issue close <number> -R ...`。
- **只投自己的仓**：本配置钉死 MC-freshman 自己的仓；每次会话第一次 `gh issue create` 前可用 `gh repo view -R MC-freshman/ai-architecture-usability-map --json nameWithOwner` 复核目标。
- **PRs as a request surface: no**（本仓不把外部 PR 当需求面）。

## Wayfinding operations

供 `/wayfinder` 使用。**地图 = 一条带 `wayfinder:map` 标签的 issue；票 = 挂在其下的 GitHub 子 issue。**

- **Map**: `gh issue create -R ... --label wayfinder:map --title "<地图名>" --body-file <map-body>`；正文按 wayfinder 的地图模板（Destination / Notes / Decisions so far / Not yet specified / Out of scope）。
- **Child ticket**: 先 `gh issue create`（正文 = `## Question`），再按上文回退挂为 sub-issue，再 `gh issue edit <n> --add-label wayfinder:<type>`（`research`/`prototype`/`grilling`/`task`）。claim = `gh issue edit <n> -R ... --add-assignee @me`，必须是会话的第一个写操作。
- **Blocking**: 见 Conventions 的 native dependencies 回退。一票 unblocked ⇔ 所有阻塞它的票都 closed。
- **Frontier query**: `gh api --paginate repos/MC-freshman/ai-architecture-usability-map/issues/<map>/sub_issues --jq '.[] | select(.state == "open" and (.assignees | length) == 0 and .issue_dependencies_summary.blocked_by == 0) | "#\(.number) \(.title)"'`——open、未认领、无未清阻塞，按序第一张。
- **Resolve**: `gh issue comment <n> --body "<答案>"` → `gh issue close <n>` → 把一行 gist + 链接追加进地图正文的 Decisions so far。
- **标签已建好（2026-12-14 实测在仓）**：
  - Wayfinder：`wayfinder:map` / `wayfinder:grilling` / `wayfinder:research` / `wayfinder:task` / `wayfinder:prototype`；
  - Triage：`needs-triage` / `needs-info` / `ready-for-agent` / `ready-for-human` / `wontfix`（类别用 `bug` / `enhancement`；角色映射见 `docs/agents/triage-labels.md`）。

## 本仓特有约束

1. **不提交、不推送**：任何 git commit / push 需用户明示授权（BP-6）。wayfinder 票据在 GitHub，会话一般无需动本地 git；确需在本地留档时只写文件不提交。
2. **历史本地地图只读**：`docs/wayfinder-architecture-usability/` 与 `docs/wayfinder-new-call-boundary/` 是早期本地 markdown tracker 的遗留，保留原址作证据，**不再续票、不再写入**；`docs/wayfinder-harness-adapter/map.md` 为 2026-12-14 本地草案（尚未建 GitHub 票）；现行唯一 tracker 是 GitHub 票仓。
3. **现状（2026-12-14）**：共 44 条 issue；地图 `#1`「<仓根> 架构环境环 — Wayfinder 地图」OPEN、`#13`「Map 2：验证与变更成本」OPEN、`#27`「质量与评测（Map 3）」CLOSED（对应 `docs/map3-实施-批2-5-20261214.md`）。
4. 本文件随根 .gitignore 白名单 `!/docs/` 入库；`docs/` 只放方案/报告 Markdown，不放运行产物、凭据与项目正文。
