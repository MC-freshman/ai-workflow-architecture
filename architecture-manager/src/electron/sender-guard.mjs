// V4: one sender guard for every declared IPC channel. It binds to the live main window
// instead of a hard-coded id, strips only the hash route, and returns stable audit codes
// that never contain filesystem paths or document URLs.
function normalize(url) {
  try {
    const parsed = new URL(url);
    parsed.hash = '';
    return parsed.href;
  } catch {
    return null;
  }
}

export function createSenderGuard() {
  let bound = null;
  const bindWindow = (window) => { bound = window || null; };

  function check(event, _channel) {
    const window = bound;
    if (!window) return {ok: false, code: 'MAIN_WINDOW_UNBOUND'};
    if (window.isDestroyed?.()) return {ok: false, code: 'MAIN_WINDOW_DESTROYED'};
    const contents = window.webContents;
    if (!contents || contents.isDestroyed?.()) return {ok: false, code: 'MAIN_WINDOW_DESTROYED'};
    const sender = event?.sender;
    if (!sender || sender.isDestroyed?.()) return {ok: false, code: 'SENDER_DESTROYED'};
    if (sender.id !== contents.id) return {ok: false, code: 'SENDER_MISMATCH'};
    const frame = event?.senderFrame;
    if (!frame || frame.isDestroyed?.()) return {ok: false, code: 'SENDER_FRAME_DESTROYED'};
    if (!sender.mainFrame || frame !== sender.mainFrame) return {ok: false, code: 'SENDER_NOT_MAIN_FRAME'};
    const actual = normalize(frame.url);
    const expected = normalize(contents.getURL?.());
    if (!actual || !expected || !actual.startsWith('file://') || !expected.startsWith('file://')) {
      return {ok: false, code: 'SENDER_URL_MISMATCH'};
    }
    if (actual !== expected) return {ok: false, code: 'SENDER_URL_MISMATCH'};
    return {ok: true};
  }

  return {bindWindow, check};
}
