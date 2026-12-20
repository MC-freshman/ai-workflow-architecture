# DSH Shared Resource Bridge

DSH uses the shared read-only registries:

- <仓根>/agent\registry.json
- <仓根>/tool\registry.json

Write run locks, logs and outputs below <仓根>/dsh\runtime.

Machine-readable bridge settings are in `bridge.json`. Both `workflow` and
`agent-workflow` modes resolve versions from the shared registries and write
run state only below the DSH runtime root.
