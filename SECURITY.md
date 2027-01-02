# Security Policy

## Scope

This repository distributes a sanitized public snapshot of **榫卯（Sunmao）** governance text, workflow/agent/software manifests, adapter tooling, and `architecture-manager` source code. Third-party software binaries, API keys, platform credentials, and local `runtime/` histories are explicitly excluded.

## Supported Versions

| Version | Supported |
| --- | --- |
| `1.0.x` | Yes — security fixes target the latest `1.0.x` release |
| `< 1.0` | No — upgrade to a current `1.0.x` release before reporting |

## Reporting a Vulnerability

Please **do not** open a public issue for security vulnerabilities, credential exposure, path-traversal issues, or unsafe shell/script execution bugs.

Use GitHub **Private Vulnerability Reporting** (Security Advisories) on:
`https://github.com/MC-freshman/ai-workflow-architecture/security/advisories`

If Private Vulnerability Reporting is unavailable, open a **non-sensitive** public notice asking maintainers to contact you privately for a secure channel. Never post exploit details, credentials, tokens, cookies, personal paths, or reproduction payloads publicly.

Include:
- Affected component and relative file path(s)
- Commit SHA or snapshot date
- Minimal reproduction steps (using isolated temp directories and fake `--home` paths)
- Expected vs. actual security boundary behavior

### Response expectations (best-effort)

- We aim to acknowledge valid reports within **7 days**.
- Triage, remediation, and disclosure timing are handled on a best-effort basis; this is a volunteer-maintained project with no guaranteed fix SLA.
- Please coordinate disclosure with maintainers before publishing details.

## Key Security Boundaries

- **Path containment**: workspace bootstrap, onboarding, and `check-portability.mjs` reject `..` traversal, symlinks/junctions escaping the target root, and Windows reserved/case-aliased namespaces.
- **Backup before shadow retirement**: removing user-home shadowing skills requires explicit confirmation and byte-exact backup before deletion.
- **Redacted errors**: onboarding and bootstrap redact absolute home and workspace paths in returned error payloads.
- **Seal integrity**: `export-governance-public.mjs --strict-seals` and `check-portability.mjs --strict-seals` fail closed on broken active flat `SHA256SUMS` entries and portability findings (`check-portability.mjs --warn` is the explicit warn-only inspection mode).
- **Isolated runtimes**: each AI platform owns its own `runtime/` directory, credentials, and permissions.

## Secret & Personal Path Hygiene

Before sharing logs, PRs, or exports, remove personal home directories, tokens, cookies, and private run histories. Test onboarding flows with `--home <isolated-dir>` rather than your live user profile.
