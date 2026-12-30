# qoder-cn 原生智能体（导入物）

本目录由 `qoder-cn/runtime/maintenance/agent-import-20261118/build-import.mjs` 从 `<workspace-root>\agent`（只读共享仓）渲染生成，勿手改。
- 团队：写软件团 / 文献研究团 / 小说创作团（对应 /wfat 的 sw-dev / research / novel，角色描述取自 team-group 的 teams/*.yaml）
- 独立专家：注册表中除 agent-team（编排器，由 /wfat 承担）外的全部专家
- 模型：跟随系统（不写 model 字段）；permissionMode=auto；skills=wf/wfa/wfat+office 三件；plugins=三个 marketplace 引用（尝试写入）
- 每个文件末尾含来源 id@version 与 prompt sha256；升级专家后重跑生成器并重装
- 清单：manifest.json（逐文件 sha256）；安装目标：~\.qoder-cn\agents\
