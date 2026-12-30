# 启动包 · 架构工作区（模板导出，勿手改）
本文件由 `architecture-manager` 的启动包模板确定性导出：改动只改 `architecture-manager/src/runtime/launch-pack/AGENTS.md.tmpl` 与 `docs/doc-registry.json`，再重跑导出器。本文件是唯一启动入口；本会话只是六个客户端之一，不是整仓权威。
## 1 身份与根
- 仓根 = 架构工作区根：`AI_ROOT`，或由当前目录向上 ≤6 层找同时含 `tool/`、`agent/`、`software/` 的目录；下文路径一律仓内相对。
- 六个运行平台目录：`codex` `dsh` `workbuddy` `zcode` `doubao` `qoder`——相互隔离；平台配置、凭据、缓存、日志与运行输出只写所属平台目录。
## 2 真相在哪
- 共享三仓：`tool/`（工作流）`agent/`（专家）`software/`（软件配方）；物品身份 = `id`（名字），内容指纹仅作校验，四张管理表（含 `tool/team-group/registry.json`）为桥（`manifest.version` 仅作标签）。
- 跨端项目状态 `share/projects/<id>/state.json`（共享记忆 `share/memory/`）；客户端→运行平台映射唯一源 `config/client-map.json`；文档索引单一源 `docs/doc-registry.json`；票仓 = GitHub 私有仓（`gh` 必须显式带 `-R`）。
## 3 怎么跑
- 入口：`/wf <workflow-id>`、`/wfa <场景|专家>`、`/wfat <团队|场景>`（统一委托，run 落本端 `runtime/runs/`）。
- 真 run：`PYTHONUTF8=1 python -B tool/wf-kernel/kernel.py dispatch`；四段摘要：`PYTHONUTF8=1 python -B tool/environment-bridge/bridge.py summary`。
- 派发时显式指定本端 `--end <platform> --client <id>`，按运行 ID 查询状态和交接结果。
- 调用失败或阻塞：先检查本端 `/wf` `/wfa` `/wfat` 入口技能是否已随工作区更新（管理台「适配源同步」；`stale-upstream` = 旧技能），过期先同步重试。
## 4 当前有效约束（六条）
1. 不谎报读数（未实测就说未实测；`prepared` / 未验证不得写成完成）。
2. 不擅自执行（共享仓写入、发版、切指针、删移文件须用户当次授权）。
3. 架构本体已发布字节不原地覆盖（发布 = commit + tag）；接入工具原地更新生效，不要求 commit + tag。
4. 写只经 `kernel.py guard`（平台目录边界不越）。
5. 不读别端 `runtime/`；路径一律仓内相对；`share/projects` 仅放真实业务项目，测试/验收经 kernel/bridge 须成对指定 `--state-root`/`--runs-root` 落在属主端 `<end>/runtime/tmp/` 下、二者互不包含且均不与生产 runsRoot 及共享 `share/projects` 互含（禁系统临时目录与仓根 `tmp/`，纯模块 pytest `tmp_path` 豁免）。
6. 不建未授权一级目录；各图自带约束见各图 issue 的「硬约束」节。
## 5 汇报四问
- 版本（agent/workflow/skill/pack + `resolvedFrom`）· 阶段（stage id + 状态）· 阻塞（结构化错误码 + 原文）· 恢复选项（下一步 + 需授权动作）。
## 6 要细节
- 按 `docs/doc-registry.json` 的 `id + path + sha256` 取原文（只引用不抄正文；当前登记 20 条）；项目细节走 project brief。
