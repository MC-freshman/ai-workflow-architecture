import {TaskProgress} from '../../shared/TaskProgress.jsx';
import React, { useEffect, useRef, useState } from 'react';
import { PlanPreview } from '../../panels/plan-preview.jsx';
import { friendlyError, PLAN_WRITE_KINDS } from '../../presenter.mjs';
import registry from '../../../app/module-registry.json';
import { ViewRenderer } from './ViewRenderer.jsx';
import { InspectorPanel } from './inspector/Inspector.jsx';
import { Icon } from '../../shared/Icon.jsx';
import { EmptyState } from '../../shared/EmptyState.jsx';
import { ToastRegion, useToasts } from '../../shared/Toast.jsx';
import { NAV_ICON_FALLBACK, NAV_ICON_NAMES } from '../../shared/icons.mjs';
import { buildGlobalSearchEntries, filterGlobalSearchEntries } from './global-search.mjs';


// Navigation groups and view metadata are registry-driven (P3, approved P-table 20261111).
const NAV_GROUPS = registry.views.reduce((groups, view) => {
  let group = groups.find((entry) => entry.label === view.group);
  if (!group) { group = { label: view.group, ids: [] }; groups.push(group); }
  group.ids.push(view.id);
  return groups;
}, []);

const VIEW_META = Object.fromEntries(registry.views.map((view) => [view.id, view.description]));

// S1 P4：Unicode 字形图标全部换成内联 SVG（src/renderer/shared/icons.mjs + Icon.jsx）。
// 图标节点 aria-hidden="true" 且内部不含任何文本节点，因此：
//   · 「▦ 仪表盘」不再进按钮的可访问名（Task 2 遗留 minor 已修）；
//   · test/electron-smoke.test.mjs:69 与 scripts/accessibility/audit-electron.mjs:48
//     按 `.nav-item` 的 textContent 精确匹配视图名的断言仍然成立（SVG 的 textContent 为空串）。
const NAV_ICON = (id) => NAV_ICON_NAMES[id] || NAV_ICON_FALLBACK;

export function WorkspaceScreen(model) {
  const {workspace,setWorkspace,workspaceSession,inventory,setInventory,busy,setBusy,message,setMessage,recordProgress,api,planPreview,setPlanPreview,planPayload,setPlanPayload,appVersion,setAppVersion,transactionProgress,setTransactionProgress,showExcluded,setShowExcluded,selectedDocument,setSelectedDocument,documentDraft,setDocumentDraft,sensitiveConfirmed,setSensitiveConfirmed,softwareResults,setSoftwareResults,gitDetails,setGitDetails,sensitiveScan,setSensitiveScan,catalogDetail,setCatalogDetail,catalogFilter,setCatalogFilter,documentFilter,setDocumentFilter,skillDetail,setSkillDetail,skillFilter,setSkillFilter,resourceFilter,setResourceFilter,targetVersions,setTargetVersions,integrationKind,setIntegrationKind,integrationTargetId,setIntegrationTargetId,integrationMode,setIntegrationMode,integrationPaths,setIntegrationPaths,integrationPath,setIntegrationPath,integrationTarget,setIntegrationTarget,integrationText,setIntegrationText,integrationTargetVersion,setIntegrationTargetVersion,platformSuggestion,setPlatformSuggestion,dark,setDark,view,setView,VIEWS,activeView,scan,refreshGit,gitState,resources,documentSummaries,visibleDocuments,software,agents,skills,integrationOptions,inspectorSelection,setInspectorSelection,reloadIntegrationTarget,previewIntegration,previewPlatform,checkPlatform,addPlatformDirectory,openCatalog,previewRegistryAction,previewResource,openDocument,previewDocument,checkSoftware,previewSoftware,previewSoftwareImport,previewSoftwareRecipe,previewSoftwareLocation,previewSoftwareConnectorLaunch,previewSoftwareRevert,previewGit,executePlan,inspectAnchor,previewAnchor,previewAnchorAlignment,anchorReport,friendlyError,PLAN_WRITE_KINDS}=model;

  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState('');
  const [paletteIndex, setPaletteIndex] = useState(0);
  // S1 P2 壳层状态：左栏折叠态持久化（与 am-theme 同一 localStorage 机制）；
  // 检查器与 Sheet 为会话内状态，默认都是收起。
  const [railCollapsed, setRailCollapsed] = useState(() => localStorage.getItem('am-sidebar-collapsed') === '1');
  // S1 P3：检查器默认在 ≥1024px 展开、<1024px 默认收起（overlay）；已存的值优先于默认值。
  const [inspectorOpen, setInspectorOpen] = useState(() => {
    const stored = localStorage.getItem('am-inspector-open');
    if (stored === '1') return true;
    if (stored === '0') return false;
    return window.innerWidth >= 1024;
  });
  const [sheetOpen, setSheetOpen] = useState(false);
  // S1 P4：命令面板焦点陷阱。paletteOpenRef 让全局 keydown 在不重挂监听的前提下读到最新开合状态；
  // paletteReturnRef 记住打开前的焦点元素，关闭后还回去；paletteRef 供 Tab 陷阱使用。
  // 首焦由面板 input 的 autoFocus 提供（显式调用会与 autoFocus 抢时序，见归还逻辑注释）。
  const paletteRef = useRef(null);
  const paletteReturnRef = useRef(null);
  const paletteOpenRef = useRef(false);
  paletteOpenRef.current = paletteOpen;
  // S1 P4：toast（补充 status-strip，不改动 status-strip 本身）。
  const { toasts, notify, dismiss } = useToasts();

  /** 打开命令面板：先记下触发元素，再切状态，保证归还目标不是面板内部节点。
   *  · 鼠标/按钮触发：event.currentTarget 就是那个按钮。
   *  · ⌘K 触发：事件来自 window，currentTarget 是 window，此时必须退回 document.activeElement，
   *    否则归还目标会被记成 window（无法聚焦），Esc 后焦点只好落到 body。
   *  放在 keydown effect 之前：effect 里 ⌘K 分支要调用它（声明先于使用，避免 TDZ / 陈旧闭包）。 */
  const openPalette = (event) => {
    const fromEvent = event?.currentTarget;
    const candidate = fromEvent && fromEvent.nodeType === 1 ? fromEvent : document.activeElement;
    paletteReturnRef.current = candidate && candidate !== document.body ? candidate : null;
    setPaletteOpen(true);
    setPaletteQuery('');
    setPaletteIndex(0);
  };

  useEffect(() => { localStorage.setItem('am-sidebar-collapsed', railCollapsed ? '1' : '0'); }, [railCollapsed]);
  useEffect(() => { localStorage.setItem('am-inspector-open', inspectorOpen ? '1' : '0'); }, [inspectorOpen]);

  useEffect(() => {
    const onKey = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (paletteOpenRef.current) { setPaletteOpen(false); setPaletteQuery(''); setPaletteIndex(0); return; }
        openPalette(event);
      }
      // ⌘B / Ctrl+B 折叠左栏（renderer 侧 keydown，全仓无 globalShortcut）。
      // 输入控件聚焦时不触发，避免与文本框内的按键冲突。
      const tag = event.target?.tagName;
      const editable = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.target?.isContentEditable === true;
      if (!editable && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'b') {
        if (event.repeat) return;
        event.preventDefault();
        setRailCollapsed((value) => !value);
      }
      if (event.key === 'Escape') {
        // S1 P4（Task 3 自评审第 4 条）：命令面板打开时 Esc 只关面板（不管焦点在哪）。
        // 面板已关时，焦点在可编辑元素里（检查器搜索框、面板输入框等）Esc 归输入框：
        // 只 return，不 blur —— blur 会把焦点丢到 body，键盘用户按一次 Esc 就丢失当前位置，
        // 且下一次 Esc 会立刻关掉整栏检查器（把「一次误关」变成「两次且不可逆」，评审 d-0003）。
        if (paletteOpenRef.current) { setPaletteOpen(false); return; }
        if (editable) return;
        setSheetOpen(false);
        setInspectorOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => { setPaletteIndex(0); }, [paletteQuery, paletteOpen]);

  // S1 P4 焦点陷阱：打开时把首焦放进搜索框（autoFocus 仍保留，这里只是不依赖它），
  // 关闭后把焦点还给打开前的元素（⌘K 触发时即「按 ⌘K 之前聚焦的元素」）。
  // 关键：归还目标必须在 `paletteOpen` 变 true 的**同一次事件里**抓取。
  // 面板的 input 带 autoFocus，React 在提交阶段就会把焦点抢走；等到本 effect 运行时
  // document.activeElement 已经是那个 input 自己，记录它等于「关掉后把焦点还给已卸载节点」，
  // 浏览器只能落到 body（实测到的 Esc 后焦点丢失就是这么来的）。
  useEffect(() => {
    if (!paletteOpen) {
      const opener = paletteReturnRef.current;
      paletteReturnRef.current = null;
      if (opener && typeof opener.focus === 'function' && document.contains(opener)) opener.focus();
    }
  }, [paletteOpen]);

  const paletteItems = VIEWS.map((item) => ({
    ...item,
    group: NAV_GROUPS.find((entry) => entry.ids.includes(item.id))?.label || '其他',
    description: VIEW_META[item.id] || ''
  }));
  const openView = (id) => {
    if (!workspace && id !== 'platform') return false;
    setView(id);
    setPaletteOpen(false);
    setPaletteQuery('');
    setSheetOpen(false);
    return true;
  };
  // S1 P4 全局搜索：只读聚合外壳层已有数据（resources / inventory.platforms / documentSummaries），零新增 IPC。
  // 只有在输入了查询词时才追加这三类条目；空查询时面板行为与 P2 完全一致（只列 13 个视图）。
  // 注意顺序：先**全量**构建（语料可达性），再按查询词过滤，最后每类截 6 条。
  // 早期版本把每类 6 条当成「扫描上限」放在构建里，导致 281 条语料只有 18 条可搜到（评审 d-0001）。
  const searchEntries = paletteQuery.trim() && workspace
    ? filterGlobalSearchEntries(
        buildGlobalSearchEntries({ resources, platforms: inventory?.platforms, documents: documentSummaries }),
        paletteQuery
      )
    : [];
  const selectSearchEntry = (entry) => {
    setPaletteOpen(false);
    setPaletteQuery('');
    setSheetOpen(false);
    setView(entry.view);
    if (entry.selection) setInspectorSelection(entry.selection);
    if (entry.kind === 'document') openDocument(entry.path);
    notify({ text: `已跳转到 ${entry.group}「${entry.label}」` });
  };
  // 视图条目在前、搜索条目在后；两类共用同一套 ↑ ↓ / Enter 与 paletteIndex。
  const paletteRows = [
    ...paletteItems.map((item) => ({
      key: `view:${item.id}`,
      group: item.group,
      label: item.label,
      description: item.description,
      disabled: !workspace && item.id !== 'platform',
      select: () => { if (openView(item.id)) notify({ text: `已跳转到「${item.label}」` }); }
    })),
    ...searchEntries.map((entry) => ({
      key: entry.key,
      group: entry.group,
      label: entry.label,
      description: entry.description,
      disabled: false,
      select: () => selectSearchEntry(entry)
    }))
  ];
  const paletteFiltered = paletteRows.filter((item) =>
    `${item.label} ${item.group} ${item.description}`.toLowerCase().includes(paletteQuery.trim().toLowerCase())
  );
  const onPaletteKeyDown = (event) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setPaletteIndex((index) => Math.min(index + 1, Math.max(0, paletteFiltered.length - 1)));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setPaletteIndex((index) => Math.max(0, index - 1));
    } else if (event.key === 'Enter' && paletteFiltered[paletteIndex]) {
      event.preventDefault();
      paletteFiltered[paletteIndex].select();
    }
  };
  // Tab / Shift+Tab 在对话框内循环：role="dialog" aria-modal="true" 之前没有陷阱，焦点会漏到背景。
  const onPaletteTrapKeyDown = (event) => {
    if (event.key !== 'Tab') return;
    const root = paletteRef.current;
    if (!root) return;
    const focusables = [...root.querySelectorAll('input, button:not([disabled]), [href], select, textarea, [tabindex]:not([tabindex="-1"])')];
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !root.contains(active)) { event.preventDefault(); last.focus(); }
    } else if (active === last || !root.contains(active)) { event.preventDefault(); first.focus(); }
  };
  const activeMeta = VIEWS.find((item) => item.id === activeView) || VIEWS[0];

// View composition is registry-driven (P3): panels, sections, enabled/replacement state
// come from module-registry.json; lazy loaders live in panel-loaders.mjs.
const renderView = (active) => <ViewRenderer viewId={active} model={model} />;
return (
    <main
      className="app-shell"
      data-rail={railCollapsed ? 'collapsed' : 'expanded'}
      data-inspector={inspectorOpen ? 'open' : 'collapsed'}
      data-sheet={sheetOpen ? 'open' : 'closed'}
    >
      <aside className="side-nav" id="workspace-side-nav" aria-label="主导航" data-collapsed={railCollapsed ? 'true' : 'false'}>
        <div className="side-nav-head">
          <span className="side-nav-title">工作台</span>
          <button
            type="button"
            className="rail-toggle"
            onClick={() => setRailCollapsed((value) => !value)}
            aria-label={railCollapsed ? '展开导航' : '折叠导航'}
            aria-expanded={!railCollapsed}
            aria-controls="workspace-side-nav"
            title="折叠 / 展开导航（Ctrl B）"
          >
            <Icon name={railCollapsed ? 'chevron-right' : 'chevron-left'} />
          </button>
        </div>
        {NAV_GROUPS.map((group) => (
          <div className="nav-group" key={group.label}>
            <div className="nav-group-label">{group.label}</div>
            {group.ids.map((id) => {
              const item = VIEWS.find((viewItem) => viewItem.id === id);
              if (!item) return null;
              const disabled = !workspace && id !== 'platform';
              return (
                <button
                  key={id}
                  type="button"
                  className={activeView === id ? 'nav-item active' : 'nav-item'}
                  onClick={() => openView(id)}
                  disabled={disabled}
                  aria-current={activeView === id ? 'page' : undefined}
                  title={disabled ? '先选择工作区' : VIEW_META[id]}
                >
                  <Icon name={NAV_ICON(id)} className="nav-item-icon" />
                  <span className="nav-item-label">{item.label}</span>
                </button>
              );
            })}
          </div>
        ))}
        <div className="side-nav-foot"><span className="status-dot" /><span className="side-nav-foot-text">默认只读 · 写入须确认</span></div>
      </aside>

      <header className="topbar">
        <div className="topbar-title">
          <button type="button" className="sheet-trigger" onClick={() => setSheetOpen(true)} aria-label="打开导航">
            <Icon name="menu" />
          </button>
          <h1>架构管理台</h1>
          <span className="eyebrow">ARCHITECTURE MANAGER · {appVersion}</span>
          <p className="subtitle">管理你的多平台 AI 工作区：先盘点、再计划、确认才执行</p>
        </div>
        <div className="topbar-actions">
          {/* S1 P4：aria-label 与可见文本对齐（修掉 Task 2 遗留的 WCAG 2.5.3 缺口），并覆盖「全局搜索」语义。 */}
          <button className="command-trigger" onClick={openPalette} aria-label="搜索 / 跳转（Ctrl K）">
            <span className="command-trigger-glyph"><Icon name="search" /></span>
            <span className="command-trigger-text">搜索 / 跳转</span><kbd>Ctrl K</kbd>
          </button>
          <button className="primary-button" onClick={async () => scan(await api.selectWorkspace())} disabled={busy}>
            {busy ? '扫描中…' : '选择工作区'}
          </button>
          <button className="small-button theme-toggle" onClick={() => { setDark((value) => !value); notify({ text: dark ? '已切换到浅色主题' : '已切换到深色主题' }); }}>
            <Icon name={dark ? 'sun' : 'moon'} />
            <span>{dark ? '亮色' : '暗色'}</span>
          </button>
          <button
            type="button"
            className="small-button inspector-toggle"
            onClick={() => setInspectorOpen((value) => !value)}
            aria-expanded={inspectorOpen}
            aria-controls="workspace-inspector"
            aria-label="检查器开关"
          >
            检查器
          </button>
        </div>
      </header>

      <div className="workspace-area">
        <section className="workspace-bar">
          <span className="status-dot" />
          <span className="workspace-label">当前工作区</span>
          <code>{workspace || '尚未选择'}</code>
          <span className="read-only-badge">默认只读 · 写入须确认</span>
        </section>

        <section className="content" data-active-view={activeView}>
          <div className="view-heading">
            <div>
              <div className="eyebrow">当前视图</div>
              <h2>{activeMeta.label}</h2>
              <p>{VIEW_META[activeMeta.id] || ''}</p>
            </div>
            <button className="small-button" onClick={openPalette}>
              快速跳转
            </button>
          </div>
          <div className="status-region">
            <div className="status-strip" role="status" aria-live="polite">
              <span className="status-strip-label">当前状态</span>
              <span>{message}</span>
            </div>
            <TaskProgress progress={transactionProgress} api={api} workspace={workspace} session={workspaceSession} setMessage={setMessage} />
          </div>
          <div className="view-container" data-view={activeView} aria-busy={busy}>
            {renderView(activeView)}
          </div>
          <PlanPreview planPreview={planPreview} executePlan={executePlan} closePlan={() => { setPlanPreview(null); setPlanPayload(null); }} planWriteKinds={PLAN_WRITE_KINDS} busy={busy} />
        </section>
      </div>

      {/* S1 P2：右栏检查器只建布局位（内容由 P3 填充，本轮不新增任何 registry 条目）。
          收起态用 hidden 移出无障碍树：≥1024px 时它是一条 0 宽的空 complementary 地标。
          S1 P3：内容由 InspectorPanel 填充；它只读外壳层 model 与既有面板上报的选择，不新增任何 IPC 通道。 */}
      <aside
        className="inspector"
        id="workspace-inspector"
        aria-label="检查器"
        data-state={inspectorOpen ? 'open' : 'collapsed'}
        hidden={!inspectorOpen}
      >
        <InspectorPanel
          api={api}
          workspace={workspace}
          selection={inspectorSelection}
          setSelection={setInspectorSelection}
          inventory={inventory}
          resources={resources}
        />
      </aside>

      {/* Sheet（<768px）与检查器 overlay（<1024px）共用的遮罩；≥1024px 恒不显示。 */}
      <div
        className="shell-backdrop"
        role="presentation"
        onMouseDown={() => { setSheetOpen(false); setInspectorOpen(false); }}
      />

      {paletteOpen && (
        <div className="command-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPaletteOpen(false); }}>
          {/* S1 P4：补焦点陷阱（Tab / Shift+Tab 循环、首焦进搜索框、关闭后焦点还给触发元素）。 */}
          <div
            className="command-palette"
            role="dialog"
            aria-modal="true"
            aria-label="搜索 / 跳转"
            ref={paletteRef}
            onKeyDown={onPaletteTrapKeyDown}
          >
            <div className="command-search">
              <Icon name="search" />
              <input
                autoFocus
                value={paletteQuery}
                onChange={(event) => setPaletteQuery(event.target.value)}
                onKeyDown={onPaletteKeyDown}
                placeholder="输入视图名，或搜索平台、资源、文档…"
                aria-label="搜索视图、平台、资源与文档"
              />
              <kbd>Esc</kbd>
            </div>
            <div className="command-list">
              {paletteFiltered.map((item, index) => {
                const previous = paletteFiltered[index - 1];
                const showGroup = !previous || previous.group !== item.group;
                return (
                  <React.Fragment key={item.key}>
                    {showGroup ? <div className="command-group">{item.group}</div> : null}
                    <button
                      className={index === paletteIndex ? 'command-item active' : 'command-item'}
                      onMouseEnter={() => setPaletteIndex(index)}
                      onClick={() => item.select()}
                      disabled={item.disabled}
                    >
                      <span className="command-item-main">{item.label}</span>
                      {item.description ? <span className="command-item-meta">{item.description}</span> : null}
                    </button>
                  </React.Fragment>
                );
              })}
              {paletteFiltered.length === 0 ? (
                <EmptyState
                  compact
                  title="没有匹配的结果"
                  text={workspace ? '换一个关键词，或清空输入只列视图。' : '先选择工作区，才能搜索平台、资源与文档。'}
                />
              ) : null}
            </div>
            <div className="command-foot"><span>↑ ↓ 选择</span><span>Enter 打开</span><span>Esc 关闭</span></div>
          </div>
        </div>
      )}

      {/* S1 P4：toast 区域（补充 status-strip；status-strip 本身原样保留）。 */}
      <ToastRegion toasts={toasts} onDismiss={dismiss} />
    </main>
  );
}
