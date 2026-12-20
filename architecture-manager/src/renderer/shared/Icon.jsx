// S1 P4：内联 SVG 图标组件（消费 ./icons.mjs 的纯数据表）。
// 约束：
//   · 每个图标节点都带 aria-hidden="true" + focusable="false"：纯装饰语义，
//     伪元素时代「▦ 仪表盘」进可访问名的问题由这里终结。
//   · 图标节点内**不含任何文本节点**（没有 <title> / <text>），
//     所以 test/electron-smoke.test.mjs:69 与 scripts/accessibility/audit-electron.mjs:48
//     按 `.nav-item` 的 textContent 精确匹配视图名的断言保持成立。
//   · 颜色一律 currentColor（由外层 CSS 的 var(--*) 决定），本文件不得出现裸颜色字面量。
import React from 'react';
import { ICONS, resolveIconName } from './icons.mjs';

/**
 * @param {{name: string, size?: number, className?: string, strokeWidth?: number}} props
 */
export function Icon({ name, size = 16, className, strokeWidth = 1.5 }) {
  const paths = ICONS[resolveIconName(name)];
  return (
    <svg
      className={className ? `icon ${className}` : 'icon'}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {paths.map((d) => <path key={d} d={d} />)}
    </svg>
  );
}
