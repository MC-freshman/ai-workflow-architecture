# WorkBuddy Shared Resource Bridge

WorkBuddy uses the shared read-only registries:

- <仓根>/agent\registry.json
- <仓根>/tool\registry.json

Write run locks, logs and outputs below <仓根>/workbuddy\runtime.

Machine-readable bridge settings are in `bridge.json`. Both `workflow` and
`agent-workflow` modes resolve versions from the shared registries and write
run state only below the WorkBuddy runtime root.
