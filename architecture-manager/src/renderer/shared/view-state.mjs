const KINDS = new Set(['loading', 'empty', 'detached', 'error']);

/** Shared semantic contract for registry-driven view states. */
export function viewStateProps({kind, title, detail = ''}) {
  if (!KINDS.has(kind)) throw new Error(`UNKNOWN_VIEW_STATE: ${kind}`);
  const error = kind === 'error';
  return {
    className: `module-empty-state view-state view-state-${kind}${kind === 'loading' ? ' panel-loading' : ''}`,
    role: error ? 'alert' : kind === 'loading' ? 'status' : 'note',
    ariaLive: error ? 'assertive' : 'polite',
    title: String(title || (error ? '模块加载失败' : kind === 'loading' ? '模块载入中…' : '暂无内容')),
    detail: String(detail || '')
  };
}
