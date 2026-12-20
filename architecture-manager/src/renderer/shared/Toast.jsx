// S1 P4：轻量 toast 组件（补充 status-strip，零新增 IPC）。
// 约束：
//   · 只在 WorkspaceScreen 壳层挂一个 <ToastRegion>；不改动 `.status-strip` 的 DOM 与语义，
//     任何断言 status-strip 的测试保持绿。
//   · 颜色全部走 var(--*)，本文件不得出现裸十六进制 / rgba / hsl。
//   · 关闭按钮是真实 <button>，键盘可达；图标 aria-hidden。
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Icon } from './Icon.jsx';
import { appendToast, createToast, dismissToast } from './toast.mjs';

/**
 * toast 状态 hook：返回 { toasts, notify, dismiss }。
 * notify 身份稳定（useCallback 空依赖），可以直接透传给子组件而不会触发 effect 反复重跑。
 * 定时器与 id 在 state updater **之外**排定：updater 必须是纯函数（评审 d-0004）。
 */
export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const timers = useRef(new Map());

  const dismiss = useCallback((id) => {
    const timer = timers.current.get(id);
    if (timer) { clearTimeout(timer); timers.current.delete(id); }
    setToasts((list) => dismissToast(list, id));
  }, []);

  const notify = useCallback((input) => {
    const toast = createToast(input);
    if (!toast) return;
    setToasts((list) => appendToast(list, toast));
    if (toast.duration > 0) {
      const timer = setTimeout(() => {
        timers.current.delete(toast.id);
        setToasts((current) => dismissToast(current, toast.id));
      }, toast.duration);
      timers.current.set(toast.id, timer);
    }
  }, []);

  useEffect(() => {
    const pending = timers.current;
    return () => { for (const timer of pending.values()) clearTimeout(timer); pending.clear(); };
  }, []);

  return { toasts, notify, dismiss };
}

/**
 * toast 渲染区。role="status" + aria-live="polite"：与 status-strip 同语义层级，
 * 但内容是「刚刚发生的一次性回执」，自动消失。
 *
 * **容器必须常驻**：ARIA live region 只有在「容器先存在、内容后变化」时才可靠播报；
 * 容器与内容在同一次 commit 里插入时，VoiceOver / NVDA 经常整条漏读（评审 d-0005）。
 * 空容器有 pointer-events:none，不会挡住点击。
 */
export function ToastRegion({ toasts, onDismiss }) {
  const rows = Array.isArray(toasts) ? toasts : [];
  return (
    <div className="toast-region" role="status" aria-live="polite">
      {rows.length === 0 ? null : rows.map((toast) => (
        <div className={toast.tone === 'info' ? 'toast' : `toast ${toast.tone}`} key={toast.id}>
          <Icon name={toast.tone === 'good' ? 'check' : toast.tone === 'bad' ? 'cross' : 'terminal'} size={14} className="toast-icon" />
          <span className="toast-text">{toast.text}</span>
          <button type="button" className="toast-close" onClick={() => onDismiss(toast.id)} aria-label="关闭提示">
            <Icon name="cross" size={12} />
          </button>
        </div>
      ))}
    </div>
  );
}
