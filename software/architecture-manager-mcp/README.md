# Architecture Manager MCP (v3.2 flat-layout & read-only fixes)

Zero-dependency stdio MCP (Node >= 20), **21 fixed tools**. Read tools are open; injected tools stay behind an explicit runtime preload whitelist; write tools require a persisted plan plus a one-shot confirm token.

## Start

```bash
node <release>/src/server.mjs
```

Roots and state are injected by the platform, never hardcoded here: `ARCH_WORKSPACE_ROOT`, `ARCH_MANAGER_ROOT`. Optional state isolation: `ARCH_MCP_STATE_NAMESPACE` (default `default`); optional client identity: `ARCH_MCP_CLIENT_ID`.

## Persistent plan and audit

- `arch_plan` writes a plan record under `<ARCH_WORKSPACE_ROOT>/architecture-manager/runtime/mcp-plans/<namespace>/<planId>.json`.
- The plan record stores only the tool, canonical argument digest, client identity, TTL, token hash and plan digest; it never stores the raw confirm token or raw arguments.
- Confirmation atomically renames the plan to `<planId>.consumed.json`, so two concurrent confirms can produce at most one success. Expired plans are removed and audited.
- Decisions append to `<ARCH_WORKSPACE_ROOT>/architecture-manager/runtime/mcp-audit/<namespace>.jsonl`: `planned`, `confirmed`, `rejected`, `expired-pruned`/`expired`. Each entry has `seq`, `prev` and `hash`; the hash chain is verifiable with `auditHash` and contains no token or raw argument body.
- Plans survive a server restart while their workspace state exists. A missing workspace root fails closed with `ARCH_WORKSPACE_ROOT_REQUIRED`.

## Protocol matrix

The server accepts `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`. A protocol it cannot evidence, including `2026-07-28`, is rejected with `MCP_PROTOCOL_UNSUPPORTED`; it is not silently advertised.

## Tool groups

| group | tools |
|---|---|
| core read | arch_software_list, arch_software_read, arch_versions_current, arch_defects_list, arch_conform_status, arch_governance_status, arch_platform_pins, arch_baseline_read, arch_updates_read, arch_registry_all, arch_capabilities, arch_call, arch_inventory, arch_adoption_read, arch_three_layer, arch_anchor_state, arch_plan, arch_release_gate_draft, arch_defects_status_plan |
| write (confirmed) | arch_relayout_apply, arch_apply |

`arch_plan` itself is a local-write tool because it persists plan/audit state; it is not a business write. `arch_release_gate_draft` is a read-only `auto` tool (3.2.0 aligned `handlers.mjs` with `manifest.json`). `arch_defects_status_plan` remains confirmed draft.

## Boundaries

- Read tools are open; injected tools return `CAPABILITY_UNAVAILABLE:<tool>` with a remediation path when roots are missing.
- `*_call` only accepts functions in the explicit whitelist; write functions are reachable solely through confirmed write tools.
- Write tools require `*.plan` then `planId` + `confirmToken` (5 min, one-shot, canonical argument hash); replay/tool drift gives `PLAN_DRIFT`.
- All responses pass `redact()`; `novel.config` returns allow-listed fields only.
- Shared repository carries no absolute paths (BP-1). GUI driving, cloud model calls, git push and publishing are out of scope by red line.
- This directory is a **candidate** until the user approves pointer movement; `current.json` and old release bytes remain untouched.
