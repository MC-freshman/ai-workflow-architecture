## Summary

<!-- What changed and why? Link related issues. -->

## Affected architecture plane

- [ ] control plane
- [ ] executor plane
- [ ] contract plane
- [ ] governance plane
- [ ] none (docs, tooling, or tests only)

## Verification

<!-- Paste exact command outputs, not just "tests pass". -->

## Hygiene checklist

- [ ] Zero secrets, tokens, credentials, or absolute personal paths added.
- [ ] Zero silent in-place modification of bytes covered by a sealed `SHA256SUMS` (intentional changes reseal explicitly and update registry digests).
- [ ] If `tool/harness-adapters/hosts/*.json` or adapter `source/` changed: `tool/harness-adapters/SHA256SUMS` resealed and `node architecture-manager/scripts/generate-starter-shell.mjs --check` passed.
- [ ] Tests added or updated for the changed behavior.
