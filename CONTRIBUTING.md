# Contributing to 榫卯（Sunmao）· AI Workflow Architecture

Thank you for helping improve **榫卯（Sunmao）**. This public repository is a sanitized file export of the architecture source, registries, and management workbench (`architecture-manager`).

## Local Setup (Portable, Any Directory)

Requirements:
- Node.js 24+ and npm
- Python 3.9+ (3.10+ recommended; on Windows, avoid the Microsoft Store `WindowsApps` stub alias)
- Git

### PowerShell (Windows)

```powershell
Set-Location -LiteralPath .\architecture-manager
npm ci
node scripts/check-portability.mjs --root .. --strict-seals
node scripts/generate-starter-shell.mjs --check
npm run lint
npm test
Set-Location -LiteralPath ..
python -B -m unittest discover -s tool/harness-adapters/tests -t tool/harness-adapters -p "test_*.py"
```

### POSIX (Linux / macOS)

```bash
cd architecture-manager
npm ci
node scripts/check-portability.mjs --root .. --strict-seals
node scripts/generate-starter-shell.mjs --check
npm run lint
npm test
cd ..
python -B -m unittest discover -s tool/harness-adapters/tests -t tool/harness-adapters -p "test_*.py"
```

## Portability & Integrity Rules

1. **No machine-specific paths or secrets**: never commit absolute user paths, tokens, API keys, `.env` files, or platform `runtime/` outputs.
2. **Never silently modify sealed bytes**: files covered by a package's `SHA256SUMS` must keep exact byte integrity. If a flat package legitimately changes, regenerate its `SHA256SUMS` (with LF line endings) and update the corresponding 12-char digest in `tool/registry.json`, `agent/registry.json`, `software/registry.json`, or `tool/team-group/registry.json`.
3. **Keep `starter-shell` in sync**: after any change to `tool/harness-adapters/hosts/*.json` or adapter `source/`, reseal `tool/harness-adapters/SHA256SUMS` (LF line endings), re-run `node architecture-manager/scripts/generate-starter-shell.mjs`, and verify `node architecture-manager/scripts/generate-starter-shell.mjs --check` passes.
4. **Flat resource roots with immutable releases**: resources live directly under `tool/<id>/`, `agent/<id>/`, or `software/<id>/` (no nested `versions/` tree). Published releases — git tags, release artifacts, and their recorded `SHA256SUMS` — are immutable; never overwrite published bytes in place, cut a new release instead. See the guides under `docs/` (indexed by `docs/doc-registry.json`) for resource conventions.
5. **Explicit environment targeting**: when working across multiple local clones, pass `--root <workspace-root>` (or set `AI_ROOT` for that command only) so ambient environment variables do not redirect checks.

## Submitting Changes

1. Open an issue or PR describing the problem, root cause, and verification output.
2. Keep changes minimal, focused, and covered by automated tests.
3. Run `node architecture-manager/scripts/check-portability.mjs --root . --strict-seals` and the relevant test suite before opening a PR.
4. Do not commit generated caches (`node_modules/`, `__pycache__/`, `dist/`, `release/`, `inbox/`).
