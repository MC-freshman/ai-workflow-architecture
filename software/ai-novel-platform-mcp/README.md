# AI Novel Platform MCP (v3.2 persistent plans)

Zero-dependency stdio MCP (Node >= 20), **31 tools**. Full headless takeover of AI Novel Writing Platform project data, first-class mind map/grid planning, and workspace-persisted write plans with hash-chain audit.

## Start

```bash
node <release>/src/server.mjs
```

Business roots are injected by the platform (never hardcoded here): `NOVEL_PROJECT_ROOT`, `NOVEL_APP_ROOT`. Optional `NOVEL_XMIND_IMPORT_ROOT` restricts which local `.xmind` files `novel_mindmap_import_xmind` may read.

Plan state uses `ARCH_WORKSPACE_ROOT` (required for `novel_plan`), `ARCH_MCP_STATE_NAMESPACE` (default `default`) and `ARCH_MCP_CLIENT_ID` (fallback `stdio`). It writes only under `<ARCH_WORKSPACE_ROOT>/architecture-manager/runtime/`; no absolute path is stored in the recipe.

## Persistent plan and audit

- `novel_plan` stores a plan record under `<ARCH_WORKSPACE_ROOT>/architecture-manager/runtime/mcp-plans/<namespace>/<planId>.json` with tool, canonical argument digest, client identity, TTL, token hash and plan digest. Raw confirm tokens and raw arguments are not persisted.
- Confirmation atomically renames the record to `<planId>.consumed.json`, so concurrent confirms yield at most one success; replay and drift fail closed.
- Decisions append to `<ARCH_WORKSPACE_ROOT>/architecture-manager/runtime/mcp-audit/<namespace>.jsonl` with `seq`, `prev` and `hash`. `auditHash` and `readAudit` verify per-line hash and prev/sequence linkage; no token or raw body is logged.
- A missing workspace root is `ARCH_WORKSPACE_ROOT_REQUIRED`; a stale audit lock is reclaimed after its owner is gone.

## Protocol matrix

The server accepts `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`. `2026-07-28` is rejected with `MCP_PROTOCOL_UNSUPPORTED` until compatibility evidence exists.

## Tool groups

| group | tools |
|---|---|
| core read | novel_project_info, novel_chapter_list, novel_chapter_read, novel_character_list, novel_world_list, novel_knowledge_status, novel_analysis_state, novel_project_tree, novel_config_keys, novel_capabilities, novel_call, novel_state, novel_knowledge_search, novel_analysis_timeline, novel_analysis_consistency, novel_story_overview, novel_plan |
| planning read | novel_mindmap_list, novel_mindmap_get, novel_grid_list, novel_grid_get |
| mindmap write (confirmed) | novel_mindmap_create, novel_mindmap_add_nodes, novel_mindmap_update_node, novel_mindmap_delete_node, novel_mindmap_delete, novel_mindmap_import_xmind |
| other write (confirmed) | novel_chapter_write, novel_backup_create, novel_knowledge_rebuild, novel_apply |

`novel_plan` itself is a local-write tool because it persists plan/audit state; it is not a business write. Existing mind map and grid tools are unchanged in names and schemas.

## Build a mind map from an outline

`novel_mindmap_create` accepts `title`, `root` and `outline`. The outline is either a nested array
(`[{ "text": "角色", "note": "", "children": [{ "text": "主角" }] }]`) or indented text:

```
角色
  主角 :: 第一章登场
```

## Boundaries

- Read tools are open; injected tools return `CAPABILITY_UNAVAILABLE:<tool>` with a remediation path when roots are missing.
- `novel_apply` only accepts functions in the explicit write whitelist; destructive functions require `ack=DELETE`.
- Write tools require `novel_plan` then `planId` + `confirmToken` (5 min, one-shot, canonical argument hash); replay/tool drift gives `PLAN_DRIFT`.
- All responses pass `redact()`; `novel.config` returns allow-listed fields only.
- This directory is a **candidate** until the user approves pointer movement; `current.json` and old release bytes remain untouched.
