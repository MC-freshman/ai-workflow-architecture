# xmind-mcp

给 XMind 做的完整型 MCP Server，放在本仓 `software/` 第三共享仓下，按三仓同构形态管理：

```
xmind-mcp/
├── current.json                 # ai-software-pointer/v1 版本指针
└── versions/
    └── 1.0.0/                   # 唯一发布版本（已发布版本只读）
        ├── server.mjs           # MCP 入口（stdio）
        ├── lib/                 # 双格式内核 / 模型 / 转换 / 联网 / 本机联动
        ├── schemas/             # 每个工具的 input schema（运行时自证生成）
        ├── selftest/            # 离线 + 联网自检
        ├── recipes/windows.json
        ├── manifest.json  capabilities.snapshot.json  SOURCE.json  SHA256SUMS
        └── README.md            # 完整文档（工具清单 / 接入 / 实测 / 局限）
```

- **当前版本**：`1.0.0`（见 `current.json`）
- **能力**：41 个 MCP 工具 + resources + prompts；本地 `.xmind` 读写编辑、9 种导入导出、XMind 8 与 2020+ 双格式、联网检索公开导图成果
- **已登记**：`E:/ai/software/registry.json`
- **接入配置**：`<local-user-path> 的 `mcpServers["xmind-mcp"]`

详细用法、工具速查表、在线数据源实测结论与局限见 [`versions/1.0.0/README.md`](versions/1.0.0/README.md)。

自检：

```bash
cd E:/ai/software/xmind-mcp/versions/1.0.0
node selftest/selftest.mjs            # 离线
node selftest/selftest.mjs --online   # 含真实联网通道
```
