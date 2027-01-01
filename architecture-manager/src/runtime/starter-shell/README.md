# 标准启动壳（starter-shell，生成物，勿手改）

本目录由 `architecture-manager/scripts/generate-starter-shell.mjs` 确定性生成，随安装包一起分发。
它是首次启动「一键初始化默认本地平台」使用的标准壳模板，不含凭据、绝对路径或机器相关信息。

内容：
- `config/client-map.json`：仅登记 `local` 本地母平台（runnable）；
- `local/bridge.json`、`local/bridge/runner-config.json`、`local/bridge/capabilities.json`：轻量本地平台配置（不强制 WSL、不绑定软件配方，能力未实测）；
- `hosts/local.json`：`local` 宿主描述符（`activation.status` 始终为 `unverified`）；
- `skills/{wf,wfa,wfat}/SKILL.md`：按当前 harness-adapters 源与渲染哈希预渲染的入口技能；
- `manifest.json`：逐文件 sha256 与适配器源/渲染指纹。

校验：`node architecture-manager/scripts/generate-starter-shell.mjs --check`。
