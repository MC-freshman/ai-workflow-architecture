---
name: wfa
description: "以专家模式调用共享流程（/wfa）。"
---

# wfa 入口（生成物，勿手改）

generated: true
adapterSourceId: harness-adapters
platform: local
client: local
dispatch: runnable
sourceSha256: 5f60d6b0592e61523dec0f1c4f970fb530a966db635280e21b8d081f300e3266
coreRendererSha256: 4693abcd997135925712948b0b89223a36d1512c0b057936b2783fb2f571d253
descriptorSha256: adc8fc0060239d0a23adb8bdc3755cfbd36f5c8494105f0b9bd576bb1f73f810
rendererSha256: 4693abcd997135925712948b0b89223a36d1512c0b057936b2783fb2f571d253

来源标记：`[client:local]`

本入口参数：`dispatch --mode agent --ident <expert-id> --end local --project <id> --objective <任务> --client local`。

# 环境环入口薄规则

1. 读 `share/memory/global.md`，按需读 `wiki/`、`notes/`。
2. 用宿主 Python 调 `tool/environment-bridge/bridge.py`。写入须先核对写策略和当次授权。
3. 原样呈递 `header` 与 `humanSummary`。只凭终态和项目回读确认完成。

## 入口与派发

`/wf` 用 `dispatch --mode workflow`，`/wfa` 用 `dispatch --mode agent`，`/wfat` 用 `dispatch --mode team`。

续步先 `summary --project <id>`，核对项目、运行端和 `runId`。按任务使用 `next`、`execute`、`submit`、`status` 或 `stop`。等待人工确认时停下。委托时保留 `[client:<id>]`。参数见桥的 `--help`。不读别端 `runtime/`。
