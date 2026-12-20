# wfat 入口（生成物，勿手改）

generated: true
rendererVersion: environment-bridge/0.1.0
platform: qoder
sourceSha256: af2e53b230fbdf67

本入口只做一件事：调用环境环的桥。

根解析（全壳同一规则）：`AI_ROOT` 若已设置就用它；否则从本文件所在目录向上（本层 + 最多 6 层）找同时含 `tool/`、`agent/`、`software/` 三个目录的目录作为仓根；找不到按结构化错误停下，不回退固定盘符根。下文 `<仓根>` 即该目录。

1. 解析桥根：`<仓根>/tool/environment-bridge`（扁平资源根）。
2. 解析宿主：读 `<仓根>/qoder/bridge/qoder-config.json` 的 `interpreters['.py']` 或 `runner.python`。
3. 调用：
   - 摘要：`<宿主> -B <仓根>/tool/environment-bridge/bridge.py summary --project <项目> --state-root <仓根>/share/projects`
   - 运行：`<宿主> -B <仓根>/tool/environment-bridge/bridge.py call --request <ai-call/v1 请求文件> --end qoder`
4. 不手写技能/专家/MCP/版本；版本由 kernel 解析。

若桥或内核缺失：按四段式报错，不隐式回退。
