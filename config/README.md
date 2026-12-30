# config/ 治理清单

`config/client-map.json` 是客户端（client）到运行平台（platform）、入口形态（dispatch）与映射状态（status）的**唯一机器可读映射源**。本目录只放纯数据配置，不放代码、凭据、运行状态或第二份映射清单。

## 映射文件身份

- schema：`ai-client-map/v1`
- 路径：`config/client-map.json`
- 平台：6 个（`codex`、`dsh`、`workbuddy`、`zcode`、`qoder`、`doubao`）
- 客户端：9 条（`workbuddy`、`codebuddy`、`doubao`、`trae`、`qoder`、`qoder-cn`、`codex`、`zcode`、`dsh`）
- 身份按 `id + sha256` 登记：`docs/doc-registry.json` 的 `client-map` 条目记录本文件字节哈希与长度；一致性由 `architecture-manager/scripts/check-governance-drift.mjs` 校验。
- 历史文件 `versions/delegate-pointers.json` 仅作历史证据与过渡期只读对照，不再充当映射真相。

## 字段与校验

- 顶层只允许 `schema`、`platforms`、`clients`；客户端条目只允许 `client`、`platform`、`dispatch`、`status`、`displayName`。
- `platforms` 非空且唯一；每个 `clients[*].platform` 必须属于 `platforms`。
- `dispatch ∈ {runnable, delegated, cli, control-only}`；`status ∈ {active, unverified}`。
- `runnable ⇒ platform == client`；`delegated ⇒ platform != client`。
- 缺失、不可读、JSON 非法或任一 schema 违规一律 fail-closed，返回 `CLIENT_MAP_INVALID`；不回退内置清单。
- 映射表合法但描述符、投射集合、写集、哈希、清单或回执不一致返回 `VERSION_CONFLICT`。
- 运行期未知 `--end`、未知 `--client`、client/platform 错配或空 `--client` 返回 `INVALID_REQUEST`。

## 消费方（均直接只读本文件，不维护第二份清单）

| 消费方 | 入口 | 用途 |
|---|---|---|
| 投射器 | `tool/harness-adapters/projector.py` | 派生 7 个投影壳，校验 `hosts/*.json` 的 `client`/`platform`/`dispatch` 一致性 |
| 内核 | `tool/wf-kernel/kernel.py` | 平台与 `--end`/`--client` 合法性、`_CONFIG_FILES` 键集合校验、来源前缀 |
| 项目状态 | `tool/wf-kernel/project_state.py` | 由 `platforms` 派生 actor 合法平台集合（6 个） |
| 薄桥 | `tool/environment-bridge/bridge.py` | 受管动词的平台与 `--client` 校验与透传 |
| 运行器 | `tool/wf-runner/sandbox.py` | 由 `platforms` 派生 `PLATFORM_DIRS`（6 个） |
| 管理台 | `architecture-manager/src/domains/platforms/harness-sync.mjs` | 派生平台组、可操作同步行与只读 `clientMap` 快照 |
| 管理台（核心） | `architecture-manager/src/core/platforms.mjs`（经 `client-map.mjs`） | 唯一注册平台集合 SSOT（`allPlatformIds`/`isRegisteredPlatform`/`resolveClientPlatform`） |

禁止在代码中散落第二份平台/client 合法值表；新增或删除客户端/平台必须同时改 `config/client-map.json` 与相关治理校验。
