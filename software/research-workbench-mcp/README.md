# Research Workbench MCP Bridge

科研研究系统的 MCP server 配方：系统作为 server 发出任务，宿主 harness 里的 agent 用
自己的模型回答，再把结果回填给系统。**server 不调用模型、不持有凭据、不写实体。**

## 本版本状态

- `softwareId`: `research-workbench-mcp`
- `version`: `1.0.3`
- `kind`: `mcp-stdio`
- 能力快照：**`frozen=true`**（2026-12-05 真实 stdio 探活）
  - `initialize` + `tools/list` 已实测：4 个工具，逐个记录 `inputSchema` 的 sha256
  - 完整循环已实测：`next → validate → submit → replay(replayed) → status(accepted)`，2 个任务
  - `liveProbe` 记录 serverInfo、协议版本、端点哈希与 `app/bridge_store.py` 哈希

**平台安装层（2026-12-05）**：本体已复制到 doubao 平台
`runtime/software/research-workbench-mcp/`，`bodies` 已登记；配方
`verify.versionCall` 已补为
`python -c "import mcp_server; print(mcp_server.SERVER_NAME + '/' + mcp_server.SERVER_VERSION)"`，
手工与网关 `live_capabilities` 均返回 `research-workbench-bridge/1.0.1`。

**仍未绿的一层**：网关真实调用在 dispatch 处报 `TRANSPORT_UNREACHABLE`。平台
`mcp-stdio` 把 `{capability,arguments}` 作为单个位置参数传给 body，而本 bridge 是
长驻 JSON-lines 服务、需要 `--project`/`--run-id`；这是平台网关的 dispatch 形态缺口，
不是本机权限，也不是安装或 versionCall 缺失。

## 协议内声明（agent 直接读到）

`initialize` 响应的 `instructions` 字段与四个工具的 `description` 均写明：

- 一个 server 实例只绑定一个 project + 一个 run；换项目或 run 必须改启动参数或新增
  `mcpServers` 条目，不得并发共用同一实例。
- 结果只能通过 `research_submit_result` 提交，不能写文件或直接写实体。
- agent 不得提供 `verified`、`sourceSha256`、`entityId`、`spanIds`、`claimId`；这些字段
  由系统生成并回核。
- 租约/deadline 过期或达到 `maxTasks` 后会被拒绝；阶段停住并保留检查点。

## 工具

| 工具 | 作用 | 是否写盘 |
| --- | --- | --- |
| `research_next_task` | 取一条待回答任务（租约） | 写请求状态 |
| `research_submit_result` | 提交结果；同 taskId + 同结果幂等 | 写结果 |
| `research_task_status` | 查状态、租约、尝试次数、结果摘要 | 否 |
| `research_validate_result` | 干跑校验形状/大小/禁止字段 | 否 |

## 安装与启动（平台侧）

1. 把科研项目里的 `mcp_server.py` 和 `app/` 包复制到
   `${platformRuntime}/software/research-workbench-mcp/`。
2. 启动（每个项目、每个阶段 run 一个实例）：

```text
python mcp_server.py --data-dir <projects-dir> --project <pid> --run-id <stage1-run-id>
```

3. 宿主以 MCP stdio 连接，先 `initialize`，再 `tools/list`，然后循环
   `research_next_task` → 宿主模型生成 → `research_submit_result`。

## 边界

- 只读写 `projects/<pid>/runs/mcp/<runId>/`，不写实体、不写数据库。
- 不读取 `.env` 或任何模型 key；agent 的额度归宿主。
- 结果里的 `verified`、`sourceSha256`、`entityId` 等字段一律拒绝；引文逐字回核、
  契约校验和落库仍在阶段代码里完成。
- 本发布不携带服务端本体、凭据或运行产物；已发布字节不可改写。
