# E:\ai 工作区规则

开始任何任务前，先阅读 `E:\ai\AI_ARCHITECTURE_SYSTEM_PROMPT.md` 和 `E:\ai\agentic-workflow-master-manual.md`。

**架构基本原则（上位，全文与判据见 `versions/架构基本原则.md`；本文件其余条款与它冲突时以它为准并回改本文件）**

- **BP-1 三仓骨架不可变，仓的数量可变**：`tool`+`agent`+`software` 三共享仓的存在与职责划分不得被任何版本升级、平台接入或工具整合取消、合并、降级，也不得在平台目录内另建平行功能面绕过它。**仓的数量可变（2026-11-18 修订）**：允许新增共享仓以承载新能力品类，须同时满足①通过审计（职责边界 / 是否重复现有职责 / 与既有仓的边界 / 依赖方向是否成环，四项逐条出结论）②经用户本人明示授权；未过两条不入本文件的一级目录清单、不得被任何平台绑定。**同构五项**（`current.json` 指针 / 语义化 `versions/` 目录 / 逐版本 `SHA256SUMS` / 依赖锁钉版 / 一句话切默认）**自 2026-11-18 起降为功能完善后的次选保障**，不再作为准入条件——功能优先，形态与密封后补，但须登记待补；四项未齐时仍守三个底线：资源可按 id + 版本查到、已发布版本不得原地覆盖（覆盖须留旧副本与变更说明）、新增或改动有审计记录。仓内只放可冻结、可跨平台共享的文本；本体、凭据、运行产物、平台状态不入仓（`software/phpStudy_64/` 曾为唯一已登记存量例外——**该例外对象已不在盘上：2026-09-19 实勘灭失、2026-09-22 读盘二次确认不存在**，登记见 `versions/架构3.0.0-文件地图.md` 附 2 第 5 条及其 `KNOWN_ABSENT` 白名单；条款本身保留，但**自此无任何对象，不得据以新增任何仓内本体**）。**环境需求只有三条归属路（1.6，2026-09-22）**：某个 skill / 工作流 / 场景跑起来需要的解释器、库、外部程序，只能装在 ① agent 里（随专家 `dependencies`/`requiredProfiles` 钉版）、② skill 里（只声明 profile 键或 `dependencies.software` 钉版，仓内不放真实字节）、③ 所属 platform 的 `runtime/` 里（按 recipe / `scriptEnvironmentRungs` 装，按 BP-7 隔离登记）——三选一**并写明选了哪条**；不得为某个领域在根级另建永久专用环境。
- **BP-2 平台对等**：所有已接入平台在能力面上对等。能力并集由共享侧从三仓 registry **集中算出一次**、对所有平台逐字相同；平台"接入完成"的判据 = 协议层对该并集 **0 个 `declaredAbsent`**；业务能力覆盖按端已实测清单另报，两级不得合并（2026-11-30 修订）。作者、搭建者、发布者、定稿会话的身份**不产生任何运行时能力**。未达到的差异只能是**时间差**并列待补台账，不得写成永久分层或"本平台不支持"。共享代码/契约/配方中禁止平台专有常量、venv 路径、发行版名、release 特例；每平台用自己的 config 独立复验，**结论不互抄**。功能不得被固定开销封顶——"更严谨"不是让功能用不了的理由，档位只管开销、永不管"能不能用"。
- **BP-3 验收与接入最小量**：三仓的目的是**共享**。除必要的时间和 token 消耗外，验收、接入、认证、演练一律最小量（"更严谨"本身不构成正当理由）。五条硬约束：风险比例、内容哈希增量优先、机器可判项收敛成**单条 `conform` 命令出 pass/fail digest**、只留能抓真失败的检查、全矩阵只在**首次平台接入**与**引擎/契约大版本升级**两个时刻跑。新增/升级一个复用已声明能力 Profile 的资源 = 索引追加 + `--only <id>` 单格冒烟，**零平台改动、零全矩阵、零逐平台重认证**。新增任何验收或接入步骤前先过三问：① 抓的是不是真失败？② 能不能增量？③ 能不能并进同一条 `conform`？三问不过不得写入方案。
- **BP-4 跨平台同一项目语义**：一个项目拆成多个 run、分布在多平台/多会话执行时，功能面、版本语义与操作方式必须与在单一平台连续执行**等价**。"无缝"的定义域是 **run 粒度的续跑等价**（一次交接即可在另一平台接着干，零手工拼装、前后钉版一致）；进行中的单个 run 不做在线热迁移（设计边界，非缺口）。**一项必需机制 + 一项可选保障（2026-11-18 修订，由两项减为一项）**：① **续跑版本一致性校验**（不一致须明确警告或拒绝，不得静默换版）——**缺失即视为未满足本条**；② **可回读的带 sha256 交接载体**（`handoff-bundle/v1` 或用户指定的共享路径）——**降为可选**，可用人工拷贝、共享目录或会话内转述过渡，缺失只登记待补、不阻断项目推进；任何平台不得直读别平台 `runtime/` 这一条不变。**并行与跨平台资源仲裁自 2026-09-22 起不再是必需项**：原"必须建一个不属于任何平台的中立状态层目录""互斥键须在所有平台之间有效""并行是一等能力（共享编排模板）"三项**撤销**，已实现的机制（交接包、不一致即拒、3.0 网关锁表）作用域如实声明为**同一平台内**。**明写的代价**：同一项目副本被两个客户端同时开工时不会被任何机制发现或阻止，两边会互相覆盖——不得写成"已提供跨平台互斥"。
- **BP-5 分步实施与完成判定**：任何架构更新、迁移、平台接入、发布或修复方案，**进入执行前必须给出有序 P 步表**（`P1…Pn`）；没有 P 表的方案只是议题，**不构成实施授权**。单个 P 控制在 **2–3 小时墙钟**、内部再分 **2–4 个子块**，每个子块结束时必须处于**可安全停手**状态（不留半截写入、不留在途 run、结论与产物已落盘且可回读）；**切块的正当理由是人的作息，不是任务的逻辑边界**。批准后一律照案执行：不即兴扩范围、不顺手重构、不中途改设计，执行期新发现的**非阻断缺陷只做登记**（现象 / 复现条件 / 影响面 / 初步定位 / 建议处置），项目收口后统一另出一份修复方案（另立 P 表）。**P 表全部按其预先写明的判据跑完即＝该次更新完成**：同一轮内不得追加验收项、不得提高判据门槛、不得出现"跑完了还不算完成"（加码的唯一合法时点是方案定稿之前，等待型观察项归完成后的维护期）。完成＝判据满足 + 既有产物（`run-lock.json`、事件流、产物哈希）本来就在写并可回读，**红线不因本条削减**。
- **BP-6 入库先行**：任何架构更新 / 平台接入 / 发布 / 修复，在宣布完成前必须把治理文本与平台配置面提交进根仓 git，且**破坏性动作之前必须先有可回滚的 commit**；推送前过凭据 / 本体 / 大文件扫描，禁止强推，无共同祖先的导出仓不得强推。收口报告必带四项读数（HEAD sha、白名单内 `git status` 为空、远端与本地一致、入库时间早于破坏时间）。没有入库读数的「完成」按谎报处理。
- **BP-7 不可入库件隔离与备份**：进不了 git 的东西（venv、密封脚本环境、软件本体、真机数据目录、大缓存）必须①按平台隔离在 `<platform>/runtime/` 内（共享件不得出现其绝对路径，一台坏不波及其他台）；②在 `inbox/backup/<platform>/` 留登记——可重建件交「重建配方 + 逐文件 sha256 + 一条重建命令」，不可重建件留完整副本，含凭据者显式标注且不出库；③**经一次真实恢复演练才算备份**，没演练过的按未备份处理。`inbox` 自此分为 `backup/`（备份）· `archive/`（归档）· `trash/`（垃圾桶），仍不自动发现、不执行、不删除。

**与平台隔离的关系（BP-4 的划界裁定）**：平台隔离不被废除，但按内容类型划界——**归平台**：平台配置、凭据、缓存、日志、run 私有一手证据、本体安装位、**网关的平台内锁表**；**必须可跨平台读回**（经带 sha256 的交接载体，不直读别平台 `runtime/`）：续跑所需的项目可写状态、跨 run 版本锁、已完成阶段的结论与产物摘要。即"运行**私有**产物只写本平台目录；被声明为**项目状态**的内容以带哈希的交接包或用户指定路径承载，其他平台只经交接接口访问"。红线（已发布版本只读、run 必钉版、哈希可回读、不谎报、未授权不写共享仓/不建一级目录、**档位口径全工作流统一**、主机执行降级须当次同意）不因最小量、对等或无缝而削减。

已纳入正式架构的一级目录为 `codex`、`dsh`、`workbuddy`、`zcode`、`doubao`、`tool`、`agent`、`software`、`inbox`、`qoder`、`qoder-cn`、`versions`、`.zcode`，另含 2026-09-22 设立的 `docs-site` 与 2026-09-27 登记的 `architecture-manager`（前两项此前漏列本句、2026-09-29 补齐；`qoder-cn` 于 2026-10-28 经图形化入驻登记，同日补入本句；`测试集` 于 2026-11-30 经用户授权设立，作为架构相关测试的集中存放处，只放测试脚本与说明，不放运行产物与凭据；`share` 于 2026-12-02 经用户授权设立（P-project-state 方案），存放**跨端共享的项目状态（`projects/`）与共享记忆库（`memory/`）**，只放状态 JSON、锁文件与记忆文本，不放 run 产物、凭据与项目正文，不入 git 白名单，登记与审计见 `versions/P-project-state-共享项目状态方案-20261202.md`）。**`ai学习笔记` 不再是根级一级目录**：它从未在根级建出实体（差异登记见 `versions/更新日志.md`），2026-09-29 由用户迁入 `inbox/ai学习笔记/`，按 `inbox` 三区职责作用户内容区对待。其中 `versions` 存放**架构版本文档**（**上位原则 `versions/架构基本原则.md`（BP-1~BP-7，BP-1~BP-4 于 2026-09-18、BP-5 于 2026-09-19、BP-6 与 BP-7 由用户 2026-09-20 深夜授权、2026-09-21 落笔确立，全部治理文档从属于它）**；当前命名基线 **`versions/架构3.7.0.md`**（2026-11-05 定稿，治理基线收编与工程化闭环；`versions/架构3.6.0.md` 为历史基线，原文不改）；**4.0.0 代际已于 2026-11-30 按 `versions/架构4.0.0-多阶段实施方案-20261130.md` 收口（P1–P22 闭合、§14 = 6 成立 + 1 部分成立），`versions/架构4.0.0.md` 为规划基线，执行口径以该方案为准**，**`versions/架构3.0.0.md`** 为软件第三仓与三仓同构基线（2026-09-21 定稿，登记框架侧实测；其"只覆盖 qoder 一个平台"的定稿口径已于同日由 codex、workbuddy 两平台的采纳超出，三家读数见 `versions/平台接入清单.md` §8.18–§8.19 与 `versions/架构3.0.0-文件地图.md` 表 B），其下 **`versions/架构2.0.0.md`**（2026-09-18 定稿，配套 `架构2.0.0-迁移指南.md`、`架构2.0.0-恢复手册.md`；**其 §9 平台表与 §10 归属表仍是平台状态的现行载体**，3.0 不改写它），2.1.0 增量的账在 `versions/平台接入清单.md` §8.15，3.0.0 增量的账在 §8.17 与 `versions/架构3.0.0-定稿实施表-20260920.md`；`versions/架构1.0.0.md` 为**冻结历史基线**，原文不改），既不是运行平台，也不作为工作流/专家资源。其中 `.zcode` 是 **ZCode 客户端的工作区级配置目录**（2026-09-14 经用户授权登记），只放命令与技能的工作区副本，不放运行输出、凭据或平台状态。其中 `.workbuddy` 是 WorkBuddy 客户端的工作区级状态目录（2026-10-10 经用户授权登记），只放客户端工作区 memory 等状态与 wf/wfa 入口技能的工作区副本（2026-10-14 经用户授权扩展；客户端从 `.workbuddy/skills/` 加载已实测确认；技能副本为渲染产物不入 git，真身是 architecture-manager 的 entry-skills 模板），不放共享件、不放运行产物、不含凭据；`antigravity/` 空目录已于同日移除。其中 `software` 是 **架构 3.0 第三共享仓库**（2026-09-18 经用户授权设立），存软件配方（manifest/能力快照/schema/recipe/selftest/说明书），**不存软件本体**；本体由各平台按 recipe 装进自己的 `runtime/software/`。其中 `qoder-cn` 是 **Qoder CN客户端安装位**（2026-10-28曾登记为第7个平台目录；2026-11-27按方案Q注销独立平台注册，`bridge.json`已移除），保留 `qoder-cn/agents/`、`qoder-cn/plugins/ai-workflow-hub` 与历史 `runtime/`；`/wf`、`/wfa`、`/wfat` 统一委托qoder，新run只写 `qoder/runtime/runs`。历史11/11与92 PASS保留为历史证据，不再占运行平台分母。不得未经授权创建清单之外的一级目录。`claude code` 仍仅作现状登记，未自动纳入正式平台接入面。

`codex`、`dsh`、`workbuddy`、`zcode`、`qoder`、`doubao` 是相互隔离的**运行平台目录**（`qoder` 于 2026-09-15 按 `invocation-adapters-spec.md` §9 八项接口接入、以 `ops/invocation_matrix.py` 的 FAIL 0 为判据升格，平台章见 `qoder/bridge/platform.md`；`doubao` 于 2026-09-16 按同一判据升格，矩阵 `PASS 38 / EXPECTED 2 / FAIL 0`，平台章见 `doubao/bridge/platform.md`；`workbuddy` 于 2026-09-16 按同一判据升格为运行平台，矩阵 r3 `PASS 38 / NEEDS-INPUT 0 / EXPECTED 2 / FAIL 0`，因会话沙箱子进程限制按 `--only` 分片执行后机械合并、provenance 留档，平台章见 `workbuddy/bridge/platform.md`）。`qoder-cn` 于2026-11-27按方案Q注销独立平台注册，仅保留客户端安装位；历史11/11与92 PASS见 `versions/平台接入清单.md`。平台配置、凭据、缓存、日志、运行输出和工作区只能写入所属平台目录；一个平台不得修改另一个平台的配置、状态或工作区。总框架与分章入口见 `HANDOFF.md`。

`tool` 是共享工作流仓库，`agent` 是共享专家仓库，`software` 是共享软件配方仓库（架构 3.0）。已发布版本只读且不可覆盖。新版本必须创建新的语义化版本目录，并通过 `current.json` 切换。software 仓库只存配方文本，不存软件本体；本体由平台按 recipe 获取/校验/启动。

任何 agent / workflow 运行开始时都要固定 agent、工作流、技能、能力包及依赖版本，并将版本和解析来源记录到所属平台的 `runtime\runs\<run-id>\run-lock.json`。专家内部调用服从精确 `tool-lock`；本平台默认覆盖不能改变共享 `current`，也不能绕过专家锁。

**档位口径对全部工作流统一生效**（2026-09-22 起不再点名数模，细则见 `invocation-adapters-spec.md` §3.1）。未写档位 = **草稿**（只做点名范围；不 INIT 已有项目、不重跑求解器/扫描、不扫参、不独立验证、不过严图、不冻结）。写「过图」才跑非严格 QA；写「交稿」才走该流程声明的全部阶段并冻结。未达交稿档不得称为已验证或已冻结。禁止用 runner INIT 清空已有项目。**数模（`math-modeling-programmer` 与其工作流）自此与其它 agentic workflow 等同**：不再有专属链路、不再有专属环境、不再有"交稿须转某平台"式的跨平台特例；其科学栈需求按 BP-1 §1.6 三选一归属（agent / skill / 所属 platform）并写明落在哪一处。已发布的数模工作流与专家字节一字未动（红线 1），引擎 `rigor` 三档照旧。

纯文档维护不虚构业务运行。需要维护留痕时使用本平台的维护记录，明确 `agent/workflow = null`、未执行工作流，所盘点版本仅作快照；不得作为可恢复业务 run。

不确定归属的内容先登记，查引用与占用后才隔离到 `E:\ai\inbox`；冻结期间或仍在使用时保持原地。`inbox` 不自动发现、不执行、不直接删除。

**目录维护约定（2026-09-30 整理增补，与 `HANDOFF.md` 第五章同文）**：① 治理文本（根级文档、`versions/`、三仓 README、各平台 `bridge/`）不得把 `inbox/` 内对象当作现行依赖或配套入口引用；`inbox/archive/` 的历史指针只允许「跳转页 / 证据登记」形态，`inbox/trash/` 内对象不得被任何治理文本引用。② 各平台 `workspaces/` 只放活跃项目；赛后或已完结项目入 `inbox/archive/`（压缩包 + MANIFEST + 逐文件 sha256，解压复算全部一致后才删原件）。③ 备份只入 `inbox/backup/<platform>/`，临时件只入 `<platform>/runtime/tmp/`，根目录不落地临时文件。④ 任何移动先全量查引用（含 bridge 配置），移动与引用修订同批完成，移动后同盘核对文件数与字节数。⑤ 新增一级目录须用户授权，并同步 AGENTS.md / 系统提示词 / HANDOFF 三处清单。

工作流改造以 `E:\ai\agentic-workflow-master-manual.md` 为当前主入口，`E:\ai\invocation-adapters-spec.md`、`E:\ai\HANDOFF.md`、`E:\ai\post-competition-closeout.md` 作为配套来源和历史附录。2026-09-07 的三份早期底稿（实施计划 / 优化计划 / 里程碑手册）已随 Phase 0–4 全部执行完毕而作废，2026-09-30 摘除其 inbox 路径引用，不再作为配套来源。候选版本、命令和目标能力不是实施授权。

2026-09-18 前后的实施状态（历史段；现行见下方 2026-10-30 段）：主方案序列 `Phase 0 → 1 → 5A → 2 → 3 → 4` 已全部执行完毕；`G1 / G2 / G3` 三道门已全部闭合（2026-09-14）；**架构 1.0.0 已于 2026-09-15 定稿**（`versions/架构1.0.0.md`，§9 平台表于 2026-09-17 按实测修订，**现为冻结历史基线**）：四条验收要求按接口口径达标（默认指针矩阵 PASS 38 / EXPECTED 2 / FAIL 0，判据是 prepare→next→stop 可调用，不是业务跑完），默认已切换（数模工作流 1.7.2 / 数模专家 1.9.0、`expert-task 1.1.0`、`game-builder 1.8.0`、`novel-writer`/`software-engineer`/`security-researcher 1.4.0`、`visualization-engineer 1.6.0`、`repo-lint 0.2.1` 等），两条例外已登记（`wf-runner` 设计如此、`repo-lint` 平台能力缺口——**该条到 2.0 已改为「版本对齐例外」，缺口本身在 D04 只读绑定下闭合**）。已接入五平台：`codex` / `zcode` / `qoder` / `doubao` / `workbuddy`；`dsh` 未接入。**zcode 2026-09-17 重建**：不继承脚本沙箱、peer、MCP、数模求解链。仍开放：`repo-lint` 两条闭合路径、~~C5 未实测~~（**C5 已于 2026-09-18 实测**，但结论只到「无撕裂 + 争用即拒」，不得写成「两并发都成功」）、`U4`（claude code 目录实查不存在）与 `U5`（inbox 终局）。早期“只到 Phase 1”为历史授权，不再作为当前边界。

**架构 2.0.0 已于 2026-09-18 定稿**（`versions/架构2.0.0.md` 正式基线 + `架构2.0.0-迁移指南.md` + `架构2.0.0-恢复手册.md`）。四条硬门按 zcode / qoder **各自证据**成立（不互抄）；引擎新增 `executionBackend` / `scannerRelease` / `projectWriteRoots` / `peerDispatcherModule` 四键，独立契约包 `runtime-contracts 1.1.0`，`ai-platform-descriptor/v2` 分面预检，入口版本可省略/`current`。**共享 `current` 已于 2026-09-19 切换**（`wf-runner 0.7.8` / `repo-lint 0.3.0` / `runtime-contracts 1.1.0`，清单 §8.9/§8.10），选版与指针是两套机制：**zcode 生产已于 09-19 切 0.7.7 栈**（受影响面电池全绿、观察窗口 10:31 起算）；**qoder 生产接入面于 09-19 灭失，已按 2.0-F 还原配置面、2.0-G 重出证**（清单 §8.12：jail 边界 25/25、门1 真 script 阶段跑到 `succeeded`、门2 两条失败关闭负向面 + `platform-conformance` 9/9、矩阵 `PASS 38 / NEEDS-INPUT 1 / EXPECTED 0 / FAIL 0`；合表的门3/门4 qoder 列仍**待补**（该轮 P 表未排，登记 D-21）；09-18 那批 baseline 一手证据仍永久不可回读，只作文档转述）；codex / doubao / workbuddy 生产仍 0.6.0（显式钉版，BP-2 待补台账）。**定稿偏差三项**：zcode pilot→生产（09-19 闭合）、两平台四门终检合表（09-19 出表；qoder 列门1/门2 已于 09-19 2.0-G 重出证、门3/门4 待补，清单 §8.8/§8.12）、观察窗口（zcode 在走；qoder 原窗口作废，已随 2.0-G 自 09-19 15:08(+08) 按新字节重新起算），按 2.0.0 §10 与 BP-5 归类为维护/补接事项。四条共享侧缺陷已由 0.7.7 闭合（协议内 `delegate`、缺陷③ 两半、④、⑥ 的超时/篡改分离）；R2 定义漂移（0.7.0–0.7.7 workflow.yaml 自述停 0.6.0）已发 0.7.8 修正（清单 §8.10）；仍开放的是**全量→增量哈希**（2.1 成本项）。详见 2.0.0 §8/§10 与 `平台接入清单.md` §8.6–§8.12。

**〔2026-09-19 2.0-H 框架收口轮〕** 按 BP-5 把 2.0 的账分成**框架**与**平台**两类判：框架侧（三仓发布形态、引擎与契约字节、判据工具、文档自洽）在 `versions/架构2.0.x-框架收口与修复方案.md` 的 F-P1…F-P3 与 X-P1…X-P6 跑完时收口；平台侧（各平台生产接入、四门逐平台出证、能力地板到 0 `declaredAbsent`、48h 观察窗口）**一律移交各平台自己出证，结论不互抄**（BP-2 §2.6），本轮不代为宣布任何一项满足。逐条归属见 `versions/架构2.0.0.md` §10.0 与 §13；本轮新登记 D-22～D-26（含"门3/门4 的驱动脚本仍在盘上、缺的只有 fixture 与 baseline 产物"这一实测成本更正）。

**〔同日 2.0-X 修复轮已执行〕** 框架侧欠账按 `versions/架构2.0.x-框架收口与修复方案.md` 的 X-P1…X-P6 跑完：发布 **`wf-runner 0.7.9`**（D-15 协议交付固定 UTF-8 / D-16 交付失败不再伪装成入参不合 / D-12 可分类半）、`architecture-ops 1.1.0`（判据 harness 首次成为共享版本件，D-10 组）、`platform-conformance 1.1.0`（CON-04 逐字回读 `evidenceBindings`，D-11；`-t .` 运行命令，D-20）；共享 current 现值 `wf-runner 0.7.9` / `repo-lint 0.3.0` / `runtime-contracts 1.1.0` / 两个治理包 `1.1.0`。qoder 生产仍自钉 0.7.7。台账 `qoder/runtime/maintenance/2.0-X/`，账见清单 §8.14。

**〔2026-09-20 架构 2.1.0 框架侧执行轮（2.1-A）〕** 按 `versions/架构2.1.0-定稿实施表-20260919.md` 的 P1…P9 逐行跑完（框架侧）。发布三件，全部新目录、零改写已发布字节：**`wf-runner 0.8.0`**（A 轴三档 `rigor`：门禁执行 / seal 文档 / 往返次数按档增减，**功能面三档一视同仁**；每 run 一次权威环境哈希 + 之后增量复用，实测 7 100 文件全量 87.8 s → 增量 23.6 s、比值 0.269 ≤ 1/3；§3.2 脚本执行降级阶梯 `kernel-sandbox → platform-venv → host-controlled`，其中主机一档**必须本次请求自带用户同意**且同意摘要进锁；BP-4 三机制：平台中立 `handoff-bundle/v1` 交接包、续跑版本一致性**不一致即拒绝、不得静默换版**、exclusive 资源仲裁键同键互斥且被拒者零落盘）、**`runtime-contracts 1.2.2`**（`ai-run-lock/v1.2` 的 `execution.rigor/gated/frozen/execPath/hostConsent`、"无密封环境"的合法锁形态、`handoff-bundle/v1`；`state` 规则 2 只做**收窄式**例外，普通 run 的"prepared ⇒ completed 必空"一字未动）、**`platform-conformance 1.2.0`**（一条 `conform` 命令集中算三仓能力并集，出 pass / `declaredAbsent` / 未测 三类清单 + 两个摘要，每条缺口必须带补齐路径与**整数分钟**成本，报告内不得出现"本平台不支持"措辞）。**D-27 自此两面闭合**（契约半 1.2.0、语义半 0.8.0：声明不出密封脚本环境的平台，提示词面照常跑到 `succeeded`，脚本面回答结构化 `CAPABILITY_UNAVAILABLE` 且不留半截产物）。**发布 ≠ 采纳**：共享 `current` 全部未翻（`wf-runner 0.7.9` / `repo-lint 0.3.0` / `runtime-contracts 1.1.0` / 两个治理包 `1.1.0`），**qoder 生产仍显式钉 `0.7.7`**；在发布字节上复跑受影响电池并跑一次 39 格全矩阵 `FAIL 0`（`PASS 38 / NEEDS-INPUT 1 / EXPECTED 0`，784.5 s）。**采纳 0.8.0 的平台必须在自己 config 里声明 `scriptEnvironmentRungs`**（P6 阶梯的入口）：只带旧单键 `executionBackend` 的配置，脚本派发会 fail-closed 而不是静默沿用——这是本轮实测到的迁移要求，本平台生产因仍钉 0.7.7 未受影响。仍未完成的都是平台侧：其余五平台各自采纳与自证（结论不互抄）、48 h 等待型观察窗口、P8b 跨平台续跑演练与中立层目录落点的单独授权（`qoder/runtime/maintenance/2.1-A/HANDOFF-P8b.md`）。台账 `qoder/runtime/maintenance/2.1-A/2.1-LEDGER.md`，账见清单 §8.15。

**〔2026-09-20 架构 3.1.0 提案（未定稿、零实施授权）〕** 三仓「增 / 改」资源与场景化方案已落 `versions/架构3.1.0-更新方案-20260920.md`：目标形状为**一专业领域 = 一个专家 + 一条通用 workflow + N 个场景 skill**（现状 13 专家 / 27 workflow → 6 域），框架增量 F-1…F-5（skill 进提示词上下文、`scenarios` 进 workflow 定义契约代并由 `plan()` 展开、场景名与展开图哈希入 run-lock、repo-lint 把 R2 改为常开、判据 harness 收 D-32 的零行假绿）。**两条实测事实定住成本而不是愿望**：`skills`/`packs` 的版本解析与入锁**早就工作**（本平台**全部 run-lock 合计**实测 `skill:*` 资源行 38 条 / `pack:*` 4 条（单条锁内可见多行），各带双哈希与 `resolvedFrom`），缺的只是「读取并注入」这一段；而**场景目前没有一等内容位**（引擎只读 stage 的 `id/action/worker/promptRef/arguments/script/gates/onFail/repair*`，schema 里的 `subworkflow`、顶层 `requires` 在 `0.7.7`/`0.7.9`/`0.8.0`/`0.9.0` 四代字节里零命中）。按 BP-5.1，该文的 P 表 **T-P1…T-P9 未经用户批准不构成实施授权**；其硬前置（3.0 的 S-P6…S-P9）**已满足**——3.0 已于 09-21 收口并发布六件（见下一段与清单 §8.17），qoder 生产亦已配对采纳 0.9.0 栈（`4e5d47db`），号段按 `架构3.1.0-更新方案-20260920.md` §11 的读盘裁定；本提案**不得向任何 S-P 判据追加要求**（BP-5.5）。登记见 `平台接入清单.md` §8.16。

**〔2026-09-21 架构 3.0.0 qoder 平台侧采纳轮（3.0-Q）〕** 用户指令「重新将 qoder 完整接入 3.0.0 架构」，判据 `versions/qoder接入3.0.0-实施表-20260921.md`（Q-P1…Q-P6 逐行跑完）。**本平台生产自此采纳 3.0 栈**：`wf-runner 0.9.0` + `runtime-contracts 1.3.0` + `scannerRelease repo-lint/0.4.0` + 平台默认 `repo-lint 0.4.0` **一批落地**（Q-P2 用一次真重放证实半切换必被 `VERSION_CONFLICT` 拒且不建 run 目录），另加 `scriptEnvironmentRungs=[kernel-sandbox]`、backend 第三根只读 `software`、七件 software 键与网关 config；**该指令在本表头部明写取代此前"不要改变 qoder 的版本"对本平台的效力**。**共享 `current` 仍一字未翻**（五个治理默认 `0.7.9 / 0.3.0 / 1.1.0 / 1.1.0 / 1.1.0`、50 件共享指针摘要未变）——**D-52 的配对义务在本平台侧履行完毕，共享抬针仍属各平台自证的采纳波**。密封脚本环境是**重建 + 重新出证**（1896 件清单正反两向复算、jail 内三根 `errno 30 EROFS` 先 scratch 后生产文档、真 script 阶段到 `succeeded`）。**D-47 在可冻结范围内闭合**：`dirsearch / mysql-cli / wireshark-cli` 各发 `software/*/1.0.1`（六份 1.0.0 的 80 个文件逐哈希未动），快照 `frozen:true` 的能力清单来自**对真本体的只读 live 询问**（7 个可执行文件、`--version` + usage），软件矩阵行从「六格全 EXPECTED 零绿」变 **`PASS 3 / EXPECTED 3 / FAIL 0`**；**nmap 因配方声明 7.95 不存在的 `-oJ` 被拒绝冻结**（D-61），veracrypt（GUI 无 stdout）与 burp-suite（端点未监听）明写理由留守，没有一处是靠声明刷绿的。能力地板 `pass 24/declaredAbsent 3` → **`pass 26 / declaredAbsent 1 / unverified 0`**（`conform` digest `2a7163b22c85 → f4f388a2bda6`，**平台无关并集 `2c1cd2890b68` 未变**）：补的两条都是"实测已有、文档没写"（jail 三元组绑证据、`profile:python>=3.8` 取实测 3.10.12 按 C-3 字面键），**剩的 `profile:administrator` 有意保留**（常驻提权属红线 5，带 90 分钟路径与每次调用当次同意的闭合形态，不为凑零而声明）；`action:software-call` 按 3.0-A 自记的 20 分钟路径激活为声明（旧措辞原文保留）。**生产 config 下 45 格矩阵 `PASS 41 / NEEDS-INPUT 1 / EXPECTED 3 / FAIL 0`**，三面出实测（`expert-task` 真 claim 到 `INTAKE`；`delegate` 经本平台 dispatcher 开出真子 run 并留 `response.json`；未写档位锁记 `rigor=balanced / frozen=false`），崩溃恢复用已发布真 script 阶段实测为 **`REVISION_CONFLICT`＝不重复派发**（不冒充自动回收，D-64），两形锁 `v1.2 / v1.3` 都在真 run 读到（v1.3 来自含 `software-call` 的 run，停在 prepare 未派发本体）。新登记 **D-53…D-64** 十二条，其中 **D-60** 定住边界：参考网关问 `--tools` 而真实 CLI 答不出 ⇒ **绿行证明的是"配方解析 + 快照已冻结 + 本体已登记"，不是"可派发"**。台账 `qoder/runtime/maintenance/3.0-Q/Q-LEDGER.md`，账见清单 §8.18，机器读回 `qoder/runtime/maintenance/3.0-Q/baseline/q6-readback.json`（8/8，一条命令 `q6-check.py`）。移交维护期：48 h 观察窗口、`profile:administrator`、其余五平台各自自证（**结论不互抄**；workbuddy 的采纳由它自己的会话登记，本段不复核）、D-53…D-64 的统一修复方案。

**〔2026-09-21 架构 3.0.0 框架侧执行轮（3.0-A）〕** 按 `versions/架构3.0.0-定稿实施表-20260920.md` 的 S-P1…S-P9 逐行跑完（框架侧），基线成稿 **`versions/架构3.0.0.md`**。**`software` 自此是真正同构的第三共享仓**：`registry.json` + 逐配方 `current.json`（选择键唯一＝`version`，`updatedAt` 废除、`available` 只是目录缓存、`hashManifest` 必填）+ `versions/<semver>/` + 双向 `SHA256SUMS` + `SOURCE.json` + 同一套 `switch_defaults`；`repo-lint 0.4.0` 第一次"看得见"软件仓（六份已发布配方**逐字不变**即过新校验＝旧资源零回归，是这一步的硬判据）。**引擎新增第四种阶段动作 `software-call`**：八步固定链 `declared → snapshot → profile → boundary → consent → arguments → idempotency → dispatch`，每步一个负例且失败一律发生在派发之前；幂等靠引擎算键 + 独占 intent 锚点 + 网关重放锚，同一调用重跑答 `replayed` 而**不重复派发**；`ai-run-lock/v1.3` 记网关字节、声明释放版与快照摘要、逐阶段实例模式；漂移检测按 C-4 分两半——**快照未冻结 ⇒ `CAPABILITY_UNAVAILABLE` 并点名配方字段，绝不报成 `SOFTWARE_DRIFT`**（实测后果：六个生产配方快照全部未冻结＝D-47，故本轮软件面矩阵 6 行全 `EXPECTED`、零绿行；绿行的可达性在 fixture 上实测）。**参考软件网关 `_gateway 1.0.0`** 发布（三类传输、平台内锁表、`per-run`/`pooled`/`singleton`/`exclusiveResources`），run 级并发实测：C6 两 run 各用自己的项目副本且 body 存活区间**实测重叠**、证据互不串；C7 同项目副本第二 run 在 prepare 即 `RESOURCE_BUSY` 且**连 run 目录都不创建**，singleton 被拒方 `SOFTWARE_BUSY`(retryable) 且**从未进入 body**、无 evidence、无台账行、状态修订未变。**切换/回滚**：成对切换闭包落成一条可复算规则并有三种实盘拒绝（含把 **D-49** 测成一次真实阻断）；三仓各一次 plan→apply→verify→revert 打在 3.0 代字节上、逐字节还原并留 sha256 台账；BP-3 的"每引擎大版本一次"逐字节回滚演练即本轮这一次。**发布六件、零改写已发布字节、零指针切换**：`wf-runner 0.9.0`（其 manifest 依赖已在发布字节上抬到 `repo-lint 0.4.0`，D-49 履行）/ `repo-lint 0.4.0` / `runtime-contracts 1.3.0` / `platform-conformance 1.3.0`（`conform --only <softwareId>` 单格 digest，零行集不得亮绿）/ `architecture-ops 1.2.0`（矩阵软件面行）/ `software/_gateway 1.0.0`；188 个既有释放版逐哈希未动。**发布 ≠ 采纳**：五个共享 `current` 全部未翻，**qoder 生产仍显式钉 `wf-runner 0.7.7` 且 config 不声明任何 software 键**；`tool/repo-lint` 抬针**刻意留在采纳波**（新登记 **D-52**：引擎会把"选中的 `repo-lint` 版本"与平台声明的 `scannerRelease` 比对并 `VERSION_CONFLICT`，而他平台有显式声明 0.3.0 的，本平台不得代其验证或申报）。**跨平台仲裁仍未满足**（C-8，锁表只在平台内，承 `2.1-A/HANDOFF-P8b.md`，需单独授权）。台账 `qoder/runtime/maintenance/3.0-A/3.0-LEDGER.md`，账见清单 §8.17，缺口地址簿 `3.0-A/GAP-3.0.md`（39 行，每条带 `路径:行号` 与整数分钟成本）。

**〔2026-09-22 架构 3.0 后续裁决轮（3.0-R2，纯文档轮：零共享仓写入、零指针切换、零 run、零业务运行）〕** 用户 2026-09-22 的三条裁决落地为治理文本修订；P 表 `qoder/runtime/maintenance/3.0-R2/R2-P-TABLE.md`，台账同目录 `R2-LEDGER.md`。口语原文登记在 `versions/架构基本原则.md` §9 第 10–12 条。

① **BP-4 改写（基本原则 1.2 → 1.3）**：不再强硬要求多平台并行，改为要求"A 平台跑完切 B 平台几乎无痛继续"。续跑必需的机制由三项**裁减为两项**（① 续跑版本一致性校验，不一致须警告或拒绝、不得静默换版；② 可回读的带 sha256 交接载体，`handoff-bundle/v1` 或用户指定共享路径，任何平台不得直读别平台 `runtime/`）。**撤销**原"必须建一个不属于任何平台的中立状态层目录""互斥键须在所有平台之间有效""并行是一等能力（共享编排模板）"三项；已实现的交接包、不一致即拒、3.0 网关锁表**全部保留**，其作用域如实声明为**同一平台内**。**明写的代价**：同一项目副本被两个客户端同时开工时不会被任何机制发现或阻止，两边会互相覆盖——不得写成"架构已提供跨平台互斥"。裁减依据是实测前提而非推定：六个"平台"是同一台机器、同一 `E:\ai` 文件系统下的不同客户端，用户 09-22 自述换客户端续跑几乎无痛。**`2.1-A/HANDOFF-P8b.md` 的中立层目录授权议题随本条关闭**，跨平台仲裁不再列待补台账；若将来出现真正分机执行需求，按 BP-5 另立 P 表重裁，执行期不得顺手加码。

② **数模去特殊化（§6 红线 6 改写 + BP-1 新增 1.6）**：数模自此与其它 agentic workflow **等同**——取消专属链路、专属环境、以及"交稿须转某平台"式的跨平台特例；`math-solver-chain` 不再是各平台需要声明的能力项。档位口径（未写 = 草稿 / 过图 / 交稿）**通用化**为对全部工作流生效；引擎 `rigor` 三档与已发布的数模工作流、专家字节**一字未动**（红线 1），取消的只是治理文本里的特殊地位。**新增 1.6 环境归属规矩**：任何 skill / 工作流 / 场景跑起来需要的解释器、库、外部程序，只能落在三处之一并写明——装在 agent 里（随专家 `dependencies`/`requiredProfiles` 钉版）、装在 skill 里（仓内只放声明与配方文本，真实字节不入仓）、装在所属 platform 的 `runtime/` 里（按 recipe / `scriptEnvironmentRungs`，按 BP-7 隔离登记）。

③ **软件面方向登记（不改判据）**：用户给出 `software` 仓的目标形态——**经连接器 / MCP 链接调用**，而不是由平台起真 CLI 子进程。本轮只登记方向，不改 3.0 已发布字节、不向任何 S-P / Q-P 判据追加要求（BP-5.5）。**D-60 的修法归属随此方向改写**：参考网关 `_gateway 1.0.0` 问 `<body> --tools` 而真实第三方 CLI 答不出，因此 3.0 的软件面绿行只证明"配方解析 + 快照已冻结 + 本体已登记"三件事、**不证明可派发**——这一落差往连接器 / MCP 形态一并裁定，不再走"给每个 CLI 造 `--tools` 假象"的路。

④ **盘上实况更正**：3.0 的采纳**不止 qoder 一家**——codex（提交 `6f757bfa`）与 workbuddy（提交 `002f1eee`，父即 codex 那条）已于 09-21 各自采纳 `wf-runner 0.9.0` + `runtime-contracts 1.3.0` + `repo-lint 0.4.0` 栈并出自家读数；三家深度不同（codex 缺 `softwareProfiles` / `softwareConsentGrants` 两键且六快照全未冻结；workbuddy 软件面仍写成叙述块、无脚本沙箱；只有 qoder 冻结了 3 份快照、地板到 `26/1/0`），逐条见清单 §8.18–§8.19 与 `versions/架构3.0.0-文件地图.md` 表 B，**结论不互抄**。`架构3.0.0.md` 定稿口径第 1 条与 `HANDOFF.md` 相应更正；zcode / doubao / dsh 三家仍未接 3.0，属 BP-2 时间差。**48 h 观察窗口按算术更正**：qoder 生产切换起算 09-21 15:0x(+08)，满窗时刻为 **09-23 15:0x(+08)**，本轮（09-22）尚未走完；按 BP-5 §5.6 它从来不是完成的先决条件，本轮只登记窗口内实况。**修掉两处死引用**：doubao / workbuddy 手册里的矩阵 harness 路径仍指向 2026-09-17 已删除的 zcode 工作区，改指 `tool/architecture-ops/versions/1.2.0/architecture_ops/invocation_matrix.py`。

⑤ **本轮授权边界（一次性、限定文本层）**：用户 2026-09-22 授权「更新 `E:\ai` 下的文档，全包含、连平台章一起校订」。该授权**仅及**各平台 `bridge/*.md` 的叙述与引用，**不及**任何平台的 config、`capabilities.json`、凭据、`runtime/`，也不及共享三仓字节与共享 `current`。据此本轮**未**改各平台机判声明面里 `crossPlatformArbitration: NOT satisfied` 之类的措辞——那是配置面，改动须随该平台的下一轮自证重新出证，登记为待办而不代做。

⑥ **仍未完成（本轮不新增判据、也不宣布任何一项满足）**：3.0 两轮登记的 **32 条缺陷**（D-25/27/31/32/34/35 继承 + D-36…D-52 + D-53…D-64）**至今没有统一修复方案文档**——盘上只有 09-19 的 `架构2.0.x-框架收口与修复方案.md`（已跑完，修的是 2.0 的账）；其中 2 条被 3.1.0 提案接走（F-4 收 D-32、F-3 防同类漂移复发），6 条列在该提案 §12"本文不解决"。共享五处 `current` 仍一字未翻（`0.7.9 / 0.3.0 / 1.1.0 / 1.1.0 / 1.1.0`）；`profile:administrator` 一格有意保留；软件面 nmap / veracrypt / burp-suite 三格仍 `EXPECTED`；3.1.0 的 T-P1…T-P9 仍未获批准、零实施。**〔09-23 更正：本句中"未获批准、零实施"到当晚 21:0x 起失效——用户批准并跑完 3.1-A 十步，五件同代已发布（指针未翻），见下一段与 `versions/平台接入清单.md` §8.22；`profile:administrator` 与软件面三格 `EXPECTED` 的读数在 09-23 复算后仍未变。〕**


**〔2026-09-23 架构 3.1.0 框架侧执行轮（3.1-A，十步跑完并收口）〕** 按 `versions/架构3.1.0-更新方案-20260920.md` 的 T-P1…T-P9（含 T-P3b）逐行执行，基线成稿 `versions/架构3.1.0.md`。**同代发布五件、零改写已发布字节、零指针切换**：`wf-runner 0.10.0`（F-1 把本次 run 声明的 skill/pack 文档真读进提示词，缺失即 `CONTEXT_UNRESOLVED` 且发生在锁提交之前；F-2 场景展开并把 `expandedGraphSha256` 钉进锁——续跑重算不符即 `VERSION_CONFLICT`，这是 BP-4 1.3 的"续跑版本一致性校验"第一次有可比对的确定量；外加 T-P3b 六格执行面修复 D-53/56/51/64/34/62）+ `runtime-contracts 1.4.0` + `repo-lint 0.5.1`（v3 定义契约**由 v2 派生**，阶段项逐字同义）+ `architecture-ops 1.3.0` + `platform-conformance 1.4.0`（D-32 的零行假绿改判 FAIL、`--only` 逗号多选逐条判定、D-59 解释器三级回退）。**三件同代是硬约束**（拆开单发＝把省下的矩阵成本买回去，禁止 `0.10.1`）。**内容形状**：一专业领域 = 一个专家 + 一条通用 workflow + N 个场景 skill——security 7→1、game 12→1（`game-sprint-plan` 是四阶段小写形状，按判据①**保留独立流程**而非硬压）、novel / software-eng / visualization 各挂 4 场景（骨架照抄该专家在跑的 `expert-task` / `visualization-qa`，场景只从专家 tool-lock 里已钉的真实技能中选，**没有为凑齐形状新写一条 SKILL.md**）；被收拢的旧代一律原地保留、标 `deprecated` + `supersededBy`（不是 `enabled:false`——那是硬开关，会让钉旧版的 run 解析不了）。**发布 ≠ 采纳**：五处共享 `current` 仍是 `0.7.9 / 0.3.0 / 1.1.0 / 1.1.0 / 1.1.0`，本平台生产仍钉 0.9.0 栈，切代需用户授权（红线 5），其余平台各自采纳并自证、结论不互抄。读数：七段电池 13/13·22/22·19/19·15/15·18/18·20/20·23/23 + 发布后自证 11/11，`repo-lint 0.5.1` 全量扫三仓 0 error、R16 一致性机检 0 处不一致，地板 `26/1/0` 未变、并集增长但 **`declaredAbsent` 未增**。本轮新登记 **D-70…D-82**（含 D-82：`repo-lint --select` 尚未退化到单格成本，"索引追加 + 单格冒烟"目前只在 `conform` 一侧成立）。台账 `qoder/runtime/maintenance/3.1-A/3.1-LEDGER.md`，账见 `versions/平台接入清单.md` §8.22；场景词汇、提示词锚点与 claim 字段的权威表述在 `invocation-adapters-spec.md` §11。

## 2026-09-23 运行状态更正

3.1.0 已完成采纳收口：共享 tool/agent current 已切到 0.10.0/1.4.0/0.5.1 代，codex、workbuddy、zcode、qoder、doubao 配置已对齐，dsh 保持未接入。具体版本、归档边界和验证限制以 `versions/平台接入清单.md` §8.23、`versions/架构3.1.0.md` §8 和 `qoder/runtime/maintenance/20260923-optimization/FINAL.md` 为准；旧发布目录仍不可改写。

# 2026-09-27 运行状态（历史快照；现行请读下方 2026-10-30 段）

共享 current 现值：**wf-runner 0.12.0 / runtime-contracts 1.5.0 / repo-lint 0.6.3 / architecture-ops 1.5.0 / platform-conformance 1.5.1**；software：**_connector 1.0.7**、_gateway 1.0.1、nmap/veracrypt/burp-suite 各 1.0.1（指针 09-27 抬）。平台状态：**zcode** 全量采纳 0.12.0/1.5.0/0.6.3（矩阵 50/1/1/0）；**qoder** 0.10.1/1.4.1/0.5.2（落后，待其会话采纳）；**codex/doubao** 落后一代且 codex 仍绑 _gateway（待各自会话）；**workbuddy** 连接器已绑；**dsh** 配置面在配对代、能力面诚实 fail-closed。缺陷账：`versions/缺陷状态簿.json`（open 6→本轮后清零 D-45/46/65/67/75/76/83，D-81/D-83-83 已定义；剩 unverified=0）。一级目录新增登记：**`architecture-manager`**（3.4.0 管理台源仓，独立 git 仓）。本段由 3.x 维护缺陷修复轮写入，账见 `versions/平台接入清单.md` §8.30。

# 2026-10-30 运行状态（以本段为准，此前各段按日期为历史快照）

共享 current：**wf-runner 0.13.1 / runtime-contracts 1.6.0 / repo-lint 0.7.0 / architecture-ops 1.5.2 / platform-conformance 1.6.3**；管理台 **0.8.14**。七个平台目录（codex / dsh / workbuddy / zcode / doubao / qoder / qoder-cn）的 `bridge.json` 均钉 runner 0.13.1，平台 config 的 contracts/scanner 均为 1.6.0/0.7.0。qoder-cn 入驻 journal **11/11 步 complete**（native auxiliary），矩阵 **92 PASS / 0 FAIL**；workbuddy 为 `configured-pending`（native 待补），doubao 为 `waiting-user`，codex/dsh/zcode/qoder 的旧 journal（9 步或更早）属 pre-criteria，不按新口径映射为完成。共享侧 Wave 1 已删除 62 个内容层旧版本 / 9,550 个文件，当前共享侧 **14,941 个文件**（含删除登记 1 个）。缺陷簿已补 D-174–D-177（编号按连续号段修正；10-29 的顺延编号作废（原号段已回退到 D-174–D-177），缺陷内容保留）。

<!-- architecture-manager-platform:codex -->

### 管理台登记：codex

- 平台配置入口：`codex/bridge.json`；平台章：`codex/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：0.13.4 / 1.6.0 / 0.8.1。

<!-- /architecture-manager-platform:codex -->
<!-- architecture-manager-platform:dsh -->

### 管理台登记：dsh

- 平台配置入口：`dsh/bridge.json`；平台章：`dsh/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：runner 0.13.4 / contracts 1.6.0 / scanner 0.8.1 / matrix 1.5.2（2026-12-02 按配置逐字段复读；0.13.4 与 0.8.1 已实切）。

<!-- /architecture-manager-platform:dsh -->

<!-- architecture-manager-platform:qoder -->

### 管理台登记：qoder

- 平台配置入口：`qoder/bridge.json`；平台章：`qoder/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：runner 0.13.4 / contracts 1.6.0 / scanner 0.8.1 / matrix 1.5.2（2026-12-02 按配置逐字段复读；0.13.4 与 0.8.1 已实切）。

<!-- /architecture-manager-platform:qoder -->

<!-- architecture-manager-platform:zcode -->

### 管理台登记：zcode

- 平台配置入口：`zcode/bridge.json`；平台章：`zcode/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：0.13.4 / 1.6.0 / 0.8.1。

<!-- /architecture-manager-platform:zcode -->
<!-- architecture-manager-platform:workbuddy -->

### 管理台登记：workbuddy

- 平台配置入口：`workbuddy/bridge.json`；平台章：`workbuddy/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：0.13.4 / 1.6.0 / 0.8.1。

<!-- /architecture-manager-platform:workbuddy -->
## 2026-10-09 专家扩充采纳

按已批准P1–P14发布28主责专家与预算控制；8升级、20新增，7旧入口保留。治理入口 versions/专家扩充与上下文控制-收口报告-20261009.md。Codex配对采纳0.13.0 / 0.7.0 / 1.6.0 / 1.6.0，其他平台各自接线自证；不改变本文上位原则或一级目录清单。


## 2026-10-09 GitHub 仓库收敛

现行维护源为私有 `MC-freshman/ai-workflow-architecture-governance`，公开入口为 `MC-freshman/ai-workflow-architecture`。管理台源码 `architecture-manager/` 已纳入根私有治理仓，不再作为独立远端或 submodule；旧源仓历史先经恢复校验备份并保留于私有 Git 祖先/归档 refs。tool、agent、software 仍是三个独立职责的共享仓，版本和冻结字节不变。旧独立远端及发行的迁移映射见 `versions/GitHub仓库收敛说明-20261009.md`；备份登记是历史证据，不是 inbox 内的现行依赖。平台配置、runtime 和业务环境不因托管调整改变。

<!-- architecture-manager-platform:qoder-cn -->

### 管理台登记：qoder-cn客户端目录（历史平台证据）

- 2026-11-27按方案Q注销独立平台注册；`qoder-cn/bridge.json`已移除，不再进入`allPlatformIds`、runs ledger或onboarding。
- `/wf`、`/wfa`、`/wfat`由`qoder-cn/plugins/ai-workflow-hub`委托qoder；新run只写`qoder/runtime/runs`。
- 历史入驻journal 11/11与矩阵92 PASS保留在`qoder-cn/runtime/maintenance/manager-onboarding`，不再列为当前运行平台。

<!-- /architecture-manager-platform:qoder-cn -->

<!-- architecture-manager-platform:doubao -->

### 管理台登记：doubao

- 平台配置入口：`doubao/bridge.json`；平台章：`doubao/bridge/platform.md`。
- 本平台接入记录位于自己的 runtime/maintenance/manager-onboarding；配置、环境、矩阵、客户端回环和 Git 读数全部通过才算完成。
- 标准 CLI 入口无需维护型 AI 会话；业务模型输出与厂商原生客户端注册各自验证，不由目录存在推定。
- 本轮钉版：0.13.4 / 1.6.0 / 0.8.1。

<!-- /architecture-manager-platform:doubao -->

# 2026-11-27 运行状态（本段起为准；此前各段按日期为历史快照）

- **方案Q已注销qoder-cn独立平台接入**：现行运行平台为6个（codex/dsh/workbuddy/zcode/qoder/doubao）；qoder-cn仅保留客户端安装位，`bridge.json`已移除，三入口委托qoder。
- **旧数据零迁移**：qoder-cn现有22个终态run与40个原生智能体保留原址；历史11/11与92 PASS仍可回读，但不占当前平台分母。
- **共享current未变**：wf-runner 0.13.2 / runtime-contracts 1.6.0 / repo-lint 0.7.1 / architecture-ops 1.5.2 / platform-conformance 1.6.3；team-group 1.0.4 / agent-team 1.0.3；管理台源码0.9.1。
- **六个wfat专家团已上线**：架构评审、大模型应用研发、技术调研、数据科学、安全审计、游戏制作；团名与角色展示全中文，内部agent ID不变。六团起停与前三团完整闭环均通过。
- **qoder宿主面已复验**：conformance 32项通过；/wf、/wfa、/wfat冒烟均生成`platform=qoder`的run。

# 2026-11-26 运行状态（历史快照）

共享 current：**wf-runner 0.13.2 / runtime-contracts 1.6.0 / repo-lint 0.7.1 / architecture-ops 1.5.2 / platform-conformance 1.6.3**；`team-group` **1.0.3**、`agent-team` **1.0.2**；管理台源码 0.9.1。

- **P10–P13 已执行**（BP-P表 补充段）：`team-group 1.0.3` 修 REVIEW 放行与 close 丢证据、`start_team` 版本改按 current 解析；四个指针已抬并实测（`agent-team@1.0.2` → `team-group@1.0.3`）。
- **七台 `bridge/*config.json` 未动**：仍钉 runner 0.13.1 / contracts 1.6.0 / scanner 0.7.0；采纳须各平台自己的会话重跑并自证（结论不互抄）。
- **缺陷簿**：179 行，open **0**（closed 157 / ruled 13 / absorbed 3 / not-planned 6）。
- 未执行：P6 docs-site、P7 兼容矩阵、P8 WSL、三期候选池；`doubao` / `qoder` / `qoder-cn` 三份 wfat 技能副本。

## 2026-11-28 运行状态补充（三件套 / 双档闭环 / 铺开 / 补丁版）

- **三件套**：`spec-first 1.0.1`（+gotcha 落点四形态）、`context-pack 1.0.0`、`task-triage 1.0.0`；30 个 agent 已接入 prompt 指针并抬针（head 250–716 / coreMax 2500），抽样 `resolved` 新版本。
- **docs-site 双档闭环**：六处共用面按 profile 分离，internal / shareable 各自 `PASS 11/0`，正反序交叉均绿。
- **补丁版**：`repo-lint 0.7.2`、`wf-runner 0.13.3`（修 workflow.yaml 版本滞后的 R2 definition-mismatch）；workbuddy 已采纳（runner 0.13.3 / scanner 0.7.2）。
- **软件配方**：`nmap 1.0.2`（删 verify.files[].note，修 SW5×3；current.available 同步）。
- **lint**：errors 5 → **1**；仅剩 `repo-lint 0.7.1` 的历史 definition-mismatch（已发布只读，随各平台采纳 0.7.2 消失）。
- **口径**：在途 run 中 37 个历史 run 因 BP-4 版本钉定无法用当前引擎停止（`VERSION_CONFLICT`），已登记不强行处理。

## 2026-11-29 共享侧版本接入与清理

- **共享 current 抬到最高已发布版本**：`repo-lint 0.8.0`、`expert-task 1.2.0`、`framework-pipeline 1.2.0`、`research-analyst-pipeline 1.2.0`、`_connector 1.0.8`、`_gateway 1.0.2`、`research-analyst 1.2.0`；其余指针不变（`wf-runner 0.13.3` / `runtime-contracts 1.6.0` / `architecture-ops 1.5.2` / `platform-conformance 1.6.3` / `team-group 1.0.4` / `agent-team 1.0.4`）。
- **两条明写偏差**：`repo-lint 0.8.0` 派生自 0.7.0，缺 0.7.2 的 `bytecode_check.py` 与 `entry_skill_check.py`；`_gateway 1.0.2` 的 SOURCE 原写 current 保持 1.0.1，本次按用户裁决覆盖。`research-analyst 1.2.0` 为 qoder-only 变体，其他平台需各自验证。
- **旧版本只归档不删除**：136 个非 current 版本 / 7,625 文件 / 85.7 MB 打包到 `inbox/archive/shared-old-versions-20261129/`，逐文件复算 `bad=0`，原目录保留。
- **文档归档**：86 份从存活治理文本不可达的旧文档移入 `inbox/archive/versions-history-20261129/`，索引见 `versions/索引-20261129.md`。
- **终态 run 归档**：`succeeded` / `failed` / `stopped` 的 run 移入 `inbox/archive/<platform>-runs-20261129/`；非终态 run 原地保留。
- **读数**：`repo-lint 0.8.0 --scope snapshot` 为 `errors 6`（0.7.1 历史 R2 一条 + 0.8.0 新启用的 5 条 R16 治理漂移）；`conform 1502ecf5e13c`，`pass=32 / declaredAbsent=0 / unverified=4`。
- **P 表与基线**：`versions/共享侧版本接入与清理-P表-20261129.md`、`versions/共享侧清理基线-20261129.json`。

## 2026-12-02 运行状态（本段起为准；此前各段按日期为历史快照）

- **4.0.0 已收口**：`versions/架构4.0.0-多阶段实施方案-20261130.md`；P1–P22 闭合、八端委托全通、P20 四层闭合；§14 = 6 成立 + 1 部分成立（耗时/token 未达）。
- **共享 current**：`wf-runner 0.13.4` / `runtime-contracts 1.6.0` / `repo-lint 0.8.1` / `wf-kernel 1.0.4` / `team-group 1.2.0` / `expert-task 1.2.0` / `architecture-ops 1.5.2` / `platform-conformance 1.6.3`；software `_connector 1.0.8` / `_gateway 1.0.4`。
- **六端采纳**：六端 config 与 bridge 重复面已对齐 runner `0.13.4` + contracts `1.6.0` + scanner `0.8.1`；qoder-cn 保留历史 0.13.1 配置并委托 qoder；trae 委托 doubao。
- **P-project-state / P-share-memory**：已实施；`share/projects` 为项目状态单一副本，`share/memory` 为共享记忆库；wf-kernel 提供名册、`--state-root`、`--policy`、`memory-check`。
- **缺陷**：D-185/D-186 随 `team-group 1.2.0` 闭合；D-187–D-192 随 `wf-kernel 1.0.5` 闭合（ENDS 从 config 读取、项目 id 单段校验、memory-check 越界/孤儿/结构错误、损坏 state 结构化拒绝）。ADV 现 **8/8 pass**；最小复现脚本 `测试集/4.0.0/repro/` 修复后 **0/6**（未复现）。缺陷簿 open=0。
- **测试集**：P0 七项复判与 P1 L0-L3 统一入口已实施；新增 ADV 对抗层（2 pass / 6 fail，对应 D-187–D-192），读数见 `测试集/README.md` 与 `workbuddy/runtime/tmp/4.0.0-adv-*`。
- **仍开放**：§14 条3 耗时/token 测量；P21 旧路径退役前提不成立；P22 发布未执行；repo-lint 0.8.1 snapshot 剩 3 条已发布字节 definition-mismatch（0.8.1/0.13.4 各一条 + 0.7.1 历史一条），按已发布只读不原地修。
