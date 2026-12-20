# architecture-ops: versioned shared governance (extracted from platform workspaces, F10).
# Tools here take a platform --config and act only on that platform's bridge (defaults)
# and read shared tool/agent resources. They never write shared state or another platform.
#
# Map 3 / 1A flat resource model: a resource root is tool/<id>, tool/skills/<id>,
# tool/packs/<id> or agent/<id>, carrying manifest.json + SHA256SUMS; manifest.version is a
# label only. No current.json is read and no versions/<semver> directory is required, so
# switch_current / switch_defaults retired here (no exports, no CLI subcommands, no tests).
