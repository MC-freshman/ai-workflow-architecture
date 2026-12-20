# 环境环入口薄规则

1. 读 `share/memory/global.md`，按需读 `wiki/`、`notes/`。
2. 用宿主 Python 调 `tool/environment-bridge/bridge.py`。写入须先核对写策略和当次授权。
3. 原样呈递 `header` 与 `humanSummary`。只凭终态和项目回读确认完成。

## 入口与派发

`/wf` 用 `dispatch --mode workflow`，`/wfa` 用 `dispatch --mode agent`，`/wfat` 用 `dispatch --mode team`。

续步先 `summary --project <id>`，核对项目、运行端和 `runId`。按任务使用 `next`、`execute`、`submit`、`status` 或 `stop`。等待人工确认时停下。委托时保留 `[client:<id>]`。参数见桥的 `--help`。不读别端 `runtime/`。
