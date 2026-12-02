// V4 real-window harness. Run with Electron (not Node). Two real BrowserWindows load the
// generated production preload and invoke the real IPC channel behind the shared guard.
import { app, BrowserWindow, ipcMain } from 'electron';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSenderGuard } from '../src/electron/sender-guard.mjs';
import { operationRegistrar } from '../src/electron/operation-registry.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const evidence = {ok: false};

async function makeWindow(file, preload) {
  const window = new BrowserWindow({
    show: false,
    width: 900,
    height: 600,
    webPreferences: {preload, contextIsolation: true, nodeIntegration: false, sandbox: true}
  });
  const loaded = new Promise((resolve, reject) => {
    window.webContents.once('did-finish-load', resolve);
    window.webContents.once('did-fail-load', (_event, code, description) => reject(new Error('LOAD_FAILED:' + code + ':' + description)));
  });
  await window.loadFile(file);
  await loaded;
  return window;
}

async function invokeVersion(window) {
  return window.webContents.executeJavaScript(
    `window.architectureManager.getAppVersion().then(value => ({ok:true,value})).catch(error => ({ok:false,error:String(error && error.message || error)}))`,
    true
  );
}

async function main() {
  await app.whenReady();
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-v4-window-'));
  const entry = path.join(tempRoot, 'index.html');
  fs.writeFileSync(entry, '<!doctype html><html><body><div id="root">v4</div></body></html>');
  const preload = path.join(ROOT, 'src', 'preload.cjs');
  const guard = createSenderGuard();
  const audit = [];
  let handlerCalls = 0;
  const register = operationRegistrar(ipcMain, {
    guard,
    onGuardFailure: (record) => audit.push(record)
  });
  register('ui:version', () => {
    handlerCalls += 1;
    return {version: 'v4-window-harness'};
  });

  const mainWindow = await makeWindow(entry, preload);
  guard.bindWindow(mainWindow);
  const legitimate = await invokeVersion(mainWindow);
  evidence.mainAllowed = legitimate.ok === true && legitimate.value?.version === 'v4-window-harness';

  const secondWindow = await makeWindow(entry, preload);
  const second = await invokeVersion(secondWindow);
  evidence.secondWindowRejected = second.ok ? 'ALLOWED:' + JSON.stringify(second.value) : (second.error.includes('IPC_SENDER_REJECTED') ? 'IPC_SENDER_REJECTED' : second.error);
  evidence.handlerCalls = handlerCalls;

  const capturedSender = secondWindow.webContents;
  const capturedFrame = secondWindow.webContents.mainFrame;
  secondWindow.destroy();
  await sleep(500);
  evidence.destroyedSenderIsDestroyed = capturedSender.isDestroyed();
  evidence.senderDestroyedCode = guard.check({sender: capturedSender, senderFrame: capturedFrame}, 'ui:version').code;

  await mainWindow.webContents.executeJavaScript(
    `new Promise((resolve) => { const frame = document.createElement('iframe'); frame.id = 'v4-child'; frame.srcdoc = '<p>child</p>'; frame.onload = () => resolve(true); document.body.appendChild(frame); setTimeout(() => resolve(true), 1500); })`,
    true
  );
  await sleep(500);
  const childFrame = mainWindow.webContents.mainFrame.frames.find((frame) => frame !== mainWindow.webContents.mainFrame);
  evidence.childFramePresent = Boolean(childFrame);
  if (childFrame) {
    await mainWindow.webContents.executeJavaScript(`document.getElementById('v4-child')?.remove()`, true);
    await sleep(800);
    evidence.childFrameDestroyed = childFrame.isDestroyed();
    evidence.destroyedChildFrameCode = guard.check({sender: mainWindow.webContents, senderFrame: childFrame}, 'ui:version').code;
  }

  evidence.audit = audit;
  evidence.auditStable = !JSON.stringify(audit).includes(tempRoot) && !JSON.stringify(audit).includes('file://') && !JSON.stringify(audit).includes('E:/');
  evidence.ok = evidence.mainAllowed === true &&
    evidence.secondWindowRejected === 'IPC_SENDER_REJECTED' &&
    evidence.handlerCalls === 1 &&
    evidence.senderDestroyedCode === 'SENDER_DESTROYED' &&
    evidence.childFrameDestroyed === true &&
    evidence.destroyedChildFrameCode === 'SENDER_FRAME_DESTROYED' &&
    evidence.auditStable === true;

  mainWindow.destroy();
  try { fs.rmSync(tempRoot, {recursive: true, force: true}); } catch { /* Electron may still hold the renderer file briefly. */ }
}

main().then(() => {
  process.stdout.write('V4_EVIDENCE=' + JSON.stringify(evidence) + '\n');
  app.exit(evidence.ok ? 0 : 1);
}).catch((error) => {
  process.stdout.write('V4_EVIDENCE=' + JSON.stringify({...evidence, ok: false, error: String(error && error.stack || error).slice(0, 1000)}) + '\n');
  app.exit(1);
});
