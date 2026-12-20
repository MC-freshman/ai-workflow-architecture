// S1 P4：轻量 toast 队列的纯逻辑（无 DOM、无 React、无 IPC）。
// 定位：**补充** status-strip（`.status-strip[role=status][aria-live=polite]` 原样保留，
// 任何断言它的测试不受影响），不是替代它——status-strip 继续承载「当前状态」这一条常驻读数，
// toast 只承载「刚刚发生的一次性动作回执」（跳转、主题切换等），几秒后自动消失。
// 零新增 IPC：调用方只传字符串，不触发任何通道。
// 注意：本文件不得出现裸颜色字面量（src/renderer 下除 styles/tokens.css 外禁止十六进制 / rgba / hsl）。

export const TOAST_TONES = Object.freeze(['info', 'good', 'warn', 'bad']);

/** 同时可见的 toast 上限；超出时丢弃最旧的一条。 */
export const TOAST_LIMIT = 4;

/** 默认停留时长（毫秒）。0 表示不自动消失，只能手动关闭。 */
export const TOAST_DURATION = 4200;

let sequence = 0;

/**
 * 构造一条 toast。
 * @param {{text: string, tone?: string, duration?: number}} input
 */
export function createToast({ text, tone = 'info', duration = TOAST_DURATION } = {}) {
  const value = String(text || '').trim();
  if (!value) return null;
  sequence += 1;
  return {
    id: `toast-${sequence}`,
    text: value,
    tone: TOAST_TONES.includes(tone) ? tone : 'info',
    duration: Number.isFinite(duration) && duration >= 0 ? duration : TOAST_DURATION
  };
}

/** 追加一条**已构造**的 toast；返回新数组（不可变更新，便于 React 状态）。
 *  与 pushToast 分开是刻意的：id 与时长必须在 state updater 之外先算好，
 *  否则 updater 被重复调用（StrictMode 双调用 / 并发重放）会为同一逻辑动作排出两个定时器、
 *  并让 postToast 里的 ref 只保留最后一个（定时器泄漏，评审 d-0004）。 */
export function appendToast(list, toast) {
  if (!toast) return list;
  const next = [...list, toast];
  return next.length > TOAST_LIMIT ? next.slice(next.length - TOAST_LIMIT) : next;
}

/** 追加一条 toast（入参是描述而非已构造对象）；保留给无副作用调用方使用。 */
export function pushToast(list, input) {
  return appendToast(list, createToast(input));
}

/** 按 id 移除一条 toast；id 不存在时原样返回。 */
export function dismissToast(list, id) {
  return list.some((toast) => toast.id === id) ? list.filter((toast) => toast.id !== id) : list;
}
