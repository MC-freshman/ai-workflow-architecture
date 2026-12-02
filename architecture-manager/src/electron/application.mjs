import { app, BrowserWindow, session } from 'electron';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { taskLifecycle } from '../core/task-lifecycle.mjs';
import { loadRuntimeComposition } from '../app/composition-root.mjs';
import { productionAdapters } from '../app/production-adapters.mjs';
import { cancelAllOnboardingJobs } from '../core/onboarding-jobs.mjs';
import { cancelAllOnboardingChecks } from '../domains/onboarding/onboarding-state.mjs';
import { cancelAllDomainTasks } from '../infrastructure/tasks.mjs';
import { registerOperations } from './register-operations.mjs';
import { workspacePreferences } from './workspace-preferences.mjs';
import { secureSession } from './security-policy.mjs';
import { createSenderGuard } from './sender-guard.mjs';
import { createApplicationWindow } from './window.mjs';

function readMcpCatalog(sourceRoot) {
  try {
    const pointer = JSON.parse(readFileSync(join(sourceRoot, '..', '..', 'software', 'architecture-manager-mcp', 'current.json'), 'utf8'));
    return pointer.version ? { 'architecture-manager-mcp': pointer.version } : {};
  } catch {
    return {};
  }
}

export function startApplication() {
  const sourceRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
  const lifecycle = taskLifecycle(() => {
    cancelAllOnboardingJobs(); cancelAllOnboardingChecks(); cancelAllDomainTasks();
  });
  let quitReady = false;
  let composition = null;
  const safeQuit = async () => { await lifecycle.close(); await composition?.dispose(); quitReady = true; app.quit(); };
  const onClose = event => {
    if (!quitReady && lifecycle.pending) { event.preventDefault(); void safeQuit(); }
  };
  const senderGuard = createSenderGuard();
  const createWindow = () => {
    const window = createApplicationWindow({BrowserWindow, sourceRoot, onClose});
    senderGuard.bindWindow(window);
    return window;
  };
  app.whenReady().then(async () => {
    const preferences = workspacePreferences(app.getPath('userData'));
    secureSession(session.defaultSession);
    composition = loadRuntimeComposition({sourceRoot, adapters: productionAdapters});
    await composition.activate();
    createWindow();
    const traceRoot = process.env.ARCHITECTURE_MANAGER_TRACE_ROOT
      || (app.isPackaged
        ? join(app.getPath('userData'), 'runtime', 'traces')
        : join(sourceRoot, '..', 'runtime', 'traces'));
    registerOperations({lifecycle, preferences: preferences.read, rememberWorkspace: preferences.remember,
      defaultWorkspace: process.env.ARCHITECTURE_MANAGER_WORKSPACE || null,
      traceRoot,
      serverCatalog: readMcpCatalog(sourceRoot),
      senderGuard, onGuardFailure: ({channel, code}) => console.warn('[IPC_SENDER_REJECTED]', code, channel)});
    app.on('activate', () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
  });
  app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
  app.on('before-quit', onClose);
}
