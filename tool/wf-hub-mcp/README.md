# wf-hub-mcp

Minimal local stdio MCP Hub server (`#112` PC.1 + `#154`/`#155` `S-09`, Python 3.9+ pure stdlib).

## Scope & Guardrails

- Exposes **strictly 3 read-only tools** (unknown names, including interrupt/write tools, return JSON-RPC `-32602`):
  - `wf_summary(project)` -> `bridge.py summary --project <project>` (no `--end`/`--client`, no `ownerEnd` check; project ID regex `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`).
  - `wf_run_trace(runId, maxNodes?)` -> `bridge.py run-trace --end <pinned> --client <pinned> --run-id <runId> --projection narrow [--max-nodes <n>]` (checks `projection == "narrow"` and `ownerEnd == pinned_end`, else `UNAUTHORIZED`).
  - `wf_run_metrics(windowStartMs?, windowEndMs?, asOfMs?)` -> `bridge.py run-metrics --end <pinned> --client <pinned> --projection narrow` (checks `projection == "narrow"` and `ownerEnd == pinned_end`, else `UNAUTHORIZED`).
- Startup arguments `--end` and `--client` are pinned by the host MCP descriptor and validated against `config/client-map.json` before serving.
- Tool `inputSchema` sets `additionalProperties: false` and never exposes `end`, `client`, `stateRoot`, `runsRoot`, or `projection`.
- Timeout (30s) kills the full subprocess tree (`taskkill /F /T /PID` on Windows).
- `wf_interrupts_list` / `wf_interrupt_detail` and write tools (`dispatch`/`submit`/`approve`/`resume`) are NOT exposed in `0.2.0`.
