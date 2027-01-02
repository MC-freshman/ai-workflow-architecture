# Publication boundary (starter profile)

This is a clean open-source starter export from private governance HEAD `0388612ec15d5c9fa45b3accfd1e0c42fc372a2e` using `--profile starter`. Private Git ancestry is not imported.

Included: the `architecture-manager` product source (excluding node_modules/dist/release/seed), the active flat tool packages required by the local engine plus the `/wf game-scope-check` and `/wfat team-research` demos, the `/wfa data-analyst` demo agent, software reference recipes `_connector`/`_gateway`/`architecture-manager-mcp`, filtered management registries, a ready-to-run local-only shell (`config/client-map.json`, `local/bridge/*`, `local/skills/*`), the local host descriptor (`tool/harness-adapters/hosts/local.json`), generic starter docs (including `docs/最高原则.md`, registered as `principles-sunmao`), `.github/` collaboration templates and CI/CodeQL workflows, `.githooks/` pre-push gate, root `.gitignore`, root `pyproject.toml` metadata, and the listed licenses `LICENSE` and `LICENSE-DOCS`. Author host descriptors are kept as read-only references under `tool/harness-adapters/presets/`.

Excluded: author private platform directories (`codex/`, `doubao/`, `dsh/`, `qoder/`, `qoder-cn/`, `workbuddy/`, `zcode/`), `versions/`, `测试集/`, `docs-site/`, `inbox/`, `share/`, all `*/runtime/` outputs, the full market skill library, non-exported team/workflow/pack/agent/software packages, author process docs, credentials and generated build output.

Licensing: code including `architecture-manager/` is licensed under the pure `MIT` License (`LICENSE`); documentation, definitions and governance specifications are licensed under `CC-BY-4.0` (`LICENSE-DOCS`). Original third-party LICENSE/NOTICE files and source licenses retain precedence. Repository automation (`ISSUE_TEMPLATE/`, `PULL_REQUEST_TEMPLATE.md`, `CODEOWNERS`, Dependabot, CI and CodeQL workflows) lives under `.github/`.

Non-sealed governance text uses local-path placeholders. A sealed package file that contained a personal local path was redacted and its package `SHA256SUMS` resealed for this public starter tree; see `EXPORT-MANIFEST.json`. Original third-party LICENSE/NOTICE files and source licenses retain precedence.

Regenerate with: `node architecture-manager/scripts/export-governance-public.mjs --profile starter --strict-seals <private-root> <empty-staging>`. Review and make an ordinary public commit; never push private history or force-push.
