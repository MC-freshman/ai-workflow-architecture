---
name: wfat
description: "召唤专家团执行任务（/wfat）。"
---

# wfat 入口（生成物，勿手改）

generated: true
adapterSourceId: harness-adapters
platform: architecture-manager
dispatch: control-only
sourceSha256: 5f60d6b0592e61523dec0f1c4f970fb530a966db635280e21b8d081f300e3266
coreRendererSha256: 4d87a2023b67254377be44c2e690c9ba4105f1269077cde08b287b592dcfeb51
descriptorSha256: b2a24d5cd433056d60ae8ad65951599d882e569909acd4027c834fcd593cedcc
rendererSha256: 4d87a2023b67254377be44c2e690c9ba4105f1269077cde08b287b592dcfeb51

本入口仅用于管理台只读核对，不提供任务派发。

# 环境环入口薄规则

1. 读 `share/memory/global.md`，按需读 `wiki/`、`notes/`。
2. 用宿主 Python 调 `tool/environment-bridge/bridge.py`。写入须先核对写策略和当次授权。
3. 原样呈递 `header` 与 `humanSummary`。只凭终态和项目回读确认完成。
