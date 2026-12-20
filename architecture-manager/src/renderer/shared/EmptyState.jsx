// S1 P4：统一空状态（Codex 口径：terminal glyph + 30px headline + 15px muted 副标题）。
// 覆盖：命令面板空结果、全局搜索空结果、检查器未选中，以及各面板的「选择工作区后显示…」类空态。
// 约束：
//   · 颜色全部走 var(--*)（样式在 styles/components.css 的 .empty-state 段），本文件不得出现裸颜色字面量。
//   · glyph 是 aria-hidden 图标；标题与副标题是真实文本，读屏可读。
//   · 不改动 view-state.mjs 的 className 契约（`module-empty-state view-state view-state-*`），
//     也不改动 `.module-empty-state-title`（test/electron-smoke.test.mjs:74 依赖它）。
import React from 'react';
import { Icon } from './Icon.jsx';

/**
 * @param {{title: string, text?: string, glyph?: string, className?: string, compact?: boolean}} props
 *   compact：面板内的窄空态（标题降到 20px），仍用同一套类名与同一 glyph。
 */
export function EmptyState({ title, text, glyph = 'terminal', className, compact = false }) {
  const classes = ['empty-state'];
  if (compact) classes.push('compact');
  if (className) classes.push(className);
  return (
    <div className={classes.join(' ')}>
      <Icon name={glyph} size={compact ? 20 : 28} className="empty-state-glyph" />
      <div className="empty-state-title">{title}</div>
      {text ? <div className="empty-state-text">{text}</div> : null}
    </div>
  );
}
