# _gateway - reference software gateway 1.1.1

One JSON message in on stdin, one out on stdout. The engine never speaks MCP and never holds a body process; this component does, and it answers with the adapter contract only.

What it refuses, and why it refuses in *those* words: an unfrozen capability snapshot is `CAPABILITY_UNAVAILABLE` naming `capabilities.snapshot.json#frozen` (no baseline means no comparison - it is never reported as drift), a live list that differs from the frozen baseline is `SOFTWARE_DRIFT` with the added and removed names, a recipe the registry does not carry is `CAPABILITY_UNAVAILABLE` naming `softwareRoot`, a missing installed body is `SOFTWARE_NOT_INSTALLED` naming `bodies.<id>`, a capability needing confirmation is `CONSENT_REQUIRED`, and the loser of an exclusive key is `SOFTWARE_BUSY` naming the key after having written nothing at all.

The interpreter for a script body comes from the platform config (`interpreters`); the gateway will not guess one. Concurrency is decided here because instances are platform state, and the lock table is **platform-internal** - cross-platform arbitration is a separate, still unauthorised item (C-8, inherited from the 2.1-A P8b handoff).

1.0.2 adds a declared minimal child environment (`environmentAllow` plus safe defaults), explicit body-parent working directories, gateway/run/trace identifiers in `request.json`, and `gatewayVersion`/`requestSha256` in responses. It still does not claim OS-level sandboxing or cross-platform arbitration; a container/VM/egress proxy remains the only way to make those claims.

1.0.5 adds a configurable long-lived MCP stdio session for `mcp-stdio` bodies. With
`mcpSessions.<id>.mode = "persistent"`, the gateway starts
`python <body> --project <project> --run-id <runId> [--data-dir <dir>]`, performs
`initialize -> tools/list -> tools/call`, and keeps the process for later requests
when the gateway itself is long-lived (`--listen` or stdin loop). `project`/`runId`/
`dataDir` come from the request or the session config. Sessions are serialized,
reclaimed after `idleTimeoutSeconds`, restarted once for read-only calls
(`research_task_status`, `research_validate_result`), and return a retryable
`TRANSPORT_UNREACHABLE` for mutating calls instead of risking a duplicate. An optional
`authTokenEnv` requires the request's `authToken` to match that environment variable.
`mode = "one-shot"` keeps the old positional-JSON dispatch for comparison.

1.1.1 (`S-15b`) aligns `gateway.py` consent verification with `software/_connector` `1.2.0` (`hmac-sha256/v1` `consentAssertion` verified against `consentAssertionKeys`; bare `consented: true` is no longer accepted for `confirm-stage`/`confirm-call`). Real signing secrets are supplied only at runtime via env/config, never committed to shared recipes.
