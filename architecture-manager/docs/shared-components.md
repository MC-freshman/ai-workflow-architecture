# 渲染层共享件层（shared）

本文登记 `src/renderer/shared/` 与 `src/renderer/features/workspace/` 下的**壳层与共享组件**。这些文件**不是** `src/app/module-registry.json` 的模块，不进 registry 计数；本文是它们的唯一登记处（裁定 D2「甲」，2026-12-07）。

## 1. 为什么零计数

`src/app/module-registry.json` 是机器生成的派生视图（`scripts/generate-module-registry.mjs`），来源只有四处：`src/app/operations.json`（通道）、`src/domains/`（域导出）、`src/renderer/panels/*.jsx` + `FEATURE_PANELS` 白名单（面板）、`src/app/view-definitions.json`（视图）。

- 生成器**不扫描** `src/renderer/shared/`，也**不扫描** `src/renderer/features/workspace/`（除 `FEATURE_PANELS` 里的 `features/intake/BodyIntakePanel.jsx`）。
- 共享件**不经** `panel-loaders.mjs` 加载：加载靠渲染层相对 `import`，而 `test/module-registry.test.mjs` 断言 loader map 与 registry 面板模块 **1:1**，共享件不得进 loader map。
- 因此共享件层**不需要**、也**不得**为可加载性而进 registry；进 registry 反而会改动计数契约。

保持原值的计数契约（判据见括号内测试）：

| 计数 | 值 | 判据 |
| --- | --- | --- |
| `moduleCount` | 81 | `test/module-manifest.test.mjs`、`test/module-contracts.test.mjs`、`test/module-shelf.test.mjs`、`test/module-composition.test.mjs` |
| `domainCount` | 12 | `test/module-manifest.test.mjs` |
| `panelCount` | 27 | `test/module-manifest.test.mjs` |
| `viewCount` | 13 | `test/module-manifest.test.mjs`、`test/view-state.test.mjs` |
| `channelCount` | 124 | `test/module-manifest.test.mjs`、`test/module-shelf.test.mjs`、`test/module-registry.test.mjs` |
| 耦合边 `edgeCount` / `allowedCount` / `expectedEdgeCount` | 44 | `test/module-runtime-coupling-policy.test.mjs` |
| 可替换模块 | 77（+ 4 不可替换 = 81） | `test/module-contracts.test.mjs`、`test/module-replacement-matrix.test.mjs`、`test/module-seam-v7.test.mjs`、`test/module-shelf.test.mjs` |

## 2. S1（档 A）新增的 8 件

| 文件 | 导出 | 职责 | 实际引用处 |
| --- | --- | --- | --- |
| `src/renderer/shared/icons.mjs` | `ICONS` / `ICON_NAMES` / `NAV_ICON_NAMES` / `NAV_ICON_FALLBACK` / `STATUS_GLYPH_TEXT` / `resolveIconName` | 内联 SVG 图标表（替代 Unicode 字形），导航与状态图标名映射 | `WorkspaceScreen.jsx`、`inspector/Inspector.jsx` |
| `src/renderer/shared/Icon.jsx` | `Icon` | 图标渲染组件（`aria-hidden`，尺寸/线宽走 props） | `WorkspaceScreen.jsx`、`inspector/Inspector.jsx`、`shared/Toast.jsx`、`panels/cockpit.jsx`、`panels/platform.jsx`、`panels/safety.jsx` |
| `src/renderer/shared/toast.mjs` | `TOAST_TONES` / `TOAST_LIMIT` / `TOAST_DURATION` / `createToast` / `appendToast` / `pushToast` / `dismissToast` | toast 纯函数状态（无 IPC、无定时器） | `shared/Toast.jsx` |
| `src/renderer/shared/Toast.jsx` | `useToasts` / `ToastRegion` | 轻量 toast：`role="status"` + `aria-live="polite"`，容器常驻；不改 `.status-strip` 的 DOM 与语义 | `WorkspaceScreen.jsx` |
| `src/renderer/shared/EmptyState.jsx` | `EmptyState` | 空状态占位（标题 + 说明 + 图标） | `WorkspaceScreen.jsx`、`inspector/Inspector.jsx`、`panels/documents.jsx`、`panels/platform.jsx` |
| `src/renderer/features/workspace/global-search.mjs` | `GLOBAL_SEARCH_LIMIT` / `buildGlobalSearchEntries` / `filterGlobalSearchEntries` | ⌘K 全局搜索的条目构造与过滤（纯函数） | `WorkspaceScreen.jsx` |
| `src/renderer/features/workspace/inspector/inspector-view.mjs` | `INSPECTOR_TABS` / `LOCK_TEXT` / `matchesQuery` / `shortHash` / `buildGateSplit` / `buildArtifactRows` / `buildRunSummary` | 右栏检查器的视图纯函数（门禁拆分、产物行、run 摘要） | `inspector/Inspector.jsx` |
| `src/renderer/features/workspace/inspector/Inspector.jsx` | `InspectorPanel` | 右栏检查器（`<aside class="inspector">` 布局位，裁定 #4：不新增 registry 条目） | `WorkspaceScreen.jsx` |

## 3. 同层既有文件（未在本轮改动）

`src/renderer/shared/`：`GatewayBindings.jsx`、`SchemaFields.jsx`、`TaskProgress.jsx`、`module-impact.mjs`、`onboarding-draft.mjs`、`plan-center-view.mjs`、`refresh-controller.mjs`、`request-coordinator.mjs`、`schema-fields.mjs`、`task-client.mjs`、`useDomainCommands.mjs`、`usePlanState.mjs`、`useScopedState.mjs`、`useSelectionApi.mjs`、`view-state.mjs`。

`src/renderer/features/workspace/`：`WorkspaceScreen.jsx`、`useManagerController.jsx`、`useWorkspaceState.mjs`、`ViewRenderer.jsx`、`commands.mjs`、`panel-loaders.mjs`、`pilot/*`（替换试点，非生产路径）。

## 4. 边界

1. **不得出现裸颜色值**：颜色一律走 `src/renderer/styles/tokens.css` 的语义 token（该文件是唯一允许裸十六进制的地方）。
2. **不得新增 IPC 通道**：通道集合由 `src/app/operations.json` 单一声明源决定，registry 通道判据要求逐字一致；共享件只用已声明通道。
3. **不得进 `panel-loaders.mjs`**：loader map 与 registry 面板模块 1:1；某件若要成为面板，必须同批改 `panels/`（或 `FEATURE_PANELS`）、`view-definitions.json`、loader map，并重生成 registry——那是计数变更，须另立 P 表。
4. **不得改成 registry 模块**：本层的登记处就是本文；`docs/module-map.md` 的模块职责不覆盖本层。

## 5. 判据

- `node scripts/generate-module-registry.mjs --check` 通过（无 `MODULE_REGISTRY_DRIFT`，manifests 一致）。
- 上表七个计数保持原值。
- `npm run conform` 五段全绿（`docs/` 不在 `sourceSnapshot` 范围内，本文不改 conform 源快照）。
