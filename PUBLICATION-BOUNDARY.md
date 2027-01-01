# Publication boundary

This is a file export from private governance HEAD `64f14acb097d2605f2e51e5928884500d21d3f6f`. Private Git ancestors are not imported.

Included: governance text, tool/agent/software registries and immutable resources, reviewed platform bridge text, docs-site sources, architecture-manager source and the historical Apache-2.0 reference snapshot.

Excluded: inbox contents, all platform runtime directories, credentials, installed software directories and bytes, environments, caches and generated build output. Since the 2026-12-13/14 flattening, `tool/`, `agent/`, and `software/` use flat resource roots without nested `versions/` subdirectories; legacy pre-flatten public `versions/` subtrees remain preserved in earlier public Git history (`293b9e20` and earlier) rather than copied inside flat sealed roots (which would fail `runtime_core.py` `SHA256SUMS` checks). Installers are separate GitHub Release assets. Non-frozen governance text uses local-path placeholders.

Original third-party LICENSE/NOTICE files and source licenses retain precedence. The reference snapshot keeps Apache-2.0. The former standalone architecture-manager repository carried no separate license; consolidation does not add a new grant for that subtree.

Regenerate from the private source using `architecture-manager/scripts/export-governance-public.mjs --strict-seals <private-root> <empty-staging> <previous-public-checkout>`. Review and make an ordinary public commit; never push private history or force-push.
