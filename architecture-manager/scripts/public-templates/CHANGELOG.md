# Changelog

All notable changes to the public **榫卯（Sunmao）** snapshot are documented in this file.

## 1.0.1 / 2027-01-02 (Junction & Receipt Portability Hotfix)

### Fixed
- Fixed `BOOTSTRAP_VALIDATE_FAILED: VERSION_CONFLICT: invalid receipt root` during one-click local bootstrap (`projector.py validate`) on machines where `~/.codex` is a Junction/symlink pointing to another workspace (e.g. an existing `<workspace-root>` checkout).
- `codex` receipts now resolve to `~/.codex/harness-adapters/receipt.json` only when `~/.codex` is a plain directory or an alias to the current workspace's `codex-home`; when `~/.codex` is a foreign Junction, receipts stay inside the current workspace's `codex-home` (`<workspace>/codex/chatgpt/userdata/codex-home/harness-adapters/receipt.json`) so bootstrap and bridge never read from or write into another workspace.
- Aligned `workspace-bootstrap-local.mjs` transaction receipt capture and bridge cleanup with `projector.py` so rollback never restores or deletes through a foreign `~/.codex` Junction.
- Resealed `tool/harness-adapters` `SHA256SUMS` (`rendererSha256`), synchronized `tool/registry.json` and refreshed `starter-shell` plus entry skills; added foreign-Junction regression tests (full bootstrap + late-failure rollback).

## 1.0.0 / 2027-01-01 (榫卯 Sunmao First Desktop Release)

### Added
- Windows desktop software release (`Sunmao-1.0.0-setup-x64.exe` and `Sunmao-1.0.0-portable-x64.exe` with `SHA256SUMS-1.0.0.txt`), `productName: Sunmao`, `appId: local.sunmao.manager`, window title `榫卯（Sunmao）— 架构管理台`.
- Rebuilt flattened `seed/` (14,230 files / 66.5 MiB / 0 legacy `versions/`, `workspaceRoot: null`, all 9 core tool packages included).
- First-launch local platform bootstrap (`workspace-bootstrap-local.mjs`, `cli.mjs bootstrap-detect` / `bootstrap-local` with `--home <dir>`) and bundled deterministic `src/runtime/starter-shell/` template (`runtimeComponentVersion: 1.0.0`).
- Zero-token one-click client onboarding (`client-onboarding.mjs`, `cli.mjs client-presets` / `onboard-client`) with `codebuddy`, `antigravity`, and additional presets, byte-exact home-shadow backup before `--retire-shadows`, and full step rollback.
- Multi-end doctor (`multi-end-doctor.mjs`, `cli.mjs doctor`), architecture panoramic topology & T3 orchestration DAG (`architecture-topology.mjs`, `cli.mjs t3-graph`), and matrix/topology UI panels.
- Dynamic local platform loading in `wf-kernel` with bridge junction-escape containment and structured `CLIENT_MAP_INVALID` errors.
- Zero-dependency portability gate (`architecture-manager/scripts/check-portability.mjs --strict-seals`) covering active flat `SHA256SUMS` integrity, `starter-shell` drift, hardcoded personal paths, and OSS root health files.
- Community health baseline files: `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, and `CHANGELOG.md`.

### Fixed
- Filtered Microsoft Store `WindowsApps` Python stub aliases across bootstrap, doctor, and onboarding; normalized Windows `Path`/`PATH` duplicate keys in `effectEnv()`.
- Enabled `workspaceMode=ready` fresh clones to claim selected client shells while reporting absent sibling shells via `pendingSiblingShells` (still failing closed on `local-tamper` and structural errors).
- Classified `projector.py validate` `ok=false` / `error=null` rows into `LOCAL_TAMPER`, `STALE_UPSTREAM`, and `SHELL_ABSENT`, added `AI_ROOT_MISMATCH` warning, and updated `cli.dispatch` example from `repo-lint` to `data-analyst --mode agent`.
- Enforced `adapterSourceSha256` / `adapterRendererSha256` drift detection in `detectLocalBootstrapState` and `cli.mjs bootstrap-local`.
- Replaced hardcoded local paths in `tool/runtime-contracts` and `tool/repo-lint` `negative-cases.json` and `tool/wf-kernel/tests/test_memory_d2.py`, resealed `SHA256SUMS`, and aligned `tool/registry.json` to raw LF digests.
- Hardened `export-governance-public.mjs` to cover `.cmd`/`.tsx`/`.jsx`/`.cjs`/`.sh`/`.ps1`/`.bat`/`.toml`/`.xml`/`.svg`/`.example`, never silently corrupt active flat `SHA256SUMS`-sealed files, record `sealedPathCollisions` and `brokenActiveSeals`, and fail closed under `--strict-seals`.
- Hardened `check-portability.mjs` against `..` traversal, symlinks, and `realpath` escapes.
- Verified `antigravity` host descriptor (`activation.status: "verified"`), refreshed `starter-shell`, and synchronized `docs/doc-registry.json` `client-map` hash.

## 2026-12-30 (`daa75604`)
- Refreshed public snapshot from private HEAD `e636627e`; rewrote README for architecture and usage; extended local-path redaction.

## 2026-12-20 (`0ebf5f5c`)
- Refreshed public snapshot from private HEAD `c0e84d7a`: multi-client workspace overview, environment loop, flattened resource roots, `architecture-manager` 0.9.2.

## 2026-12-03 (`d7501c56`)
- Refreshed public snapshot from private HEAD `da1178aa`: 4.0.0 kernel 1.0.5, `team-group` 1.2.0, test set ADV/repro.
