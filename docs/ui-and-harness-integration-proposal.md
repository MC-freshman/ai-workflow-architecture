# <workspace-root> UI 改造与 harness 互补整合方案

> **日期**：2026-12-06　**性质**：方案报告，**已获裁定并进入执行**（S0 收口完成；S1→S2→S3 按 §4 的 P 块推进）
> **事实基础**：`<workspace-root>\docs\architecture-overview-4.0.0.md`（第一阶段架构现状速览）+ 本次三轮只读实勘（管理台 UI 现状 / 科研系统前端现状 / 六端接入面现状）
> **外部依据**：用户提供的 Codex 风格 UI 调研材料（OpenAI Codex 产品页、v0/Lovable 官方 prompting 文档、GitHub API 实测 star、shadcn/xterm 官方文档；配色为对 Codex 客户端截图的逐像素采样近似值）
> **授权边界**：用户 2026-12-06 在 §5.2 逐条裁定 11 项（见 §0.1），并授权按 §4 的 P 块执行。**T1 候选档动作（改管理台/科研系统源码与本文件）已授权；T2 生产档动作（改已发布字节、切 `current.json`、改平台生产配置、抬版本号、新增依赖、git 提交与推送）一律暂停，逐项等用户当次授权。** 执行期工作区策略：**原地改、不建分支、不建 worktree、不做任何 git 提交或推送**（本地提交在 4.0.0 r2 §3 写权限表中属 T2）。

---

## 0. 结论摘要

1. **目标形态**：<workspace-root> 最终是「**一个跨 harness 的治理与执行底座 + 两个 Codex 风格的深色 IDE 式消费面**」——harness 负责在某个会话里干活（模型、终端、编辑、对话），本架构负责干什么、谁来干、按哪个版本干、干完怎么验。
2. **管理台改造的真实成本比预想低**：它**已经有**完整 CSS 变量体系（`tokens.css` 113 行、`:root` + `body.dark`）、深色默认、⌘K 命令面板、`focus-visible`、overlay 机制，且组件样式里**零裸 hex**。所以档 A 是「换 token 表 + 壳层重排 + 补一个右栏检查器」，不是重写 601 行组件样式。真正的硬约束是 `test/contrast.test.mjs` 与 8 个计数契约测试。
3. **科研系统是主要工作量**：浅色、只有 9 个变量、30+ 硬编码 hex、无 `focus-visible`、无 toast（用 `window.alert`）、4 个面板纵向堆叠、2600 行单 IIFE 且**无前端测试**。档 A 走「纯 CSS 变量 + 原生 JS 渐进改造」，不做构建、不重写 app.js。
4. **Codex 配色与现有设计有三处硬冲突**（已实读 `test/contrast.test.mjs` 与 `tokens.css`）：① 该测试断言的是**浅色语义 token 配对**（`good/good-bg`、`text/panel`、`ink-on-accent/accent` 等），换 Codex token 后这些名字不存在 → **会抛 TypeError，必须重写配对表**；② `--text-faint #686869` 对 `--bg` 只有 ≈3.2:1，**不得进新配对表**；③ 现有设计含**渐变 `--topbar-grad`、发光 `--glow`、多档阴影**，Codex 全部禁止，P1 必须删。另：白字放在 `--accent` 上只有 ≈2.9:1，**accent 上的前景必须用深色**（见 §2.1.3）。
5. **harness 整合的最大空白是「规则进不去宿主」**：六端**没有任何** `CLAUDE.md` / `.cursorrules` / `qoder.md`；根 `AGENTS.md`（57 KB）**未被任何平台配置引用**，被机器引用的只有 `AI_ARCHITECTURE_SYSTEM_PROMPT.md`（`bridge.json` 的 `shared.architecturePrompt`）。最小可行版本 = 一个「宿主规则片段导出器」+ 一端落地。

---

## 0.1 用户裁定与执行口径（2026-12-06，S0 收口）

用户在本文件 §5.2 的 11 项后直接写下裁定。**本节是执行期的唯一裁定来源**；与后文任何旧表述冲突时以本节为准。

| # | 裁定项 | 用户回答 | 执行口径 |
| --- | --- | --- | --- |
| 1 | 浅色主题是否删除 | 可以不删 | **保留双主题**：`tokens.css` 的 `:root` 浅色（墨绿纸白）原样不动，**Codex token 只替换 `body.dark`** |
| 2 | `--text-faint` 冲突 | 看你 | 保留 Codex 原值 `#686869`；**从对比度断言中排除 faint 与 placeholder**（仅作占位/禁用/装饰） |
| 3 | 字体 | 按你的想法 | 档 A **继续系统字体栈**，只对齐字阶；不加字体文件、不加依赖 |
| 4 | 检查器是否新增 registry 条目 | 按你的想法 | **不新增**；做成 `<aside class="inspector">` 布局位，12 个计数/结构测试零改动 |
| 5 | `docs/` 是否入 git 白名单 | 按你的想法 | **纳入**（根 `.gitignore` 加 `!/docs/`）；**不做提交**（提交属 T2） |
| 6 | harness 试点端 | workbuddy / trae / qoder-cn 任选 | **workbuddy**（唯一具备完整 bridge + config + 技能壳 + 内核 policy 的运行平台） |
| 7 | Claude Code / Cursor | 「我用的平台里没有这两个呀？」 | **移出范围**（S3 不做其接入）；机制描述保留为「不适用」 |
| 8 | 管理台版本号是否抬 | 按你的想法 | **不抬**（保持 0.9.1）；抬版本属 T2，列为发布时待授权项 |
| 9 | 科研系统深色唯一主题 | 按你的想法 | 与 #1 一致：**深色为默认 + 保留浅色**（报告阅读器的「读书感」在浅色下原样保留） |
| 10 | 档 B 是否启动 | 按你的想法 | **本轮不启动**；S4 spike 不排期，S1/S2 完成后再评估 |
| 11 | docs-site 是否跟随换肤 | 按你的想法 | **本轮不动**（它有 docs-conform C1–C11 与双档白名单，改动面独立） |

**由裁定推导出的计划修正（已同步到后文对应章节）**

1. **S1 P1 方向反转**：原「`:root` 与 `body.dark` 合并为一套深色 + 重写 contrast 配对表」→ 改为「浅色不动，Codex 只落 `body.dark`；`contrast.test.mjs` **扩展为双主题校验**（浅色断言保留 + 新增 `body.dark` 解析与深色配对表）」。
2. **40 处面板 SVG 硬编码浅色不能换成固定深色值** → 必须改成**随主题变化的语义 token**（浅/深两套值）。
3. **S3 范围收缩**：去掉 Claude Code / Cursor 委托端接入。
4. **S3 P2 降级**：不直接写 `workbuddy/bridge.json`，**先出候选文件**，等授权再写生产配置。
5. **执行期工作区策略**：原地改、不建分支/worktree、不提交不推送（见文首授权边界）。

---

## 1. 目标形态

### 1.1 一句话定义

**<workspace-root> 是一个跨 harness 的 AI 工作治理与执行底座**：它把「专家 / 工作流 / 技能 / 软件配方」做成可钉版、可校验、跨客户端共享的资源，把「选版、项目状态、派发、门禁、恢复」收敛进统一内核 `tool/wf-kernel`，并用两个 **Codex 风格深色 IDE 式消费面**（管理台 = 架构控制面，科研研究系统 = 领域工作台）把这套底座变成人能用、看得见、可核验的东西。

### 1.2 与 harness 的关系：互补，而非重复

| | harness（Codex / Claude Code / Qoder / Cursor / WorkBuddy / ZCode / DSH / Doubao …） | 本架构 |
| --- | --- | --- |
| 定位 | **执行宿主**：模型会话、终端/PTY、文件编辑、对话、工具调用 | **治理底座**：资源与版本、专家与工作流、门禁、审计、跨端续跑 |
| 独有能力（对方不做） | 推理与生成、代码编辑、终端、实时交互 | ① 跨端同一份版本化资源（62 workflow / 36 专家 / 2029 技能 / 8 pack / 11 配方）② 精确版本锁与续跑一致性（不一致即拒，不静默换版）③ 机器可判的门禁与审计证据（conform / repo-lint / run-lock / events / evidence）④ 受控写权限与软件调用网关（`guard` policy、`_gateway`、`_connector`） |
| 明确不重复 | — | **不做终端/PTY**（PTY 必须鉴权 + 命令白名单，是上线与 demo 的分界线）、**不做代码编辑器**、**不做通用聊天**、**不引入常驻模型总控**（4.0.0 `架构4.0.0.md:94` 明写） |

一句话：**harness 决定「这一轮怎么干活」，本架构决定「该干什么、由谁按哪个版本干、干完凭什么算完成」。** UI 改造的目的不是把管理台做成第二个 Codex，而是让这套底座具备 Codex 的可读性与操作密度。

### 1.3 本方案不做（YAGNI）

- 不做浅色主题（Codex 视觉语言无浅色；管理台现有 `body.dark` 切换按 §5 开放问题裁定，默认建议**移除**）。
- 不做营销页 / 插画 / 渐变 / 玻璃 / 发光；浮层阴影只用 `0 8px 24px rgba(0,0,0,.35)` 一条。
- 不在管理台里做聊天式**模型对话**（composer 只做「命令/意图输入 → 结构化 plan 预览 → 人工确认执行」，见 §2.2.2）。
- 不把 Node-RED / Langflow 接进任何生产路径（B段方案已明确不接运行时）。
- 不做段 B（画布编辑定义）——未批准，本方案只预留衔接位。
- 不 vendor 任何 AGPL 项目代码（siteboon/claudecodeui、winfunc/opcode 为 AGPL-3.0，**只借鉴信息架构**）。
- 不新增运行时依赖（档 A 零新增；档 B 需单独授权）。

---

## 2. UI 改造方案

### 2.1 视觉基线：Codex token（可直接落地）

#### 2.1.1 token 表

```css
:root {
  /* 表面：5 级灰度差，全部近黑中性 */
  --bg:              #181819;  /* 中央画布 / 右栏 */
  --bg-sidebar:      #1B1C1E;
  --bg-topbar:       #1D1C1E;
  --surface:         #242425;  /* 卡片 / 激活行 / 用户消息 */
  --surface-hover:   #2A2A2C;
  --surface-input:   #363637;
  --surface-composer:#282829;
  /* 发丝线 */
  --border:          #2F2E31;
  --border-strong:   #3A393C;
  /* 文字 */
  --text:            #E6E6E6;
  --text-muted:      #B8B7BC;
  --text-faint:      #686869;
  /* 语义色：accent 只用于焦点环、链接、发送键 */
  --accent:          #339CFF;
  --success:         #3FB950;
  --warning:         #D29922;
  --danger:          #F85149;
  /* 唯一阴影，仅浮层 */
  --shadow-overlay:  0 8px 24px rgba(0,0,0,.35);
}
```

原则（写进验收）：chrome 里 **0 彩色装饰**；无渐变/玻璃/发光；边框一律 1px；圆角只用 6 / 8 / 12px；间距走 8px 节奏。

#### 2.1.2 尺寸与排版基线

| 项 | 值 |
| --- | --- |
| 外壳 | `100dvh` 全高，只让内部滚动；三栏 grid `260px / minmax(0,1fr) / 380px` |
| 左栏折叠 | 56px 图标导轨，150ms ease，状态持久化 |
| 顶栏 | 48px，**只跨中栏 + 右栏** |
| 中栏内容宽 | 720–760px（与 composer 同宽） |
| 右栏卡片 | 2×2，min-height 96px，间距 12px |
| 行高 | 侧栏 32px、文件树 24px |
| 断点 | `<1024px` 右栏变 overlay；`<768px` 左栏变 Sheet |
| 字体 | Inter(ss01) 或 Geist；UI 13px / 正文 14px / composer 15px / hero 30px·600·-0.02em；等宽 JetBrains Mono 12.5px |

#### 2.1.3 对比度核算与现有 contrast 测试的真实冲突（已实读 `test/contrast.test.mjs`）

**该测试实际断言的是「浅色语义 token 配对」，不是 faint 灰**（`test/contrast.test.mjs:6-18`，测试名 `light semantic text colors meet WCAG AA normal-text contrast`）：

```js
const root = css.match(/:root\s*\{([\s\S]*?)\n\}/)[1];               // 只取第一个 :root 块
const colors = Object.fromEntries([...root.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)]...);  // 必须 6 位 hex
for (const [foreground, background] of [['good','good-bg'],['warn','warn-bg'],['bad','bad-bg'],
     ['text','panel'],['muted','panel'],['accent','panel'],['ink-on-accent','accent']]) {
  assert.ok(contrast(colors[foreground], colors[background]) >= 4.5, ...);
}
```

**按裁定 #1（保留浅色）后的实际结论**：这些浅色 token 仍在 `:root` 里，**现有断言继续有效、不会抛错**。只有当浅色主题被删除时，`colors[foreground]` 才会变成 `undefined` 并在 `hex.slice` 处抛 `TypeError`——这正是原方案「合并为一套深色」会踩的坑，**本轮不踩**。本轮要做的是**扩展**：新增对 `body.dark` 块的解析 + 深色配对表。

按 WCAG 相对亮度公式估算（本次计算，非实测）：

| 前景 / 背景 | 估算对比度 | 结论 |
| --- | --- | --- |
| `--text #E6E6E6` / `--bg #181819` | ≈14.2:1 | 通过 |
| `--text-muted #B8B7BC` / `--bg` | ≈9.0:1 | 通过 |
| `--accent #339CFF` / `--bg` | ≈6.2:1 | 通过 |
| `--success` / `--warning` / `--danger` / `--bg` | ≈6.9 / 7.0 / 5.3:1 | 通过 |
| **`--text-faint #686869` / `--bg`** | **≈3.2:1** | **低于 4.5:1**（仅可作 placeholder / 禁用 / 装饰，**不得进新配对表**） |
| `--text-faint` / `--surface-input #363637`（placeholder） | ≈2.1:1 | 同上 |
| **白 `#FFFFFF` / `--accent #339CFF`**（发送键若放文字） | **≈2.9:1** | **不通过** |
| `--bg #181819` / `--accent #339CFF`（accent 上的深色前景） | ≈6.2:1 | 通过 |

**两条硬结论**：
1. **accent 上的前景必须用深色（`--bg`），不能用白色**。Codex 的圆形发送键是图标不是文字（图标不适用 AA 正文阈值），但只要在 accent 底上放任何文字，就必须用深色前景。
2. 新配对表建议：`text/bg`、`text-muted/bg`、`text/surface`、`text-muted/surface`、`text/surface-input`、`accent/bg`、`success/bg`、`warning/bg`、`danger/bg`、`bg/accent`（accent 上前景）。**faint 与 placeholder 不入表**（S0 裁定项）。

---

### 2.2 管理台（architecture-manager 0.9.1）

#### 2.2.1 现状可复用面（决定成本，务必先读）

| 能力 | 现状（本次实测） | 对改造的意义 |
| --- | --- | --- |
| 样式体系 | 纯 CSS，无 Tailwind/PostCSS/CSS Modules；入口 `src/renderer/styles.css:1-6`（tokens→base→components→effects）；`styles/tokens.css` 113 行（`:root` 语义色 + 间距/圆角/字号/动效/阴影，`:80-113` 为 `body.dark` 覆盖）；`components.css` 601 行、**零裸 hex**；`tokens.css:4` 自述「唯一允许出现裸十六进制的文件」 | **换肤 = 改一张 token 表**，不必改组件样式 |
| 现视觉语言 | **墨绿 + 纸白**（`tokens.css:8` 自述「和文档站保持同一套安静气质」）；`:root` 为 `color-scheme: light`（`:7`），`body.dark` 覆盖；语义 token 含 `--good/--good-bg`、`--warn/--warn-bg`、`--bad/--bad-bg`、`--ink-on-accent`、`--panel`、`--panel-raised` 等 | 换 Codex 是**整体视觉语言替换**，且会与 docs-site 的墨绿纸白气质分叉（见 §5.2） |
| 现装饰（Codex 全部禁止） | `--topbar-grad: linear-gradient(135deg,#12251f,#1d4035)`（**渐变**）、`--glow: 0 0 12px rgba(95,170,140,.3)`（**发光**）、`--shadow-1` / `--shadow-2`（**多档阴影**）、`--topbar-grid` / `--grid-line` / `--hairline` 等 rgba 装饰层 | P1 必须**删掉渐变、发光、多余阴影**（只留浮层一条阴影）与网格装饰层 |
| 面板内硬编码色 | **40 处，全在段A/段D 图面板的 SVG 里**：`panels/team-graph.jsx` 16 处（`:98 fill="#f0f9ff" stroke="#7dd3fc"`、`:106 stroke="#94a3b8"`、`:117 fill="#fef3c7" stroke="#d97706"`、`:123 stroke="#d97706"`、`:127 fill="#ffffff"`）、`panels/run-graph.jsx` 16 处、`panels/definition-view.mjs` 8 处 | 全是浅色系硬编码，**P1 必须一并改成 token/变量**，否则深色下会发白 |
| 深色主题 | 已有：`useManagerController.jsx:38`（初值读 `localStorage 'am-theme'`，默认暗色）、`:40-41`（`body.classList.toggle('dark')` + 持久化）；切换按钮 `WorkspaceScreen.jsx:88` | Codex 化不需要新建主题机制 |
| 外壳 | `features/workspace/WorkspaceScreen.jsx`（193 行）：`header.topbar`（`:75-90`）+ `aside.side-nav`（`:93-118`）+ `div.workspace-area`（`:120-151`）；栅格 `components.css:258-264` = `228px minmax(0,1fr)`；≤1000px 侧栏降级为横条（`components.css:518-532`） | 已有「顶栏 + 左栏 + 主区」；**缺右栏、缺可折叠、缺 1024/768 两档断点** |
| 命令面板 | 已有：`WorkspaceScreen.jsx:26-38`（⌘/Ctrl+K、Esc）、`:154-190`（overlay + `role="dialog" aria-modal="true"`）、样式 `components.css:361,372,545` | Codex 的 ⌘K 已有，**缺焦点陷阱** |
| 焦点 | 已有 `:focus-visible`（`base.css:27-30`）+ 控件级增强（`components.css:230`） | 直接对齐「1px accent ring」 |
| 图渲染 | 已有 `@xyflow/react ^13.0.3` + `dagre ^0.8.5`；`panels/run-graph.jsx:4-5`、`panels/run-graph-layout.mjs:3,9,23` | 段A/段D 图面板天然就是「中栏画布」 |
| 视图/面板 | 13 视图声明源 `src/app/view-definitions.json:4-26`，渲染读派生表 `src/app/module-registry.json`；27 面板懒加载 `panel-loaders.mjs:7-35`；`ViewRenderer.jsx:10-16,39-60`（`React.lazy` + `PanelErrorBoundary` + `Suspense`） | 新增「检查器」若做成**新面板**会动计数契约（见 §2.2.5） |
| 字体 | 系统字体栈，无 `@font-face`、无 CDN：`tokens.css:76-77`（Segoe UI Variable / Microsoft YaHei；Cascadia Code / JetBrains Mono / Consolas），`base.css:4` 应用 | 档 A 建议**继续系统栈 + 只对齐字阶**，零依赖 |
| 图标 | **无图标库**；现状用 Unicode 字符（`WorkspaceScreen.jsx:88,158,187`、`cockpit.jsx:88`、`platform.jsx:17,30`、`safety.jsx:4`、`TaskProgress.jsx:104`）；内联 SVG 集中在段A/段D 图面板（见上一行「面板内硬编码色」） | 需要一套本地内联 SVG 图标表 |
| CSP | `index.html:6`：`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'`（运行时响应头多 `frame-ancestors 'none'`，见 `src/electron/security-policy.mjs:3`） | **`connect-src 'none'` + `font-src 'self'` ⇒ 远程字体/CDN/远程图标一律不可用** |
| 缺口 | toast（现状用 `.notice` sticky 条 + `status-strip[role=status][aria-live=polite]`）、全局搜索、⌘B、markdown 渲染、代码高亮、diff 视图、终端/xterm、composer、聊天消息、流式 —— **全部未找到** | 档 A 只补「外壳必需」的那几项，其余不做 |

#### 2.2.2 目标布局与组件映射（管理台）

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ 顶栏 48px（只跨中栏 + 右栏）：面包屑 · 面板开关 · ⌘K · 头像/主题            │
├──────────┬───────────────────────────────────────────┬───────────────────┤
│ 左栏      │ 中栏（fluid，内容宽 720–760px）             │ 右栏 检查器 380px  │
│ 260px    │                                           │ （可折叠 → 0）      │
│ 折叠 56px │ 当前视图主画布：                            │ 「New tab」头       │
│ 图标导轨  │  · run 流程图（段A · React Flow）           │ 搜索框             │
│          │  · 构成图（段D · React Flow）                │ 2×2 卡片：          │
│ 产品名    │  · 资源/平台/治理/审计/文档 表格与详情         │  Terminal* / Files │
│ New chat │                                           │  / Changes / 详情   │
│ Pinned   │ 底部 composer（720px，12px 圆角，            │  → 本项目映射见下    │
│ Projects │  "+" · 意图/命令 chip · 圆形发送键）          │                   │
│ History  │                                           │                   │
└──────────┴───────────────────────────────────────────┴───────────────────┘
```

**左栏（导航）**：`view-definitions.json` 的 13 视图按 `sections` 分组渲染（平台视图已分组，`:11-15`），行高 32px、13px 标签、激活行用 `--surface` 填充底色、**不用 accent 竖条**；折叠态 56px 图标导轨，150ms ease，折叠状态存 `localStorage`（与现有 `am-theme` 同机制）。「New chat」在本项目的语义是**「新建操作意图」**（打开 composer），不是新建对话。

**中栏（画布 + composer）**：主画布就是现有视图容器 `div.view-container`（`WorkspaceScreen.jsx:146-148`），内容宽度收到 720–760px。**composer 的定位是「命令/意图输入条」，不是模型聊天框**——它把自然语言意图或命令转成**结构化 plan 预览**（复用现有 `plan` 类操作：44 条 plan 通道已在 `operations.json`），人工确认后才走 execute（21 条 execute 通道）。这与既有安全模型一致：管理台 MCP 的写操作本就要求 `plan` + 一次性 confirm token。这样既拿到 Codex 的操作密度，又不违反「不引入常驻模型总控」。**composer 不接任何模型**；意图解析第一版用「命令 + 参数补全」而非 LLM。

**右栏（检查器，380px）**：这是管理台缺的那一栏，映射到本项目最有价值的四类内容：

| 检查器页签 | 内容 | 复用来源 |
| --- | --- | --- |
| **Details 详情** | 当前选中对象的详情：run 的锁/状态/事件、资源的版本与哈希、平台的钉版与能力 | 现有面板逻辑（runs / resources / platforms） |
| **Gates 门禁** | 声明门禁 vs 实际门禁分栏（`requiredGates` vs `state.completed[].gates`，`declaredOnly` 标注） | `panels/run-graph-view.mjs:48-64` + `run-graph.jsx:141-153`（段A P3） |
| **Artifacts 产物** | `evidence/<STAGE>/<n>/output.json` 阅读（realpath 越界防护 + 2MB 上限） | `src/domains/runs/run-artifact.mjs`（段A P3） |
| **Audit 审计** | 事件流与治理漂移、缺口登记（`unverified-registration`） | `src/domains/audit/*` + `panels/governance.jsx:3-4` |

> **不做终端页签**：调研材料的 2×2 卡片含 Terminal，但本架构**不提供 PTY**（§1.2）。该位改为「Gates」，避免与 harness 重复，也避免把「必须鉴权 + 命令白名单」的高危面引入管理台。

**响应式**：`<1024px` 右栏变 overlay（复用现有 `command-overlay` 机制）；`<768px` 左栏变 Sheet；替换现有 ≤1000px 的「侧栏降级为横条」（`components.css:518-532`）。

#### 2.2.3 token / 字体 / 图标 / 交互（管理台）

- **token（按裁定 #1 修正）**：**`tokens.css` 的 `:root` 浅色（墨绿纸白）原样保留不动**，Codex token（§2.1.1）**只替换 `body.dark` 块**；在 `body.dark` 内**删除 `--topbar-grad`（渐变）、`--glow`（发光）、`--shadow-1/--shadow-2`（只留 `--shadow-overlay`）与 `--topbar-grid`/`--grid-line`/`--hairline` 装饰层**；`components.css` 已零裸 hex，**无需逐组件改色**；必须处理的硬编码是 **40 处面板 SVG 色**（`team-graph.jsx` 16 / `run-graph.jsx` 16 / `definition-view.mjs` 8，全为浅色系如 `#f0f9ff`/`#7dd3fc`/`#fef3c7`/`#d97706`/`#ffffff`/`#94a3b8`）→ 因保留双主题，**必须改成随主题变化的语义 token（`:root` 与 `body.dark` 各给一套值）**，不得换成固定深色值；另需覆盖 `@xyflow/react/dist/style.css` 的默认浅色底（覆盖其 CSS 变量或容器底色，且不得破坏浅色主题）。
- **contrast 测试改为「扩展」而非「重写」（按裁定 #1 修正）**：现有断言针对**浅色 `:root` 的语义配对**（`good/good-bg` 等），浅色保留后这些 token 仍在，**原断言保持不动、不会抛 TypeError**；新增：解析 `body.dark` 块 + 深色配对表（`text/bg`、`text-muted/bg`、`text/surface`、`text-muted/surface`、`text/surface-input`、`accent/bg`、`success/bg`、`warning/bg`、`danger/bg`、`bg/accent`），**`--text-faint` 与 placeholder 不入表**（≈3.2:1，仅占位/装饰）；**accent 上的前景必须用深色 `--bg`，不得用白色**（白/accent ≈2.9:1 不通过）。
- **字体**：档 A **继续系统字体栈**（CSP `font-src 'self'`，且不新增依赖），只对齐字阶：UI 13px / 正文 14px / composer 15px / hero 30px·600·-0.02em / 等宽 12.5px。档 B 才考虑把 Inter + JetBrains Mono 的 woff2 打包进 `src/renderer/fonts/`（需确认 OFL 许可可入库）。
- **图标**：新增 `src/renderer/components/Icon.jsx` + `icons.mjs`（24px 网格、1.5px stroke、约 30–40 个路径，零依赖、内联 SVG，不走 `img-src`），替换现有 Unicode 字符图标。
- **交互补齐（仅外壳必需）**：⌘B 折叠左栏（新增，全仓现无 `globalShortcut`，用 renderer 侧 keydown）；命令面板加**焦点陷阱**（现无）；toast 组件（替代/补充 `.notice` + `status-strip`）；全局搜索（接右栏 search input，跨资源/平台/文档）；空状态（terminal glyph + 30px headline + 15px muted 副标题）。

#### 2.2.4 两档实施路径（管理台）

| | **档 A · 最小改动（推荐先做）** | **档 B · 壳层按新栈重写（中期，需授权）** |
| --- | --- | --- |
| 栈 | 现有 Electron + React 19 + Vite 8 + 纯 CSS（**零新增运行时依赖**） | React 19 + TS + Vite + Tailwind v4 + shadcn/ui + react-resizable-panels + `@xterm/xterm` + `@git-diff-view/react` + react-markdown/remark-gfm/Shiki + Zustand |
| 改什么 | token 表、壳层三栏、右栏检查器、图标、⌘B/toast/焦点陷阱/空状态、响应式两档 | renderer 壳层整体重写；业务面板逐个 wrap/restyle |
| 不改什么 | 路由、数据读取、IPC 通道、业务逻辑、测试语义 | 同左（只换壳） |
| 收益 | 拿到 90% 的 Codex 质感；风险可控；不触碰计数契约（若检查器不做成新面板） | 可拖拽分栏、markdown/代码高亮、diff 视图、终端（但终端本方案不做） |
| 代价 | 检查器与图面板的呈现仍受现有面板粒度限制 | ① 新增依赖需授权 ② CSP 下 Tailwind/shadcn/xterm/Shiki 主题必须全部本地化 ③ 计数契约与 4 个生成物同步面扩大 ④ conform 五段门禁要全量重跑 ⑤ 与「只改外壳」的边界更容易失守 |
| 建议 | **先做，且做完再评估档 B** | 只在档 A 被证明不够时启动，且**先做 spike**（提示词 C） |

**档 A 预估**（非承诺，依据 B段方案段 D「预估 7h / 实测 3.5h」的 0.5 倍率与 BP-5 单 P 2–3h 口径）：token + 对比度测试同步 ≈1 个 P；壳层三栏 + 折叠 + 响应式 ≈1.5 个 P；右栏检查器（复用现有面板逻辑，不新增计数）≈2 个 P；图标/toast/⌘B/焦点陷阱/空状态 ≈1 个 P。合计约 **5–6 个 P 块**。

#### 2.2.5 计数契约与生成物同步清单（实施时必须同批）

本次实测的硬编码断言（改视图/面板/通道会直接红）：

| 测试文件 | 断言内容 |
| --- | --- |
| `test/module-manifest.test.mjs:186-197` | `moduleCount=81`、`domainCount=12`、`panelCount=27`、`viewCount=13`、`channelCount=124`，并与 registry.summary 深比较 |
| `test/view-state.test.mjs:23-24` | `views.length === 13` 且 id 去重后 13 |
| `test/module-contracts.test.mjs:18,23` | modules 81 |
| `test/module-shelf.test.mjs:8,13,14` | 81 / 124 / 81 |
| `test/module-composition.test.mjs:39,40,45,49,128` | 81 |
| `test/module-replacement-status.test.mjs:12` | 81 |
| `test/module-seam-v7.test.mjs:19,48`、`test/module-replacement-matrix.test.mjs:23,36` | replaceable 77、protected 4 |
| `test/module-runtime-coupling-policy.test.mjs:28,29,32` | `edgeCount=44` / `allowedCount=44` / `expectedEdgeCount=44` |
| `test/module-registry.test.mjs:32-68` | **结构性**：registry 与 `operations.json` 通道 1:1；registry.views 与 view-definitions 逐字段一致（含 `order === i`）；`panel-loaders.mjs` 的 loader key 必须与 registry panel 模块 **1:1 排序相等**；**禁止 `import('https?:')`** |
| `test/contrast.test.mjs:6-18` | 解析 `tokens.css` 的**第一个 `:root` 块**、要求 6 位 hex，断言**浅色语义配对**（`good/good-bg`、`warn/warn-bg`、`bad/bad-bg`、`text/panel`、`muted/panel`、`accent/panel`、`ink-on-accent/accent`）≥4.5 —— **按裁定 #1 保留浅色后，这些断言仍然有效、不会抛错**；本轮需**扩展**该测试：新增 `body.dark` 块解析 + 深色配对表（§2.1.3），faint/placeholder 不入表 |
| `test/renderer-contracts.test.mjs:11-45` | 21 个面板具名导出 + `PLAN_WRITE_KINDS` 列表 |
| `test/accessibility.test.mjs:8` | opt-in（`MANAGER_A11Y=1`）axe 审计 |

**结论与规则**：
1. **若不新增/删除视图、面板、通道** → 上表 12 个计数/结构测试**零改动**，只有 `contrast.test.mjs` 需要**扩展双主题校验**（§2.1.3）。**这是档 A 的推荐做法（裁定 #4 已确认）。**
   - 「布局位」的精确定义（避免歧义）：在 `WorkspaceScreen.jsx` 里新增一个 `<aside class="inspector">` 容器，内部按页签渲染**现有面板已经导出的组件/逻辑**；**不在** `src/app/view-definitions.json`、`src/app/module-registry.json`、`src/renderer/features/workspace/panel-loaders.mjs` 中新增任何条目，也**不新增** `operations.json` 通道（复用既有 `runs:graph` / `runs:artifact` / `definitions:list` / `definitions:graph`）。
2. 若确实要新增「检查器」面板或「操作意图」视图 → 必须同批改：`src/app/view-definitions.json` + `src/app/module-registry.json`（用 `scripts/generate-module-registry.mjs` 重新生成）+ `src/renderer/features/workspace/panel-loaders.mjs` + 上表全部测试文件 + 生成物 `src/preload.cjs`（`scripts/generate-preload.mjs` 由 `operations.json` 生成，`--check` 模式比对漂移）。
3. 门禁：`npm run conform` = ① lint（eslint src scripts）② preload（`generate-preload.mjs --check`）③ runtime-drift ④ governance-drift ⑤ tests（`--test-concurrency=1`，超时 1200s，`scripts/conform.mjs:14-21,32,37,41`，并要求源码快照前后一致 `sourceStable`）。**每 P 收口必须跑通 conform。**
4. 打包：`npm run package:win` = `collect-seed.mjs` → `build:ui`（generate:preload → build:bridge → lint → vite build）→ `electron-builder --win nsis portable --publish never`；产物 `release/Architecture-Manager-${version}-setup-${arch}.exe` / `-portable-${arch}.exe`；`dist/ release/ seed/ runtime/` 均不入库。

#### 2.2.6 与 B段方案的衔接（不重复造、不碰红线）

| 段 | 状态 | 本方案的衔接方式 |
| --- | --- | --- |
| 段 A · 执行视图 | 已完成并入库（`613ac77a`/`9ec595db`/`53fb63aa`/`324d0b9f`，652 用例 0 红） | **直接作为中栏画布**：run 流程图面板原样保留，只换 token 与容器宽度；gate split inspector 与产物阅读**上移为右栏检查器页签**（同一份数据通道 `runs:graph` / `runs:artifact`，不新增通道） |
| 段 D · 定义视图 | 已完成并入库（`a9881674`/`de9a09e5`/`7614c3a6`，661 用例 0 红） | 同上：构成图作为中栏画布；`definitions:list` 驱动的选择器放进左栏或顶栏，**不重写** |
| 段 B · 定义编辑 | **P 表已成、未批准**（P-B1..P-B6 ≈14h；P-B5 切 `current.json` 须当次授权） | **只预留衔接位**：在构成图画布容器上留一个「编辑态开关」占位（默认关闭，与 P-B1 判据「编辑态默认关闭」一致）。**不实现、不启用、不触碰任何共享仓写入与 `current.json`** |

明确：**本方案不重复段 A/段 D 的任何数据管线**（`run-graph.mjs` / `run-artifact.mjs` / `definition-graph.mjs` / `definition-view.mjs` 全部沿用），也不触发段 B 的红线动作。

---

### 2.3 科研研究系统（ResearchWorkbench）

#### 2.3.1 现状（本次实测）

| 维度 | 现状 |
| --- | --- |
| 骨架 | `web/index.html`（172 行）：`header.topbar:10` → `div.layout:18`（`aside.sidebar:19` + `main.main:36`）→ `script:170`；仅引 `/styles.css:7` 与 `/app.js:170`，**无 CDN/字体/图标库/内联 style** |
| 视图 | 单页多视图：sidebar 固定，`main` 下 5 个 `section.panel`——`#project-panel:37`、`#flow-panel:83`、`#reports-panel:131`、`#audit-panel:145`、`#empty-panel:153`；**4 个初始 `hidden`，由 `app.js:990-1005` 一次性同时取消隐藏 ⇒ 纵向堆叠，不是 tab 切换** |
| 样式 | `web/styles.css`（573 行）：`:root:1-11` 只有 **9 个变量**（`--bg #f5f6f8`、`--panel #ffffff`、`--ink`、`--muted`、`--line`、`--accent`、`--accent-soft`、`--danger`、`--ok`）；**30+ 个硬编码 hex**（`#fff` 16 次、`#fef2f2` 5 次、`#0f172a:170,319`）；字号散点（11/12/12.5/13/13.5/15/18），无字阶变量；圆角 4/6/8/10/999 混用；**`box-shadow` 全文 0 处**（纯 1px 边框分层）；**无 `:focus` / `:focus-visible` / `outline`**；仅 1 个断点 `@media (max-width: 980px):394-399`；**无深色主题**（浅灰底，唯一深色块是顶栏 `#111827:27`、JSON 编辑器 `#0f172a:170`、代码块 `#0f172a:319`） |
| 脚本 | `web/app.js`（2600 行，**单个 IIFE** `:2`–`:2600`，无模块、无全局函数）；状态为 IIFE 内单例 `state:3-22`；渲染混合：`createElement` 135 处为主、`innerHTML` 28 处（多为清空，`body.innerHTML = rendered.html:1821`）；事件绑定 `bind():2495-2578` 内 **34 处逐个 addEventListener，无事件委托** |
| 关键渲染函数 | `renderProjects:865`、`renderTabs:905`、`renderEntities:933`、`renderAudit:1073`、`renderPipeline:1200`、`renderFlow:1320`、`renderReports:1756`、`openReport:1799`、`renderForm:2083`（`renderField:1881` / `renderObjectField:2011` / `renderCardArrayField:2025`）、`renderEvidence:2233`（`renderClaimEvidence:2254` / `renderExperimentEvidence:2341`）、`renderChecksCard:1632` |
| 现有分区 | 项目侧栏 `ul#project-list`（`index.html:22`）；实体列表 `#entity-list:58` + `#type-tabs:45` + `#stats:44` + 搜索 `#entity-search:49` + 状态过滤 `#entity-status-filter:50`；Schema 中文表单 `form#entity-form:65`（`/api/contracts/{type}` 驱动，`TYPE_CN:27-36`、`CORE_FIELDS:40-49`）；**研究流程四列** `div.flow-grid:89-106`（`#flow-gaps:92` / `#flow-candidates:96` / `#flow-experiments:100` / `#flow-decisions:104`，CSS `repeat(4,minmax(0,1fr))` `styles.css:212-217`）；**报告阅读器**三栏 `240px/1fr/180px`（`styles.css:251-256`）：`#report-list:137` / `article#report-view:138`（`max-width:76ch`、`15px`、`line-height:1.75`，`styles.css:279-290`）/ `#report-toc:141`（sticky，`styles.css:348-358`）；审计 `ol#audit-list:150` |
| 交互 | 已有：实体搜索、状态过滤、实体类型 tab、复制按钮 `copyText:407-427`（`navigator.clipboard:410`）、**自研零依赖 markdown 渲染** `renderMarkdown:459`（`escapeHtml:428`/`safeUrl:437`/`renderInline:443`/`renderTable:490`）。**缺失**：toast（错误走 `window.alert:2512` 或写 `#result`）、模态框/dialog、**任何键盘快捷键**（无 keydown/keyup）、视图级 tab、面包屑、主题切换 |
| 证据/交接 | 前端可见：`#evidence-panel:66`、`#handoff-card:123`、`#outline-card:128`；后端 `GET .../claims/{id}/evidence`（`app/api.py:231-234`）、`.../experiments/{id}/provenance`（`:236-239`）、`POST .../handoff`（`:183`）、`POST .../outline`（`:188`） |
| 接口面 | 全部在 `app/api.py:_dispatch:97-266`（23 条路由）；前端 fetch 覆盖 16 个；**未使用** `/export`、`/limitations/shared`、`/graph*`；**无 SSE/流式**（全仓无 `text/event-stream`/`EventSource`/`StreamingResponse`） |
| 约束 | 零构建（`web/` 仅 3 文件，无 package.json/bundler，`app/server.py:116-134` 按后缀回读静态文件，自检只校验 `web/index.html` 存在 `:164-165`）；**无前端测试**（仅 HTTP 层冒烟：`tests/acceptance_m1.py:148-149`、`tests/acceptance_m4.py:126`、`tests/test_api.py:154-156`）；打包 `ResearchWorkbench.spec:9` `datas=[('contracts','contracts'),('domain','domain'),('web','web')]` 原样打入 exe → **改前端必须重打包，否则旧 exe 仍是旧 app.js**（P 表 `:235-236` 已记此坑） |

#### 2.3.2 目标布局与组件映射（科研系统）

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ 顶栏 48px：面包屑（项目 › 视图 › 实体）· 视图切换 · ⌘K · 状态点              │
├──────────┬───────────────────────────────────────────┬───────────────────┤
│ 左栏      │ 中栏（内容宽 720–760px；报告正文保持 76ch）  │ 右栏 检查器 380px  │
│ 260px    │                                           │                   │
│ 项目列表  │  单视图（取代 4 panel 纵向堆叠）：             │  2×2 卡片（96px）： │
│ + 视图导航 │  · 项目：实体列表 + Schema 中文表单           │   证据链 / 交接包   │
│ 32px 行高 │  · 流程：四列 → 2×2 卡片                   │   大纲 / 限制与缺口 │
│ 折叠 56px │  · 报告：正文阅读器（14px / 1.75 / 76ch）    │  搜索框            │
│          │  · 审计：事件句子列表                       │  实体详情 / 审计     │
│          │ 底部 composer（命令条，非模型对话）            │                   │
└──────────┴───────────────────────────────────────────┴───────────────────┘
```

**关键映射决策**：
1. **4 panel 纵向堆叠 → 单视图切换**（最大行为改动）：把 `app.js:990-1005` 的「一次性取消全部 hidden」改为「按当前视图只显示一个 panel」，左栏导航驱动。**后端接口零改动**（23 条路由不变），状态存 `state` 单例并写 `location.hash` 以便回退/刷新。
2. **研究流程四列 → 2×2 卡片**：保留 `#flow-gaps/#flow-candidates/#flow-experiments/#flow-decisions` 四个容器与 `renderFlow:1320` 的条目构造（`flowItem:1246`/`miniButton:1284`/`flowClickGuard:1280`），只把 `styles.css:212-217` 的 `repeat(4,minmax(0,1fr))` 改成 `repeat(2,minmax(0,1fr))` + 卡片 min-height 96px + 间距 12px。这正好落进调研材料的「右栏 2×2 卡片」范式。
3. **报告阅读器三栏 → 中栏正文 + 右栏目录/证据**：左列报告列表（`#report-list:137`，按阶段一/阶段二/论文大纲/其他分组，`app.js:1767-1768`）并入左栏导航；`article#report-view` 留在中栏（保 76ch / 1.75 行高）；`#report-toc:141` 移入右栏（保留 sticky）。
4. **证据链与交接包上移右栏**：`#evidence-panel:66`、`#handoff-card:123`、`#outline-card:128` 作为检查器卡片，复用 `renderClaimEvidence:2254` / `renderExperimentEvidence:2341` / `renderChecksCard:1632`。
5. **composer = 命令条**：接 ⌘K（项目/实体/报告跳转）与「确认点」动作（gap approved / decision confirm，对应 `POST .../confirmations/gap|decision`，`api.py:174`）。**不接模型**、**不做流式**（后端无 SSE）。

#### 2.3.3 token / 交互 / 响应式（科研系统）

- **token**：把 `styles.css:1-11` 的 9 个变量扩成 §2.1.1 的 Codex token 表；再把 30+ 硬编码 hex 逐个替换为变量（可机械执行：先 `grep -oE '#[0-9a-fA-F]{3,8}' web/styles.css | sort | uniq -c` 建映射表，再逐处替换）。**深色为唯一主题**（删除浅灰底 `#f5f6f8` 与白 panel）。报告正文在深色下用 `--text #E6E6E6` / 14px / line-height 1.75 / max-width 76ch——**长文可读性列为验收项**（对比度 ≥4.5:1、行宽不超 76ch、代码块用 `--surface` 底 + 等宽 12.5px）。
- **focus**：全站新增 `:focus-visible { outline: 1px solid var(--accent); outline-offset: 1px; }`（现状零焦点样式，是可访问性硬缺口）。
- **toast**：新增轻量 toast 组件，替换 `window.alert:2512`；错误仍写 `#result` 以保留现有兜底。
- **快捷键**：新增 renderer 侧 keydown（⌘K 命令面板、⌘B 折叠左栏、Esc 关闭浮层）；现状**零快捷键**。
- **图标**：与 管理台同一套内联 SVG 图标表（可复制同一份 `icons.mjs`，保持两端视觉一致）。
- **响应式**：`<1024px` 右栏 overlay、`<768px` 左栏 Sheet；替换现有 980px 单断点。
- **不做**：不改后端、不加 SSE、不引入构建、不改 23 条路由。

#### 2.3.4 两档路径（科研系统）

| | **档 A · 渐进改造（推荐）** | **档 B · 分阶段迁移（需授权）** |
| --- | --- | --- |
| 做法 | 纯 CSS 变量 + 原生 JS 渐进改造，**零构建、零依赖、不重写 app.js** | 把 `web/` 迁到 Vite（+TS 可选）+ Tailwind/shadcn，组件化 |
| 步骤 | ① token 表 + hex 归零 + 深色 ② `index.html` 三栏骨架（新增 `aside.inspector`）③ `app.js` 增量改造：视图切换函数、toast、⌘K、图标、focus ④ 浏览器实测 + 静态冒烟兜底 | ① 抽组件 ② 引入构建产物目录 ③ 改 `ResearchWorkbench.spec` 的 datas ④ 重打包 |
| 风险 | **无前端测试** → 回归只能靠浏览器实测 + `tests/test_api.py:154-156` 静态冒烟 + 后端 362 单元测试不回归；2600 行 IIFE 改错一处即整页崩 | 破坏「零构建 + `datas` 原样打入 exe」的现状；旧 dist exe 必须重打包（P 表已记）；工作区体积与备份登记要跟着改（BP-7） |
| 建议 | **先做** | 只有在档 A 完成后确有组件复用/跨端需求才启动 |

**档 A 预估**（非承诺）：token + hex 归零 ≈1 个 P；三栏骨架 + 单视图切换 ≈1.5 个 P；流程 2×2 + 报告阅读器重排 ≈1 个 P；toast/⌘K/focus/图标/响应式 ≈1 个 P。合计约 **4–5 个 P 块**。

---

### 2.4 可直接使用的提示词（给执行 agent）

> 三份提示词按调研材料 P4 的结构改写，**已注入本项目真实路径与约束**。可原样喂给执行 agent（Codex / Claude Code / Qoder 等）；如需中文可按同结构直译。**每份都要求「Step 0 审计先行、停下来等批准」**，且禁止触碰共享仓。

#### 提示词 A — 管理台档 A 换壳（推荐先做）

```text
You are refactoring an existing production Electron app into a Codex-style desktop shell.
Visual and structural refactor only — NOT a rewrite.

TARGET: <workspace-root>\architecture-manager (v0.9.1, Electron + React 19 + Vite 8, plain CSS, no Tailwind).

SCOPE — KEEP UNCHANGED: all IPC channels (src/app/operations.json), all data-fetching and
domain logic (src/domains/**), the view/panel/module registries and their counts
(13 views / 27 panels / 81 modules / 124 channels / 44 edges), the test suite semantics,
electron-builder config, the CSP policy.
SCOPE — CHANGE ONLY: app shell layout, navigation presentation, theme tokens, icon set,
and the presentation of the run-graph / team-graph panels.
HARD CONSTRAINTS:
  1. Do NOT add, remove or rename any view, panel, module or IPC channel. The inspector
     must be a LAYOUT SLOT that hosts existing panel logic, not a new registry entry.
  2. Do NOT add any runtime dependency. No Tailwind, no icon library, no CDN, no webfont.
     CSP is `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:;
     font-src 'self'; connect-src 'none'` (src/renderer index.html) — remote resources are
     impossible. Fonts stay on the existing system stack; icons become inline SVG components.
  3. Do NOT touch <workspace-root>\tool, <workspace-root>\agent, <workspace-root>\share or any platform directory. This task
     writes only inside <workspace-root>\architecture-manager.
  4. Do NOT delete or rewrite published versions anywhere. Do NOT run git push.
  5. `src/renderer/styles/components.css` already contains zero raw hex — do not introduce any.

STEP 0 — AUDIT BEFORE EDITING (report, then STOP and wait for approval):
  Map the current shell: WorkspaceScreen.jsx (topbar / side-nav / workspace-area),
  styles/tokens.css (:root + body.dark), styles/components.css grid (228px minmax(0,1fr)),
  the 1000px sidebar fallback, view-definitions.json + module-registry.json + panel-loaders.mjs.
  Output a file-by-file plan. Identify the 3 highest-risk areas: global CSS leaks, fixed widths,
  z-index/portals, and the @xyflow/react default light stylesheet. Also read
  test/contrast.test.mjs and report exactly which token/background pairs it asserts.

STEP 1 — TOKENS (DUAL THEME — the light theme stays): leave the `:root` block in
  styles/tokens.css EXACTLY as it is. Replace ONLY the `body.dark` block with this Codex set
  (keep spacing/radius/typography tokens):
  --bg #181819; --bg-sidebar #1B1C1E; --bg-topbar #1D1C1E; --surface #242425;
  --surface-hover #2A2A2C; --surface-input #363637; --surface-composer #282829;
  --border #2F2E31; --border-strong #3A393C; --text #E6E6E6; --text-muted #B8B7BC;
  --text-faint #686869; --accent #339CFF; --success #3FB950; --warning #D29922;
  --danger #F85149; --shadow-overlay 0 8px 24px rgba(0,0,0,.35).
  Accent is allowed ONLY on focus rings, links and the send button. No gradients, no glass,
  no glow, no shadows except --shadow-overlay on overlays. Borders are always 1px.
  Radii 6/8/12px only; spacing on an 8px rhythm.
  DELETE these tokens from the dark block — they violate the rules above: --topbar-grad
  (gradient), --glow, --shadow-1, --shadow-2, and the rgba decoration layers --topbar-grid,
  --grid-line, --hairline. If any of them is also declared in :root, leave the :root copy alone.
  Foreground on an accent background must be dark (--bg), never white
  (white on #339CFF is ≈2.9:1).
  test/contrast.test.mjs must be EXTENDED, not replaced: its existing light-theme assertions
  (good/good-bg, warn/warn-bg, bad/bad-bg, text/panel, muted/panel, accent/panel,
  ink-on-accent/accent) stay untouched and must keep passing. ADD a second pass that parses the
  `body.dark` block and asserts these dark pairs ≥ 4.5: text/bg, text-muted/bg, text/surface,
  text-muted/surface, text/surface-input, accent/bg, success/bg, warning/bg, danger/bg, bg/accent.
  Do NOT assert --text-faint (≈3.2:1 on --bg; placeholder/decorative only).
  Convert all 40 hard-coded SVG colours in panels/team-graph.jsx (16), panels/run-graph.jsx (16)
  and panels/definition-view.mjs (8) — e.g. #f0f9ff, #7dd3fc, #fef3c7, #d97706, #ffffff,
  #94a3b8 — to NEW theme-aware semantic tokens declared in BOTH :root (light values) and
  body.dark (dark values). Do not substitute a single fixed dark value: the light theme must
  keep rendering correctly. Override the @xyflow/react light background in a theme-aware way.

STEP 2 — SHELL: app shell becomes a 3-column CSS grid `260px minmax(0,1fr) 380px` inside a
  100dvh container where only inner regions scroll. Top bar is 48px and spans only the center
  and right columns. Sidebar collapses to a 56px icon rail (150ms ease, persisted in
  localStorage next to the existing 'am-theme' key). Inspector collapses to 0. Below 1024px
  the inspector becomes an overlay; below 768px the sidebar becomes a sheet. Replace the
  existing 1000px fallback. Add ⌘B for the sidebar.

STEP 3 — SURFACES: restyle existing surfaces to the tokens. Type scale: UI 13px, body 14px,
  composer 15px, hero 30px/600/-0.02em, mono 12.5px. Row heights: sidebar 32px, tree 24px.
  Center content column max-width 720–760px. Active sidebar row uses a filled --surface
  background with NO accent bar. Empty states: glyph + 30px headline + 15px muted subtitle.
  Add :focus-visible 1px accent ring everywhere. Add an inline-SVG icon component table and
  replace the Unicode glyph icons.

STEP 4 — INSPECTOR (380px): header "New tab", a search input, and 2×2 cards (min-height 96px,
  12px gap) hosting EXISTING logic: Details, Gates (declared requiredGates vs actual
  state.completed[].gates, keep the declaredOnly marking), Artifacts (evidence reader with the
  existing realpath + 2MB guards), Audit. Do NOT add a Terminal card — this app must not
  provide a PTY.

STEP 5 — COMPOSER: a bottom command bar (max-width 720px, 12px radius, "+" button, chip,
  circular send button). It converts an intent or command into a STRUCTURED PLAN PREVIEW for
  the existing `plan` operations and requires explicit human confirmation before any
  `execute` operation runs. It must NOT call any model.

STEP 6 — VERIFY: npm run lint; npm run conform (lint + preload check + runtime-drift +
  governance-drift + tests). Confirm: no test count assertion changed; no diff outside shell,
  token, icon and panel-presentation files; screenshots at 1440×900, 1024×768 and 390×844 show
  no horizontal scroll and no layout shift; text contrast ≥ 4.5:1 (except the agreed faint
  exception); keyboard focus reaches every interactive element.
  One commit per step. Stop and report after STEP 0 and after STEP 6.
```

#### 提示词 B — 科研系统档 A 渐进改造

```text
You are restyling an existing zero-build static web front end into a Codex-style dark IDE shell.
Progressive enhancement only — do NOT rewrite app.js, do NOT add a build step.

TARGET: <workspace-root>\ai软件开发\科研研究系统\web\  (index.html 172 lines, styles.css 573 lines,
        app.js 2600 lines, a single IIFE). Served by app/server.py as static files.
        The whole web/ directory is packed verbatim into ResearchWorkbench.exe via
        ResearchWorkbench.spec datas — any change requires a repackage.

SCOPE — KEEP UNCHANGED: every backend route in app/api.py (23 routes), all fetch calls and
  their payloads, the state singleton shape, the self-written markdown renderer
  (renderMarkdown / escapeHtml / safeUrl / renderInline / renderTable), copyText,
  and all existing render* functions' logic.
SCOPE — CHANGE ONLY: styles.css tokens and layout, index.html skeleton, and additive
  changes in app.js (view switching, toast, shortcuts, icon component, inspector rendering).
HARD CONSTRAINTS:
  1. No new dependency, no bundler, no CDN, no webfont, no framework. Plain CSS + vanilla JS.
  2. Do NOT convert the IIFE into modules. Do NOT change createElement-style rendering.
  3. Do NOT touch <workspace-root>\tool, <workspace-root>\agent, <workspace-root>\share or any platform directory.
  4. Do NOT commit or push to the research-workbench git repo without explicit approval.

STEP 0 — AUDIT (report, then STOP): list every hard-coded colour in styles.css
  (grep -oE '#[0-9a-fA-F]{3,8}' web/styles.css | sort | uniq -c) and propose the token each maps
  to; list the 5 section.panel elements and where app.js unhides them (around line 990-1005);
  list every addEventListener in bind() (around lines 2495-2578) that touches layout-affected
  nodes; identify the 3 highest-risk areas (the 4-panel unhide, the report reader 3-column grid,
  the flow-grid 4-column grid).

STEP 1 — TOKENS: replace the 9 variables at styles.css:1-11 with the Codex token set
  (--bg #181819, --bg-sidebar #1B1C1E, --bg-topbar #1D1C1E, --surface #242425,
  --surface-hover #2A2A2C, --surface-input #363637, --surface-composer #282829,
  --border #2F2E31, --border-strong #3A393C, --text #E6E6E6, --text-muted #B8B7BC,
  --text-faint #686869, --accent #339CFF, --success #3FB950, --warning #D29922,
  --danger #F85149) and replace EVERY remaining hard-coded hex with a token. The app becomes
  dark-only: remove the light #f5f6f8 background and the white panel. Add a type scale
  (13/14/15/30px, mono 12.5px), radii limited to 6/8/12px, 8px spacing rhythm, 1px borders,
  no shadows except 0 8px 24px rgba(0,0,0,.35) on overlays. Add
  :focus-visible { outline: 1px solid var(--accent); outline-offset: 1px; } — the app
  currently has NO focus styles at all.

STEP 2 — SHELL: index.html becomes topbar (48px) + 3-column grid 260px / minmax(0,1fr) / 380px
  inside a 100dvh container. Sidebar: project list plus view navigation (项目 / 流程 / 报告 /
  审计), 32px rows, active row = filled --surface, no accent bar, collapsible to a 56px icon
  rail with 150ms ease and persisted state. Add aside.inspector on the right. Below 1024px the
  inspector becomes an overlay; below 768px the sidebar becomes a sheet. Replace the single
  980px breakpoint.

STEP 3 — SINGLE VIEW: change the code that unhides all four section.panel elements at once
  into view switching driven by the sidebar, writing location.hash so reload and back/forward
  keep the view. Only one panel is visible at a time. No backend change.

STEP 4 — SURFACES: flow-grid becomes a 2×2 card grid (min-height 96px, 12px gap) keeping the
  four containers #flow-gaps / #flow-candidates / #flow-experiments / #flow-decisions and the
  existing flowItem/miniButton/flowClickGuard builders. Report reader: move #report-list into
  the sidebar, keep article#report-view in the center column (max-width 76ch, 14px,
  line-height 1.75), move #report-toc into the inspector. Host #evidence-panel, #handoff-card
  and #outline-card as inspector cards reusing renderClaimEvidence / renderExperimentEvidence /
  renderChecksCard.

STEP 5 — INTERACTION: add a toast component and replace window.alert; add ⌘K command palette
  (jump to project / entity / report) and ⌘B sidebar toggle via a single keydown listener;
  add an inline-SVG icon component table (same set as the manager app); add a bottom command
  bar (max-width 720px, 12px radius) that only triggers existing confirmation endpoints
  (gap / decision / handoff / outline). It must NOT call any model and must NOT fake streaming —
  the backend has no SSE.

STEP 6 — VERIFY: python -m pytest tests -q (backend must stay green, 362 unit tests);
  curl the static smoke checks used by tests/test_api.py and tests/acceptance_m1.py;
  then load the app in a browser and check 1440×900, 1024×768, 390×844: no horizontal scroll,
  no layout shift, every view reachable, report long-form text stays readable at 76ch with
  contrast ≥ 4.5:1, keyboard focus visible everywhere, no console errors.
  Report that ResearchWorkbench.exe must be repackaged for the change to reach users.
  Stop and report after STEP 0 and after STEP 6.
```

#### 提示词 C — 档 B 可行性 spike（throwaway，不保留代码）

```text
Feasibility spike only. Everything you write is throwaway and must live under a temp
directory; do not modify <workspace-root>\architecture-manager or the research workbench.

QUESTION: can a Codex-style shell stack run under this app's CSP and packaging constraints?
CSP: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:;
font-src 'self'; connect-src 'none'. Electron, no dev server, no network at runtime.

PROBE: build a minimal Vite + React 19 + TypeScript + Tailwind v4 + shadcn/ui page with
react-resizable-panels, @xterm/xterm (+fit addon), @git-diff-view/react, react-markdown +
remark-gfm + Shiki, and Zustand, then:
  1. bundle it with base './' and no external requests; confirm the production build makes
     zero network calls (no CDN, no Google Fonts, no remote icon set);
  2. self-host Inter and JetBrains Mono as woff2 under /fonts and confirm font-src 'self'
     lets them load; record the license of each;
  3. confirm Shiki themes and xterm styles ship locally and render under the CSP;
  4. measure bundle size and cold-start time; note which packages need a Node polyfill or
     break under Electron's file:// loading.
OUTPUT: a short report — feasible / not feasible per package, bundle size, license notes,
and the minimum set of new dependencies. Do not integrate anything. Label all artifacts
throwaway.
```

---

## 3. 与各 harness 的互补整合设计

### 3.1 接入面现状（本次实测）

| 事实 | 证据 |
| --- | --- |
| 六端 bridge 面：codex / dsh / workbuddy 有 `bridge/bridge.json`；zcode / qoder / doubao **无** `bridge/bridge.json`，但**六端都有平台根级 `<端>/bridge.json`**（`schema: ai-platform-bridge/v1.1`，含 `shared.{agentRegistry,toolRegistry,architecturePrompt,readOnly,softwareRegistry}`、`runtimeRoot`、`server`、`defaults.workflowVersions`、`runner`） | `codex/bridge/bridge.json:2-10`、`codex/bridge.json:1-11` |
| `*-config.json` 承担运行面：钉版（`contracts`/`scannerRelease`/`runner`）、`interpreters`、写根、后端、rungs、软件面 | `codex/bridge/runner-config.json:2-4,12-13,16-31` |
| 关键键分布：`projectWriteRoots` 六端 + qoder-cn 全有；`scriptEnvironmentRungs` 七份 config 都有键（doubao 明写「本平台不声明」）；`executionBackend` 七份都有；`softwareProfiles` 仅 workbuddy / zcode / qoder；`softwareConsentGrants` 仅 zcode / qoder（值均为 `[]`） | 各端 config（见 §3.2 表） |
| 入口技能壳 7 处（wf/wfa/wfat 三件）：codex/dsh 在 `bridge/skills/`；workbuddy 在 `skills/` 与 `.workbuddy/skills/`（两份并存）；zcode 在 `.zcode/skills/`（另有 `.zcode/commands/`）；doubao 在 `skills/`；qoder 与 qoder-cn 在 `plugins/ai-workflow-hub/skills/` | — |
| 技能壳结构：frontmatter 仅 `name` + `description`；正文含运行落点、`share/projects`、**任务描述开头加 `[client:<端>]`**、固定路径（解释器固定为 workbuddy 管理器环境 python、内核按 `tool/wf-kernel/current.json` 的 version 解析 `versions\<v>\kernel.py`）、冒烟/执行/红线（含 `kernel.py guard`）/汇报/共享记忆 | `codex/bridge/skills/wf/SKILL.md:1-45` |
| **生成器只渲染 wf/wfa，wfat 无模板** | `architecture-manager/src/domains/onboarding/onboarding-entry-skills.mjs:23-31`（`SLOTS` 表 + `const SKILLS = ['wf','wfa']`）；模板源 `src/runtime/entry-skills/{wf,wfa}/SKILL.md`；落点约定 `docs/entry-skill-locations.md` |
| **六端没有任何宿主规则文件**（`CLAUDE.md` / `.cursorrules` / `qoder.md` / `QWEN.md` / `GEMINI.md` 全部未找到；仅 `dsh/deepseek-harness-src/` 里有第三方 harness 自带的 AGENTS.md/CLAUDE.md） | — |
| **根 `AGENTS.md`（57 KB）未被任何平台配置引用**（六端 `bridge/*.json` 与平台根 `bridge.json` 里 grep `AGENTS.md` 零命中，唯一命中是 `qoder/bridge/capabilities.json:242` 的散文备注）；被机器引用的只有 `AI_ARCHITECTURE_SYSTEM_PROMPT.md`（`shared.architecturePrompt`，`codex/bridge/bridge.json:7`、`codex/bridge.json:7`、`qoder/bridge.json:7`、`zcode/bridge.json:7`） | — |
| 既有导出机制只有两个：`scripts/export-governance-public.mjs`（私有→公开，过滤 inbox 与六端 runtime）、`scripts/export-readme.md`（根 README 模板）；**未找到任何把规则渲染进宿主规则位的脚本** | — |
| MCP：四配方全为 `kind: mcp-stdio`、**`invocable:false` / `transports:[]`**（`software/registry.json:62-92`）；architecture-manager-mcp 3.1.0（21 工具，本体在发布内）、research-workbench-mcp 1.0.3（4 工具，声明式配方无本体）、xmind-mcp 1.0.1（41 工具）、ai-novel-platform-mcp 3.2.0（31 工具）；`_connector 1.0.8`（原生 MCP 发现/调用、协议白名单、凭据内存解析并脱敏）、`_gateway 1.0.5`（引擎不直说 MCP、冻结快照比对、平台内并发锁、`mcpSessions.<id>.mode="persistent"` 长驻 stdio 会话） | 各 manifest |
| 各端实际 MCP 配置只登记**一个 `architecture` server**，指向本端 `bridge/manager-client/mcp_service.py` + 本端 config；导出式登记文件末行明写「Export is not evidence of native registration」 | `qoder/workspaces/architecture-native/mcp.json:2-13`、`workbuddy/workspaces/architecture-native/.mcp.json:2-13`、`codex/bridge/manager-client/mcp-client-registration.json:2-12` |
| 一次 run 的产物：`run-lock.json`(≈23 KB)、`state.json`、`events.jsonl`、`plan.json`、`evidence/`、`commits/`、`transactions/`、`team/`、`reports/`、`prepare-request.json`、`.writer.lock` | 样本 `qoder/runtime/runs/wfat-20261127-173536-6c5464/` |
| 管理台审计 `events.jsonl` 默认根**不在仓内**：`%LOCALAPPDATA%\ArchitectureManager\audit\events.jsonl`（`src/core/paths.mjs:45-47`） | — |
| 门禁命令：`conform` = `python -B -m conformance.conform --config "$PCONF_CONFIG" --out floor.json [--only <softwareId>]`；`repo-lint` = `python -B <release>/scripts/repo_lint.py --tool-root … --agent-root … --report … --markdown … [--bridge …] [--select workflow:repo-lint@x]`；`architecture-ops` = `switch_defaults / switch_current / version_impact / doctor / invocation_matrix`（`switch_current` 做双向 SHA256SUMS 覆盖检查） | `tool/platform-conformance/versions/1.6.3/manifest.json:14,38`、`tool/repo-lint/versions/0.8.1/README.md:40-47`、`tool/architecture-ops/versions/1.5.2/README.md:24-26,38-43` |
| 写权限：`workbuddy/runtime/tmp/4.0.0-p12/policy.json`（`schema: ai-shared-env-policy/v1`）= `readOnlyEnvironments` 1 条 + `writeRoots` 3 条（`workbuddy\runtime\tmp`、`workbuddy\runtime\runs`、`<workspace-root>\ai软件开发`）+ note「除列出的写区外，任何写入均拒绝」 | — |
| 委托端：qoder-cn 有**配置级硬指针** `"bridge": "<workspace-root>\\qoder\\bridge.json"`（`qoder-cn/bridge/qoder-cn-config.json:11`）；trae / codebuddy 只有客户端安装目录，**无 bridge/config/MCP 配置，未找到任何 `delegate` 字段** | — |

### 3.2 分工矩阵（逐 harness）

| harness | 盘上身份 | 它负责 | 本架构负责 | 接入方式（现状 → 建议） |
| --- | --- | --- | --- | --- |
| **Codex** | 运行平台 `codex`（`bridge/bridge.json` + `runner-config.json` + `capabilities.json` 229 行 + `server.mjs` 585 行 + `runner_adapter.py`） | 会话、终端、编辑、模型 | 资源/版本/门禁/审计 | 现状：bridge + 三入口技能壳 + `manager-client` MCP。建议：**加宿主规则片段导出**（`codex/AGENTS.md` 或 `codex/bridge/host-rules/`）+ `bridge.json` 增 `shared.hostRules` 指针 |
| **Qoder** | 运行平台 `qoder`（`qoder-config.json` + `capabilities.json` 319 行 + `workspaces/architecture-native/mcp.json`）；`qoder-cn` 为委托端（硬指针指向 `qoder/bridge.json`） | 同上 | 同上 | 现状：plugins/ai-workflow-hub 三入口 + MCP。注意 **qoder 的 `projectWriteRoots` 只有 fixtures 根 + 业务区**（`qoder/bridge/qoder-config.json:18`，notes 明写「本平台至今没有任何已获授权的真实业务项目写回根」）→ 真实业务写回需另行授权 |
| **Claude Code** | **盘上无任何接入面**（无 bridge、无 config、无 `CLAUDE.md`） | 同上 | 同上 | **建议先做委托端**（最小）：只装一份宿主规则片段 + 入口技能壳，run 落 `qoder` 或 `workbuddy`（`[client:claude-code]` 前缀入台账）。**升为独立运行平台是另一件事**：需 bridge + config + runtime 布局 + 矩阵 + conformance，且按 BP-2 **结论不互抄**、须自己出证 |
| **Cursor** | **盘上无任何接入面** | 同上 | 同上 | 同 Claude Code：先委托（规则落点 `.cursor/rules/*.mdc` 或 `.cursorrules`），后平台 |
| **WorkBuddy** | 运行平台 `workbuddy`，且是**宿主**（技能壳两份并存、manager 环境、内核 policy 落点、`check-wfat-health` 等） | 同上 | 同上 | 现状最完整。建议作为**规则导出与整合的首个试点端**（宿主侧改动面集中） |
| **ZCode** | 运行平台 `zcode`（`.zcode/skills/` + `.zcode/commands/` + `host-environment.json` 603 行 + `script-environment.json` 11881 行） | 同上 | 同上 | 现状：skills + commands 双形态。建议规则片段同时落 `.zcode/` 规则位 |
| **DSH** | 运行平台 `dsh`（`bridge/bridge.json` + `runner-config.json` + `capabilities.json` 222 行 + `deepseek-harness-src/`） | 同上 | 同上 | 现状齐。`deepseek-harness-src/` 自带 AGENTS.md/CLAUDE.md（第三方），**不要覆盖** |
| **Doubao** | 运行平台 `doubao`（`doubao-config.json` + `software-gateway-config.json` + research-workbench body 登记） | 同上 | 同上 | 现状齐；`scriptEnvironmentRungs` 明写「本平台不声明」 |
| **Trae / CodeBuddy** | 客户端安装位（`trae/Trae CN/`、`codebuddy/CodeBuddy CN/`），**无 bridge/config/MCP** | 宿主 | — | 委托（trae→doubao、codebuddy→workbuddy）**仅文档记载，无机器可读痕迹** → 建议补 delegate 指针字段（`bridge.json` 或独立 `delegate.json`），纳入 governance-drift 检查 |

### 3.3 五个整合机制

**机制 1 · 规则导出（新增，最高优先级）**
- 问题：根 `AGENTS.md` 57 KB 太大且**没有任何平台引用它**；宿主侧完全没有「本架构怎么用」的可执行规则。
- 方案：在管理台新增 `src/domains/onboarding/host-rules-export.mjs`，与 `onboarding-entry-skills.mjs` 同构（模板 + 落点表 + staging/export）。模板源 `src/runtime/host-rules/AGENTS.md.tmpl`，**内容只含可执行部分**（约 40–60 行）：① 身份前缀 `[client:<端>]` ② 三入口 `/wf` `/wfa` `/wfat` 与固定路径（内核按 `tool/wf-kernel/current.json` 解析、解释器、本端 config）③ 共享项目状态 `share/projects` 与共享记忆 `share/memory` ④ 红线（已发布只读、不静默换版、写权限只经 `kernel.py guard`、不读别端 `runtime/`）⑤ 汇报格式（版本/当前阶段/阻塞原因/恢复选项四问）。
- 落点（按端类型）：Codex/DSH/通用 → `<端>/AGENTS.md` 或 `<端>/bridge/host-rules/AGENTS.md`；Claude Code → `<端>/CLAUDE.md`；Cursor → `<端>/.cursor/rules/architecture.mdc`；ZCode → `.zcode/` 规则位；Qoder → 插件目录内规则文件。**只写各端 bridge/ 接入面文本层（已在 git 白名单内），不写共享仓、不改任何 `current.json`。**
- 机器可读引用：在 `<端>/bridge.json` 增加 `shared.hostRules`（路径 + sha256），并把「hostRules 与模板一致」纳入 `scripts/check-governance-drift.mjs`（现已有 governance-drift 段，扩一段即可）。
- 注意：**不要覆盖 `dsh/deepseek-harness-src/` 里第三方自带的 AGENTS.md/CLAUDE.md。**

**机制 2 · MCP 面（读为主，写仍需 plan + confirm）**
- 现状：四配方全 `invocable:false`；各端只登记一个 `architecture` server（→ 本端 `bridge/manager-client/mcp_service.py`）。
- 建议：① 把 `architecture-manager-mcp 3.1.0` 的 21 个工具作为**宿主侧只读查询面**（run 状态、版本、资源、审计、门禁读数）——这是 harness 最缺、也最不该自己造的东西；② 写操作继续要求 `plan` + 一次性 confirm token，**不给宿主直接写共享仓的通道**；③ `research-workbench-mcp` 保持 4 工具（`cancel/touch/list` 未进 MVP 是已知缺口，另案）；④ **不提供 PTY/终端 MCP**（§1.2）。
- 已知坑：`research-workbench-mcp` 曾因平台 mcp-stdio 把 `{capability,arguments}` 当单位置参数而 `TRANSPORT_UNREACHABLE`，已由 `_gateway 1.0.5` 长驻会话闭合——新接入端要复跑这条路径。

**机制 3 · 技能 / 工作流包**
- 现状：62 workflow / 36 专家 / 2029 技能 / 8 pack 已版本化；宿主侧只需「入口技能壳」。
- 缺口：**`onboarding-entry-skills.mjs:31` 只渲染 wf/wfa，wfat 无模板** → 新接入端拿不到 `/wfat`。补一份 `src/runtime/entry-skills/wfat/SKILL.md` 模板即可（与 wf/wfa 同构，frontmatter 仍只有 `name`/`description`）。
- 建议：技能壳正文保持精简（现在是固定路径 + 红线 + 汇报），**不要把 57 KB AGENTS.md 灌进去**——那是机制 1 的事。

**机制 4 · 选版与门禁（harness 侧只消费，不复实现）**
- 选版：内核单链（本次显式 → 项目策略 → `versions/anchor.json` → 共享 `current`），生成精确 `run-lock.json`；专家 `tool-lock` 优先。harness **不做选版**。
- 门禁：`conform`（能力地板，可 `--only` 单格）、`repo-lint`（`--select` 单格；已知 3 条已发布字节 definition-mismatch 不原地修）、`architecture-ops`（`switch_current` 双向 SHA256SUMS 覆盖检查）、`kernel.py guard`（写策略默认拒绝）。
- harness 侧只消费 `kernel status` 的四问（有效版本 / 当前步骤 / 阻塞原因 / 恢复选择）。

**机制 5 · 审计记录**
- run 产物（`run-lock` / `state` / `events` / `evidence` / `plan` / `commits` / `transactions` / `team` / `reports`）是**一手证据**，只写本平台 `runtime/runs/`。
- 管理台审计 `events.jsonl` 默认在 `%LOCALAPPDATA%\ArchitectureManager\audit\events.jsonl`，**不在仓内** → 需明确归档/备份策略（BP-7：可重建件给配方 + 逐文件 sha256 + 一条重建命令）。
- 共享状态 `share/projects/<pid>/state.json`（`project-state/v0`：`projectId`/`owner`/`owners`/`checkpoints`/`records`/`rev`/`status`）是**唯一跨端可读的项目状态**；宿主不得直读别端 `runtime/`。

### 3.4 优先级与最小可行版本（MVP）

| 优先 | 事项 | 代价 | 触碰红线？ |
| --- | --- | --- | --- |
| **P0（MVP）** | 宿主规则片段导出器 + **一端落地**（建议 `workbuddy` 或 `codex`）+ `bridge.json` 增 `shared.hostRules` + governance-drift 增一段一致性检查 | 1–2 个 P 块（= §4.3 的 P1+P2） | 否（只写各端 bridge/ 文本层，零共享仓写入） |
| **P1** | 补 `wfat` 入口技能模板（消除 onboarding 只渲染 wf/wfa 的 gap） | 0.5 个 P（= §4.3 的 P3 前半） | 否 |
| **P2** | ~~Claude Code / Cursor 作为委托端接入~~ **按裁定 #7 移出范围（用户不使用这两个平台）** | — | — |
| **P3** | 补 trae / codebuddy 的机器可读 delegate 指针 | 0.5 个 P（= §4.3 的 P3 后半） | 否 |
| **P4** | 若要把 Claude Code / Cursor 升为**独立运行平台**：bridge + config + runtime 布局 + 矩阵 + conformance 自证（结论不互抄） | 每端 2–3 个 P | **是**（平台生产配置 T2 档，须当次授权） |
| **P5（可选）** | MCP 读面扩展（run/审计/门禁读数给宿主） | 1–2 个 P | 需评估是否改已发布 MCP 配方（改则须发新版本目录） |

**MVP 定义**：一端（建议 `workbuddy`）能通过一份 ≤60 行的宿主规则片段，让宿主在**不知道 57 KB AGENTS.md 存在**的情况下，正确做到：加 `[client:<端>]` 前缀、找到三入口与内核、只经 `guard` 写、把四问汇报说全；并且 governance-drift 能机器校验该片段与模板一致。

---

## 4. 分阶段实施路径

> 档位按 4.0.0 r2 的风险三档：**T0 只读**（产出读数即可停）/ **T1 候选**（停在下一次完整提交）/ **T2 生产**（交接检查点 + run 结清 + 回滚锚）。本方案 S1–S3 全部落在 **T1**；只有 §4.5 列出的动作是 T2，需当次授权。

### 4.0 S0 · 前置裁定（**已完成，2026-12-06**）

7 项裁定 + §5.2 追加的 4 项已由用户逐条回答，**全部裁定与执行口径见 §0.1**。原表保留如下（建议列已被裁定覆盖）：

| 裁定项 | 选项 | 原建议 | **实际裁定（见 §0.1）** |
| --- | --- | --- | --- |
| 浅色主题去留 | ① 删除 ② 保留 | ① | **② 保留**（Codex 只落 `body.dark`） |
| `--text-faint` 冲突 | ① 测试排除 ② 提亮 | ① | **① 排除 faint/placeholder** |
| 字体策略 | ① 系统栈 ② 本地打包 | ① | **① 系统栈** |
| 图标策略 | ① 内联 SVG 表 ② 图标库 | ① | **① 内联 SVG 表** |
| 检查器是否新增面板条目 | ① 布局位 ② 新增面板 | ① | **① 布局位**（计数契约零改动） |
| `docs/` 是否入 git 白名单 | ① 入 ② 不入 | ① | **① 入**（改 `.gitignore`，**不提交**） |
| 科研系统是否深色唯一主题 | ① 是 ② 保留浅色 | ① | **② 深色默认 + 保留浅色** |

产出：§0.1 裁定表（本文件 §5 的 11 项开放问题全部清零）。

### 4.1 S1 · 管理台档 A（T1，约 5–6 个 P 块）

| P | 目标 | 产出 | 验收 |
| --- | --- | --- | --- |
| P1 | token 换肤（**双主题**） | `tokens.css` 的 `:root` 浅色**不动**；`body.dark` 换成 Codex token 并**删除 `--topbar-grad`/`--glow`/`--shadow-1`/`--shadow-2`/网格装饰层**；40 处面板 SVG 硬编码色（`team-graph.jsx` 16 / `run-graph.jsx` 16 / `definition-view.mjs` 8）改为**随主题变化的语义 token**（浅/深各一套）；覆盖 `@xyflow/react` 默认浅色底且不破坏浅色主题；**扩展** `contrast.test.mjs`（浅色断言保留 + 新增 `body.dark` 解析与深色配对表） | `npm run conform` 五段全绿；深色截图（1440×900）无彩色装饰、无渐变/发光/阴影（浮层除外）；浅色主题仍可用且不发黑；renderer 内 `grep -roE '#[0-9a-fA-F]{3,8}' src/renderer` 除 tokens.css 外为 0 |
| P2 | 壳层三栏 | `WorkspaceScreen.jsx` + `components.css` 改 260/1fr/380 grid、48px 顶栏只跨中右、56px 折叠导轨（150ms + localStorage）、1024/768 两档断点 | 三档截图（1440×900 / 1024×768 / 390×844）无横向滚动、无布局位移；折叠状态刷新后保持 |
| P3 | 右栏检查器 | 380px 检查器：Details / Gates / Artifacts / Audit 四页签，**复用现有面板逻辑**，不新增 registry 条目 | 计数断言零变化（13/27/81/124/44/77/4 全部原值）；点 run → 图 → 节点 → 产物链路仍通 |
| P4 | 图标与交互补齐 | 内联 SVG 图标表替换 Unicode 图标；⌘B；命令面板焦点陷阱；toast；全局搜索；空状态 | 键盘可达全部交互元素；`MANAGER_A11Y=1` 的 axe 审计（`test/accessibility.test.mjs:8`）无新增违规 |
| P5 | 打包与读回 | `npm run package:win` 出 nsis + portable | 产物可启动；`dist/ release/ seed/ runtime/` 仍不入库；版本号是否抬由你定（抬则属 T2） |

**风险与回退**：每 P 一个 commit，任一 P 失败即停在该 P 之前的状态（git 可回退）；**最大的返工风险是 P3 误做成新面板**（会牵动 §2.2.5 表中 12 个测试 + 生成物 `module-registry.json` / `preload.cjs`）——P3 开始前必须先确认 registry 未变。

### 4.2 S2 · 科研系统档 A（T1，约 4–5 个 P 块）

| P | 目标 | 产出 | 验收 |
| --- | --- | --- | --- |
| P1 | token + 深色 + focus | `styles.css` 变量表替换、30+ hex 归零、深色唯一主题、`:focus-visible` | 全站无裸 hex（grep 计数为 0）；正文对比度 ≥4.5:1；键盘焦点可见 |
| P2 | 三栏骨架 + 单视图 | `index.html` 三栏 + `aside.inspector`；`app.js` 的 4-panel 一次性取消隐藏改为视图切换 + `location.hash` | 五视图可切换、刷新与前进后退保持；**后端 23 条路由零改动**；`pytest tests -q` 362 单测绿 |
| P3 | 流程 2×2 + 报告阅读器重排 | `flow-grid` 改 2×2 卡片；报告列表入左栏、TOC 入右栏 | 四列内容不丢、条目与按钮功能不变；报告 76ch / 1.75 行高保持 |
| P4 | 交互补齐 | toast 替换 `window.alert`；⌘K；⌘B；内联 SVG 图标；命令条（只触发既有确认端点） | 浏览器实测三档分辨率；无 console 报错；`tests/test_api.py` 静态冒烟绿 |
| P5 | 重打包 | 重新 `pyinstaller` 出 `ResearchWorkbench.exe` | 新 exe 内 `web/` 为新版；旧 exe 明确标注作废（P 表 `:235-236` 已记此坑） |

**风险与回退**：**无前端测试**是最大风险——P2/P3 改的是 2600 行 IIFE 里的渲染与隐藏逻辑。缓解：每 P 后做一次浏览器全流程实测（建项目 → 实体 → 流程 → 报告 → 审计），并保留 `git diff` 可回退（科研系统是独立 git 仓，提交需它自己的授权）。

### 4.3 S3 · harness 整合 MVP（T1，约 2–3 个 P 块）

| P | 目标 | 产出 | 验收 |
| --- | --- | --- | --- |
| P1 | 规则导出器 | `host-rules-export.mjs` + `AGENTS.md.tmpl`（≤60 行）+ 落点表 | 生成的片段与模板逐字一致；不写共享仓；不改任何 `current.json` |
| P2 | 一端落地 + 机器可读引用（**降级为候选文件**） | 试点端 **`workbuddy`**（裁定 #6）落规则片段；**不改 `workbuddy/bridge.json`**，改为产出候选文件（如 `workbuddy/bridge/bridge-candidate-hostrules.json`）内含 `shared.hostRules`（路径 + sha256）；`check-governance-drift.mjs` 增一致性段（先按候选文件校验） | `npm run conform` 绿；候选文件与模板一致可机检；**生产 `bridge.json` 写入待用户当次授权**；该端一次真实 `/wf` 冒烟记 `platform=workbuddy`（跑 run 前先确认） |
| P3 | wfat 模板 + delegate 指针 | `src/runtime/entry-skills/wfat/SKILL.md`；trae / codebuddy 的 delegate 指针（**Claude Code / Cursor 按裁定 #7 移出范围**） | 新接入端可拿到 `/wfat`；delegate 指针可被 governance-drift 读取 |

**风险**：规则片段若写得太长会变成第二份 AGENTS.md（宿主上下文成本）；若太短会漏红线。判据：片段 ≤60 行、只含可执行规则、不含历史叙述。

### 4.4 S4 · 档 B 决策点（spike，T1，约 1 个 P 块）

用提示词 C 做一次**一次性可行性验证**（Tailwind v4 + shadcn/ui + react-resizable-panels + xterm + diff viewer + markdown/Shiki + Zustand 在 `connect-src 'none'` / `font-src 'self'` / Electron `file://` 下能否本地打包运行）。**结论为「可行且必要」才另立方案**；结论为「可行但非必要」就停在档 A。spike 产物一律标 throwaway，不进任何仓。

### 4.5 红线与授权矩阵（本方案全程不触发 T2）

| 动作 | 档 | 本方案是否触发 |
| --- | --- | --- |
| 改 `tool/` `agent/` `software/` 已发布字节 | 禁止 | **否** |
| 切换任何 `current.json`（含 `tool/wf-kernel`） | T2 | **否** |
| 新建发布版本目录 | T2 | **否**（管理台与科研系统都不在三仓内） |
| 改平台生产配置 `bridge/*config.json` | T2 | **否**（S3 P2 按裁定降级为**候选文件**；写 `workbuddy/bridge.json` 生产字段待用户当次授权） |
| git 推送（根仓 / 公开仓 / research-workbench） | T2 | **否**（本方案不推送） |
| **git 本地提交（根仓 / research-workbench）** | **T2**（4.0.0 r2 §3 写权限表） | **否**（执行期一律不提交；改动留在工作树，用户审阅后自行提交） |
| 新增运行时依赖 | 需授权 | 档 A **否**；档 B **是**（须单独批准） |
| 改 `.gitignore` 白名单（让 `docs/` 入库） | 需授权 | **已裁定纳入**（裁定 #5）；本轮只改 `.gitignore` 文件，**不提交** |
| 抬管理台版本号（0.9.1 → 0.10.0） | T2 | **否**（裁定 #8 不抬） |
| 段 B 的 P-B5（切 `current.json` / `publish_team.py`） | T2 红线 | **否**（本方案只预留开关位） |

### 4.6 风险登记

| 编号 | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| R1 | 检查器被实现成新面板 | 牵动 §2.2.5 表中 12 个测试 + 生成物，P3 工期翻倍 | S0 裁定「布局位」；P3 前校验 registry 未变 |
| R2 | `contrast.test.mjs` 未扩展双主题校验（深色 token 无对比度保障） | 深色可读性失控 | P1 扩展该测试（浅色断言保留 + `body.dark` 解析 + 深色配对表），faint/placeholder 不入表 |
| R2b | 40 处面板 SVG 硬编码浅色未改 | 深色下图形发白、对比度不达标 | P1 验收含 `grep -roE '#[0-9a-fA-F]{3,8}' src/renderer` 除 tokens.css 外为 0 |
| R2c | 渐变 `--topbar-grad` / 发光 `--glow` / 多档阴影未删 | 违反 Codex 视觉规则 | P1 验收含截图检查「无渐变/发光/阴影（浮层除外）」 |
| R3 | 科研系统 2600 行 IIFE 无前端测试 | 改隐藏逻辑易整页崩 | 每 P 浏览器全流程实测 + 静态冒烟 + 独立 git 可回退 |
| R4 | `@xyflow/react` 默认浅色样式与深色 token 冲突 | 图面板发白 | P1 覆盖其 CSS 变量/容器底色 |
| R5 | 档 B 引入依赖在 CSP 下不可用 | 返工 | 先做 S4 spike |
| R6 | 宿主规则片段过长/过短 | 上下文成本或漏红线 | ≤60 行、只含可执行规则、governance-drift 校验一致 |
| R7 | 文档漂移（README/AGENTS/platform.md 已滞后） | 方案被旧读数误导 | 本方案全部以本次实勘为准；漂移清单见第一阶段报告 §5 |
| R8 | 旧 exe / 旧安装包不自动获得新 UI | 用户看不到改动 | 管理台 `package:win`、科研系统重打包，均列入 P5 |

---

## 5. 未核实项与开放问题

### 5.1 未核实（需下一轮确认）

1. **Trae 的 MCP 配置**——第一阶段据 `科研研究系统/docs/A6-MCP-真实宿主联调-20261205.md` 记 Trae 挂 `Trae CN\User\mcp.json`；本轮实勘在 `trae/` 下**未找到** `mcp.json`。两者需对账（可能在用户目录而非 `<workspace-root>\trae\`）。
2. **`tool/wf-kernel/current.json` 只有 `{"version":"1.0.5"}`**——无 `schema`、无 `hashManifest`，与其他指针不同构；是否有意为之未核实（若规则导出要引用内核版本，需确认校验口径）。
3. **`dsh/deepseek-harness-src/` 自带 AGENTS.md / CLAUDE.md 的归属**——第三方 harness 源码，规则导出必须避开；其路径边界未逐文件确认。
4. **管理台 `test/accessibility.test.mjs` 的 axe 覆盖范围**——opt-in（`MANAGER_A11Y=1`），深色 token 下是否已有基线违规未跑。
5. **Inter / JetBrains Mono 的 OFL 许可是否允许入库**（档 B 才需要）。
6. **六个 `team-wfat-*` 资源与 `agent-team` 的 peer-lock 清单**——第一阶段记 peer-lock 钉 20 位专家，本轮未复核；S3 补 wfat 模板时需对齐。
7. **docs-site 与管理台的视觉语言分叉程度**——`tokens.css:8` 自述与文档站「同一套安静气质」（墨绿纸白）。管理台换 Codex 近黑蓝后，docs-site 是否需要同步换肤、以及 docs-site 双档（internal/shareable）的对比度判据是否受影响，未核实。

> 本轮已核实并写入正文的两项（原列为未核实）：`test/contrast.test.mjs` 的配对表与读取方式（§2.1.3）、面板内硬编码色的数量与位置（§2.2.1）。

### 5.2 开放问题（**11 项已全部裁定，2026-12-06**）

> **状态：全部已裁定。** 裁定内容与执行口径见 **§0.1**；下列原文保留作为问题出处，用户回答原文一并保留。

1. **浅色主题是否删除**（管理台已有 `body.dark` 切换 + `am-theme` 持久化；调研材料的 Codex 视觉无浅色）。可以不删
2. **`--text-faint` 冲突解法**：改测试配对表（排除 faint，本方案默认建议）还是提亮 token 到约 `#7C7C7E`。看你
3. **字体**：系统栈（零依赖）还是本地打包 Inter/JetBrains Mono。按照你的想法
4. **检查器是否新增 registry 条目**（决定计数契约是否动）。按照你的想法
5. **`docs/` 是否纳入 git 白名单**（否则本方案与第一阶段报告都只在本机可读，且 BP-6「入库先行」不成立）。按照你的想法
6. **harness 整合的试点端**：`workbuddy`（宿主侧最完整）还是 `codex`（bridge 面最完整）。workbuddy/trae/qoder-cn任选
7. **Claude Code / Cursor**：只做委托端（快、不动分母），还是直接升为独立运行平台（慢、须自证、动六端分母）。我用的平台里没有这两个呀？
8. **管理台版本号是否抬**（0.9.1 → 0.10.0）：抬则属 T2 生产档。按照你的想法
9. **科研系统是否接受「深色唯一主题」**（当前是浅色，报告阅读器以「读书感」为设计目标）。按照你的想法
10. **档 B 是否值得启动**（建议：先做 S4 spike 再定，不要现在就排期）。按照你的想法
11. **docs-site 是否跟随换肤**：管理台换成 Codex 近黑蓝后，文档站保持墨绿纸白会造成两个消费面视觉语言分叉；同步换肤会牵动 `docs-conform` C1–C11 与双档白名单。按照你的想法

---

## 6. 附录：开源参考与许可提醒

| 项目 | star（2026-12-06 实测） | 许可 | 可借鉴什么 | 约束 |
| --- | --- | --- | --- | --- |
| siteboon/claudecodeui | ≈14.9k | **AGPL-3.0** | 聊天 + 文件树 + Git + 终端 + 会话管理的一站式信息架构 | **只借鉴设计，不 vendor 代码** |
| winfunc/opcode | ≈22.5k | **AGPL-3.0** | Tauri2 + React + shadcn 桌面栈、diff viewer、checkpoint | 同上 |
| BloopAI/vibe-kanban | ≈28.9k | Apache-2.0 | workspace 内分支 + 终端 + 预览 | 已公告 sunsetting，**仅 UX 参考** |
| jakemor/kanna | ≈747 | MIT | 项目优先侧栏 + 运行状态点、Plan mode、PTY 终端 | 可参考「项目优先」导航；**PTY 不做**（§1.2） |
| MichengAI/dsh-codex-ui | ≈323 | Apache-2.0 | Codex token、56px 导轨、会话树 | 与本方案 token/导轨一致，可对照 |

**技术实现路径（档 B 候选，非本方案默认）**：React 19 + TS + Vite + Tailwind v4 + shadcn/ui；`react-resizable-panels`；`@xterm/xterm` + fit（**本方案不做终端**）；`@git-diff-view/react`；react-markdown + remark-gfm + Shiki；Zustand；流式用 SSE/useChat（**本架构无 SSE，不做**）。要点：侧栏 collapsible icon + ⌘B；composer 自动增高上限 200px、Enter 发送 / Shift+Enter 换行、流式时发送键变停止；只在贴底时自动滚动；xterm FitAddon + 50–100ms 防抖；diff 虚拟化；⌘K 命令面板；**PTY 必须鉴权 + 命令白名单（上线与 demo 的分界线）**。
