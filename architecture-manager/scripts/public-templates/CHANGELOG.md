# Changelog

All notable changes to the public **榫卯（Sunmao）** snapshot are documented in this file.

## 1.0.6 / 2027-01-02 (Complete CI/CD: 100% Green CI, SLSA Provenance & Grouped Dependabot)

### Added
- `.github/workflows/release.yml`: SLSA build provenance attestation via `actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8` (`v4.2.2`) covering `Sunmao-*.exe`, `sunmao-starter-*.zip`, and `SHA256SUMS`; release-safe `concurrency` (`cancel-in-progress: false`).
- `.github/workflows/ci.yml` & `codeql.yml`: `concurrency` (`cancel-in-progress: true`) and explicit `timeout-minutes` per job.
- `.github/dependabot.yml`: grouped `minor-and-patch` updates (`open-pull-requests-limit`) while keeping security updates ungrouped and immediate.

### Fixed
- `tool/runtime-contracts/contracts/runtime/common.schema.json` (and byte-equal `tool/repo-lint` dual copy): `absolutePath.pattern` now accepts POSIX absolute paths (`/tmp/...`) alongside Windows drive paths (`C:\...` / `C:/...`), keeping relative paths, bare `/`, bare `C:`, and control characters rejected. Resealed `runtime-contracts` (`df0a19787768`) and `repo-lint` (`5aace540e61d`).

## 1.0.5 / 2027-01-02 (All-Green CI, CodeQL & Automated Windows Release)

### Fixed
- `src/domains/platforms/shared/python-runner.mjs` & `test/workspace-bootstrap-local.test.mjs`: probe `python` / `python3` before `py -3` on Windows so active virtualenvs and `setup-python` take precedence over bare preinstalled interpreters.
- `.github/workflows/ci.yml`: run all starter-compatible `wf-kernel` (5 files) and `wf-runner` (15 files) unit tests explicitly and log the deferred governance-only / pytest-only files transparently.

## 1.0.4 / 2027-01-02 (Green Ubuntu CI & Windows Release)

### Fixed
- `scripts/release-gate.mjs`: guarded `git rev-list --count origin/main..HEAD` with `readGit` so shallow tag checkouts no longer crash.
- `src/domains/intake/publication.mjs`: canonicalized Git toplevel and workspace root with `fs.realpathSync.native` (case-insensitive on Windows) to fix 8.3 short-path mismatches (`RUNNER~1`) on GitHub Windows runners.
- `test/platform-resource-defaults.test.mjs`: accepted both `//#region` and `//` rolldown bundle headers (`rolldown 1.2.19`).
- `test/client-onboarding.test.mjs`: tested read-only directory mode (`0o555`) on POSIX so `atomicWrite` rename fails consistently across platforms.
- `.github/workflows/ci.yml`: dropped `-t` on `unittest discover` for namespace-style `tool/wf-kernel/tests` and `tool/wf-runner/tests`.
- `.github/workflows/release.yml`: ensured `node_modules/electron/dist/electron.exe` is installed before running tests on Windows runners.

## 1.0.3 / 2027-01-02 (Green Starter CI/Release, Zero npm audit & Cross-Platform Fixes)

### Fixed
- **Dev dependency security sweep (55 Dependabot alerts / 17 npm audit entries → 0)**: upgraded `electron` `44.13.4` (with `allowScripts`), `vite` `~8.3.8`, `rolldown` `1.2.19`, `eslint` `10.17.0`, `electron-builder` `^26.18.1`, and targeted compatible `overrides` (`cross-spawn`, `http-cache-semantics`, `js-yaml`, `semver`, `source-map-js`, `tar@8.2.5`, `undici`, scoped `minimatch@11.0.33`). `npm audit` and `npm audit --omit=dev` both report **0**.
- **Starter CI & Release matrix**: added `scripts/support/test-suite.mjs --profile starter|governance` (explicitly listing every selected and deferred test with its reason; zero silent skips), installed locked Python test deps in CI/Release workflows, updated `test_projector_config_driven.py` (resealed `harness-adapters` → `b1ce2864915c`) and 5 self-contained JS tests so starter `CI` and tag `Release` run green.
- **Artifact smoke env**: `scripts/electron-artifact-check.mjs` now strips inherited `ELECTRON_RUN_AS_NODE` from the child process environment so packaged smoke runs cleanly even inside Electron-hosted agent shells.
- **Cross-platform POSIX fixes**: added `extractZipArchive()` in `src/infrastructure/archive-tool.mjs` (using safe Python `zipfile` with zip-slip/symlink checks on POSIX, System32 `bsdtar` on Windows) and updated `src/domains/platforms/management-runtime.mjs` for POSIX `node`, `:`, `posix.join`, and `which`.
- **Module ledger & MCP baseline**: added the 3 new gate modules (`gate-bootstrap-python`, `gate-check-public-tree`, `gate-engine-update`) to `src/app/module-replacement-status.json` (`93/93`, `89` contract-tested + `4` protected); verified `software/architecture-manager-mcp` has 0 overlap with the 80 added domain exports and 0 redline impact via live stdio JSON-RPC readonly probe (21 tools, 290 readonly, 60 writable, `stdoutNoise=""`, `selftest/readonly.json` passed; note `r3_probe` script is absent from this repo) and refreshed `scripts/baselines/mcp-exports.json`.

## 1.0.2 / 2027-01-02 (Source/Work Separation, Local Receipts & Fast Starter Seed)

### Added
- `sunmao.engine.json` & `sunmao.workspace.json` contract separating engine root, resource packs root, and private workspace root (with single-root `"."` fallback for quickstarts).
- Per-workspace adapter receipts under `<workspace>/.sunmao/receipts/<shellId>.json` (eliminating cross-workspace receipt collisions in global user-home directories).
- User-home `owner.json` ownership lock (`WORKSPACE_OWNERSHIP_CONFLICT`, override only via explicit `--take-ownership`).
- Public tree hygiene gates: `scripts/check-public-tree.mjs` (G1/G2), `.gitignore` blocking instance dot-dirs/vault/non-local hosts/credentials, `.githooks/pre-push` (G9), and tag-triggered `.github/workflows/release.yml` (all external Actions pinned to 40-hex commit SHAs).
- `scripts/bootstrap-python.mjs` (dry-run default, `--apply` creates `<workspace>/.sunmao/venv` and installs SHA-256-locked Python requirements via `--require-hashes`).
- `scripts/engine-update.mjs` (allowlist-only engine upgrade with pre-backup and explicit `--rollback`).
- `scripts/collect-seed.mjs --profile starter` and `scripts/release-gate.mjs --profile public`.

### Changed
- `workspace-bootstrap-local.mjs` and `client-onboarding.mjs` now write per-workspace host descriptors to `<workspace>/hosts/<id>.json` without modifying `tool/harness-adapters/SHA256SUMS`.
- Starter installer `seed/` shrinks from 14,231 files (69.0 MiB) to ~1,380 files (~9.2 MiB), shipping all three minimal demos (`/wf`, `/wfa`, `/wfat`) with zero market-skill bloat.
- Public `EXPORT-MANIFEST.json` emits summary counts only for `removedFiles`, `redactedFiles`, and `workingTreeOverlayFiles` (no private filenames).

### Fixed
- Eliminated blind `AI_ROOT` overrides across all 15 engine/tool/helper readers (`ROOT_CONFLICT` / `ROOT_NOT_FOUND` fail-fast, non-retryable in `wf-runner`).
- Hardened `projector.py` `_coherent_legacy()` so tampered new-format skills cannot bypass `local-tamper` rejection.
- Hardened `export-governance-public.mjs` with secret-content scanning, clean-tree fail-closed default (`--allow-working-tree-overlay` opt-in), `trae|codebuddy` exclusion, and mandatory `generate-starter-shell.mjs --check`.
- Note: `npm audit --omit=dev` reports **0** production vulnerabilities; 55 `development`-only Dependabot alerts (mostly transitive `tar` in `electron-builder`) are tracked for the `1.0.3` dev-dependency sweep.

## Starter Public Export (2027-01-02, lean layout)

### Changed
- Public export now uses the `starter` profile by default: the repository starts as a clean `local`-only workspace plus the product core (`architecture-manager/`), engine packages, and three minimal demos (`/wf game-scope-check`, `/wfa data-analyst`, `/wfat team-research`).
- Removed author-specific platform directories, `versions/`, `测试集/`, `docs-site/`, personal software recipes, market skill dump, and author process docs from the public tree.
- Added clean `AGENTS.md` and `README.md` starter templates and a slimmed `docs/doc-registry.json` covering only files present in the repo.
- Moved author host descriptors into the read-only reference directory `tool/harness-adapters/presets/`; active `hosts/` ships only `local.json` and `SHA256SUMS` is resealed over the final tree.
- Filtered `tool/registry.json`, `tool/team-group/registry.json`, `agent/registry.json`, and `software/registry.json` to exported resources only, with hashes recomputed from sealed `SHA256SUMS` bytes.
- `cli.mjs onboard-client` now accepts `--home <dir>` for isolated user-home testing/preview/apply (matching `bootstrap-detect` / `bootstrap-local`).
- `doctor` report now includes `localShell` (shell state of the `local` client) and the same value under `summary.localShell`.

## 1.0.1 / 2027-01-02 (Junction & Receipt Portability Hotfix)

### Fixed
- Fixed `BOOTSTRAP_VALIDATE_FAILED: VERSION_CONFLICT: invalid receipt root` during one-click local bootstrap (`projector.py validate`) on machines where `~/.codex` is a Junction/symlink pointing to another workspace checkout.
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
