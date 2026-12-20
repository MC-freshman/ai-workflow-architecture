// S1 P4：本地内联 SVG 图标表（零依赖、零远程资源）。
// 约束：
//   · 24px 网格、1.5px stroke、圆头圆角；全部 path 走 stroke="currentColor" / fill="none"，
//     因此本文件与任何消费方都不得出现裸十六进制 / rgba / hsl（src/renderer 内只有 styles/tokens.css 允许）。
//   · 本文件只是数据，**不得被 panel-loaders.mjs 注册**（它不是面板，不参与任何 registry / 计数契约）。
//   · 渲染由 ./Icon.jsx 负责；本文件保持纯数据（无 JSX、无 React 导入），
//     以便在 Node 测试里直接 import 做结构断言。

// 圆（cx, cy, r）的 path 写法：两段半圆弧，避免依赖 <circle>（统一走 stroke 样式）。
const circle = (cx, cy, r) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${r * 2} 0a${r} ${r} 0 1 0 ${-r * 2} 0`;

/**
 * 图标表：name -> path d 数组（全部以 24×24 viewBox 绘制）。
 * 新增图标只在这里加一行；不要在组件里内联 path。
 */
export const ICONS = {
  /* ── 主导航 13 视图（对应原 NAV_ICONS 的 Unicode 字形）── */
  dashboard: ['M4 4h7v7H4z', 'M13 4h7v7h-7z', 'M4 13h7v7H4z', 'M13 13h7v7h-7z'],
  resources: [
    'M4 7c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z',
    'M4 7v5c0 1.7 3.6 3 8 3s8-1.3 8-3V7',
    'M4 12v5c0 1.7 3.6 3 8 3s8-1.3 8-3v-5'
  ],
  intake: ['M12 3v12', 'M7 10l5 5 5-5', 'M4 20h16'],
  platform: ['M4 4h16v16H4z', 'M4 10h16', 'M10 10v10'],
  runs: ['M8 5l11 7-11 7z'],
  composition: [circle(7, 7, 3), circle(17, 17, 3), 'M10 7h3a4 4 0 0 1 4 4v3'],
  governance: ['M12 3l8 3v6c0 4.5-3.2 8.2-8 9-4.8-.8-8-4.5-8-9V6z'],
  documents: ['M6 3h8l5 5v13H6z', 'M14 3v5h5'],
  audit: ['M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z', circle(12, 12, 3)],
  inbox: ['M4 13l2-8h12l2 8v6H4z', 'M4 13h5l1 3h4l1-3h5'],
  software: ['M12 3l8 4.5v9L12 21l-8-4.5v-9z', 'M4 7.5l8 4.5 8-4.5', 'M12 12v9'],
  git: [circle(7, 5, 2), circle(7, 19, 2), circle(17, 5, 2), 'M7 7v10', 'M17 7v1a5 5 0 0 1-5 5H7'],
  safety: ['M6 11h12v9H6z', 'M9 11V8a3 3 0 0 1 6 0v3'],
  /** 未知视图 id 的兜底图标（对应原 NAV_ICON_FALLBACK）。 */
  fallback: ['M7 7h10v10H7z'],

  /* ── 壳层控件（替换 ⌕ / ☰ / » / « / ☀ / ☾）── */
  search: [circle(11, 11, 7), 'M20 20l-4.5-4.5'],
  menu: ['M4 6h16', 'M4 12h16', 'M4 18h16'],
  'chevron-left': ['M15 5l-7 7 7 7'],
  'chevron-right': ['M9 5l7 7-7 7'],
  sun: [
    circle(12, 12, 4),
    'M12 2v2', 'M12 20v2', 'M2 12h2', 'M20 12h2',
    'M4.9 4.9l1.4 1.4', 'M17.7 17.7l1.4 1.4', 'M4.9 19.1l1.4-1.4', 'M17.7 6.3l1.4-1.4'
  ],
  moon: ['M20 14.5A8 8 0 0 1 9.5 4a7 7 0 1 0 10.5 10.5z'],

  /* ── 检查器四页签（替换 ▤ / ◆ / ▣ / ◉）── */
  details: ['M4 6h16', 'M4 12h16', 'M4 18h10'],
  gates: ['M12 3l8 3v6c0 4.5-3.2 8.2-8 9-4.8-.8-8-4.5-8-9V6z', 'M9 12l2.2 2.2L15.5 10'],
  artifacts: ['M4 7h16v4H4z', 'M5 11v9h14v-9', 'M10 15h4'],

  /* ── 空态与状态字形（替换 ◇ / ✓ / ✗ / × / →）── */
  terminal: ['M5 7l5 5-5 5', 'M12 17h7'],
  check: ['M5 12.5l4.5 4.5L19 7.5'],
  cross: ['M6 6l12 12', 'M18 6L6 18'],
  'arrow-right': ['M4 12h15', 'M13 6l6 6-6 6']
};

export const ICON_NAMES = Object.freeze(Object.keys(ICONS));

/** 主导航 id -> 图标名。视图 id 由 src/app/module-registry.json 驱动，未知 id 用 fallback。 */
export const NAV_ICON_NAMES = Object.freeze({
  dashboard: 'dashboard',
  resources: 'resources',
  intake: 'intake',
  platform: 'platform',
  runs: 'runs',
  composition: 'composition',
  governance: 'governance',
  documents: 'documents',
  audit: 'audit',
  inbox: 'inbox',
  software: 'software',
  git: 'git',
  safety: 'safety'
});

export const NAV_ICON_FALLBACK = 'fallback';

/**
 * 语义状态字形的可访问文本：把原来直接写进 textContent 的 ✓ / ✗ / × / → 换成
 * aria-hidden 图标后，必须由调用方补一个视觉隐藏的文本，否则读屏会丢掉「已满足 / 未满足」这类信息。
 * 这里只给词，不给组件——调用方用 <span className="visually-hidden"> 包住即可。
 */
export const STATUS_GLYPH_TEXT = Object.freeze({
  check: '已满足',
  cross: '未满足',
  'arrow-right': '下一步'
});

/** 解析图标名：未注册时回落到 fallback，不抛错（导航项由注册表驱动，可能出现未知 id）。 */
export function resolveIconName(name) {
  return Object.prototype.hasOwnProperty.call(ICONS, name) ? name : NAV_ICON_FALLBACK;
}
