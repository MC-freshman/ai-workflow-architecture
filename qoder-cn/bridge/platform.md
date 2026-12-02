# qoder-cn

> **2026-11-27方案Q现行状态**：qoder-cn已注销独立平台注册，`bridge.json`已移除；本页仅保留Qoder CN客户端安装位与历史接入证据。`/wf`、`/wfa`、`/wfat`统一委托qoder，新run只写`qoder/runtime/runs`；旧22个run与40个智能体原址保留。下方2026-11-26及以前均为历史读数。


> **2026-10-30 读盘状态**：`wf-runner 0.13.1` / `runtime-contracts 1.6.0` / `repo-lint 0.7.0`（本平台 `qoder-cn/bridge/qoder-cn-config.json` 实测）；入驻 journal 11/11 步 complete（native auxiliary），矩阵 **92 PASS / 0 FAIL**。下方按日期保留历史。
> **2026-11-05 现行命名基线**：`versions/架构3.7.0.md`；本页下方早期段落按日期为历史读数。
客户端目录ID：qoder-cn（不是运行平台）；管理台不再为其生成平台接入配置，历史接入状态以原有journal、矩阵与客户端回环证据为准。


## 2026-11-18 原生智能体与专家团导入

> 用户 2026-11-18 指令：Qoder 更新智能体/专家团后，把仓库 agent（wfa、wfat）导入 qoder-cn。

- **来源（只读）**：`agent/registry.json`（36 条，排除 `agent-team` 编排器——由 /wfat 承担）、`tool/team-group/versions/1.0.0/teams/{sw-dev,research,novel}.yaml`（角色与描述）。
- **生成物（平台自有，勿手改）**：`qoder-cn/agents/`（40 个原生智能体 .md + manifest.json + README）与 `qoder-cn/plugins/ai-workflow-hub/`（`.qoder-plugin/plugin.json` + `skills/{wf,wfa,wfat}/SKILL.md`，插件版本 1.2.0）。生成器 `qoder-cn/runtime/maintenance/agent-import-20261118/build-import.mjs`（build / install / verify 三模式）；升级共享专家后重跑重装即可。
- **团队命名**：写软件团（5 角色）/ 文献研究团（4 角色）/ 小说创作团（4 角色）→ 33 个团队角色文件中 13 件（跨团复用同一专家，一角色一件）；其余 27 位专家为独立智能体；每件文件尾部含来源 `id@version` 与 prompt sha256，清单逐文件 sha256。
- **安装目标**：`%USERPROFILE%.qoder-cnagents` 与 `%USERPROFILE%.qoder-cnskills{wfa,wfat}SKILL.md`（客户端自有用户级存储；wf 保持既有）。已被覆盖的旧文件在维护目录 `backup/` 留副本与哈希（install-backup.json）。
- **实测读数（2026-11-18）**：build 40 件 OK；install 42 件（40 智能体 + wfa/wfat），verify `VERIFY_OK agents=40`（frontmatter/来源哈希/清单哈希/安装一致性/配置键/驱动路径全过）；wfat 技能已在本会话技能列表热加载可见；驱动负例冒烟 `start-team --team team-nonexistent` → 结构化拒绝 `UNAUTHORIZED`，且 **runs 7→7 零落盘**。
- **默认配置批次（2026-11-18 定稿）**：40 件统一 frontmatter：**模型=跟随系统（不写 model 字段；用户 2026-11-18 裁定，首版 dfmodel 与占位模板写法均废止）**、permissionMode=auto、skills=wf/wfa/wfat+office 三件、plugins=三个 marketplace 引用（尝试写入，UI 以客户端档案为准）；执行位置/生效范围/工具白黑名单属客户端档案项。
- **边界**：共享仓零写入；未改 `capabilities.json`（不参与 conformance 判定）；`runtime/entry-skills-export/plugin` 为管理台旧导出（无 wfat），本包为现行真身；**客户端 UI 中是否显示为新智能体/专家团须用户肉眼回环确认**（只读不可验，D-162 同族口径，不谎报）。
- **待办**：首次真实 `/wfat` 团队任务（会创建真 run，属业务动作，须用户点名）；Qoder 客户端若支持“专家团”分组配置，按写软件团/文献研究团/小说创作团三组手工归组即可（命名前缀已对齐）。

## 2026-11-27方案Q现行边界

- **无独立运行身份**：不拥有`bridge.json`、`runsRoot`或onboarding；三入口插件与用户级技能均以qoder config为唯一宿主。
- **旧运行数据只读保留**：`qoder-cn/runtime/runs`现有22个终态run不删除、不迁移、不新增；历史journal 11/11与矩阵92 PASS仍可回读。
- **CN客户端本体识别保留**：`E:\ai\qoder\qoder-cn\Qoder CN\`保持原地，仅作为Qoder CN客户端版次识别，不再作为qoder-cn平台native认证项。
- **原生智能体保留**：40个智能体与manifest保持原字节；后续共享专家升级由qoder宿主侧统一处理。

## 2026-11-27 口径裁定：现行六台

- 用户 2026-11-27 裁定：**现行运行平台为 6 个**——`codex` / `dsh` / `workbuddy` / `zcode` / `qoder` / `doubao`。
- `qoder-cn` **退出平台分母**：`capabilities.json` 标 `retired=true`、`qoder-cn-config.json` 标 `deprecated=true`、`client-adapter.json` 标 `retired=true`，三者仅供历史回读。
- 22 个终态 run、11/11 journal、92 PASS 矩阵**零迁移、零删除**；不再计入当前平台数、不再参与 conform 并集。
- 本条与「方案Q 现行边界」合读：方案Q 讲职责怎么走，本条讲分母怎么算。
