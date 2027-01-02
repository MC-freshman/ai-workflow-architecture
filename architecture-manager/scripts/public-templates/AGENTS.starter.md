# 榫卯（Sunmao）· 启动包

本文件是工作区唯一启动入口；本会话只是已接入客户端之一，不代表整仓权威。

## 1 身份与根
- 仓根为工作区根：优先环境变量 `AI_ROOT`，否则由当前目录向上最多 6 层查找同时含 `tool/`、`agent/`、`software/` 的目录；下文路径均为仓内相对路径。
- 默认仅登记本地平台 `local`（`local/bridge.json`、`local/bridge/runner-config.json`、`local/bridge/capabilities.json`，能力状态保持 `unverified`）。其他客户端经管理台「平台与接入」或 `node architecture-manager/src/cli.mjs onboard-client` 注册后使用。

## 2 真相在哪
- 共享三仓：`tool/`（工作流与引擎）、`agent/`（专家）、`software/`（软件配方）；身份 = `id`，内容指纹取资源根 `SHA256SUMS` 的哈希。三张管理表为 `tool/registry.json`、`agent/registry.json`、`software/registry.json`；团队另见 `tool/team-group/registry.json`。
- 跨端项目状态在 `share/projects/<id>/state.json`；客户端映射唯一源 `config/client-map.json`；文档索引 `docs/doc-registry.json`。
- 最高原则：好架构七准则 + 开源项目六准则详见 `docs/最高原则.md`，一切架构、导出与发布先对照验收。

## 3 怎么跑
- 入口技能：`/wf <workflow-id>`（本仓演示 `game-scope-check`）、`/wfa <expert-id>`（演示 `data-analyst`）、`/wfat <team-id>`（演示 `team-research`）。
- 真运行：`PYTHONUTF8=1 python -B tool/wf-kernel/kernel.py dispatch --end local --client local --mode <workflow|agent|team> --ident <id> --project <id> --objective <任务>`；摘要用 `python -B tool/environment-bridge/bridge.py summary`。
- 自检：`python -B tool/harness-adapters/projector.py validate` 与 `node architecture-manager/src/cli.mjs doctor --root . --json`。

## 4 约束
1. 不谎报读数：未实测就说未实测；`prepared` 或未验证不得写成完成。
2. 不擅自执行：共享仓写入、删除或改封条须先获用户授权。
3. 已封资源不原地覆盖：改动须同步更新 `SHA256SUMS` 与对应登记表哈希。
4. 写入只限工作区与所属平台目录，不跨平台读写他人 `runtime/`。
5. 平台配置与凭据只写在各自平台目录；文档索引与登记表以盘上实际文件为准。

## 5 汇报
- 版本（agent/workflow/skill + 解析来源）· 阶段（stage id + 状态）· 阻塞（结构化错误码 + 原文）· 恢复选项（下一步 + 需授权动作）。
