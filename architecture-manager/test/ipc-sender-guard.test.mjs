// V4 sender binding: all IPC channels share one guard that fails closed before dispatch.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { createSenderGuard } from '../src/electron/sender-guard.mjs';
import { operationRegistrar } from '../src/electron/operation-registry.mjs';

function mainWindow({destroyed = false, url = 'file:///E:/app/dist/index.html'} = {}) {
  const mainFrame = {url};
  const contents = {
    id: 7,
    mainFrame,
    getURL: () => url,
    isDestroyed: () => destroyed
  };
  const window = {isDestroyed: () => destroyed, webContents: contents};
  return {window, contents, mainFrame};
}

function eventFor(contents, frame, overrides = {}) {
  return {
    sender: {id: contents.id, mainFrame: contents.mainFrame, isDestroyed: () => false, ...overrides.sender},
    senderFrame: frame,
    ...overrides.event
  };
}

test('sender guard accepts only the bound main window and exact application URL', () => {
  const guard = createSenderGuard();
  const {window, contents, mainFrame} = mainWindow();
  guard.bindWindow(window);
  assert.deepEqual(guard.check(eventFor(contents, mainFrame, {event: {channel: 'ui:version'}}), 'ui:version'), {ok: true});
  mainFrame.url = 'file:///E:/app/dist/index.html#resources';
  assert.deepEqual(guard.check(eventFor(contents, mainFrame), 'ui:version'), {ok: true}, 'hash route stays inside the app document');
});

test('forged sender, second window, wrong origin, non-main frame and destroyed frame fail closed', () => {
  const guard = createSenderGuard();
  const {window, contents, mainFrame} = mainWindow();
  guard.bindWindow(window);
  const evilFrame = {url: 'https://evil.example/index.html'};
  const siblingFrame = {url: 'file:///E:/app/dist/other.html'};
  const cases = [
    ['SENDER_MISMATCH', eventFor(contents, mainFrame, {sender: {id: 8}})],
    ['SENDER_MISMATCH', eventFor({...contents, id: 9}, {...mainFrame}, {sender: {id: 9}})],
    ['SENDER_URL_MISMATCH', eventFor(contents, evilFrame, {sender: {mainFrame: evilFrame}})],
    ['SENDER_URL_MISMATCH', eventFor(contents, siblingFrame, {sender: {mainFrame: siblingFrame}})],
    ['SENDER_NOT_MAIN_FRAME', eventFor(contents, {...mainFrame}, {sender: {mainFrame: {url: mainFrame.url}}})],
    ['SENDER_FRAME_DESTROYED', eventFor(contents, {url: mainFrame.url, isDestroyed: () => true})]
  ];
  for (const [code, event] of cases) assert.equal(guard.check(event, 'document:read').code, code);
  const destroyed = mainWindow({destroyed: true});
  guard.bindWindow(destroyed.window);
  assert.equal(guard.check(eventFor(destroyed.contents, destroyed.mainFrame), 'document:read').code, 'MAIN_WINDOW_DESTROYED');
  guard.bindWindow(null);
  assert.equal(guard.check(eventFor(contents, mainFrame), 'document:read').code, 'MAIN_WINDOW_UNBOUND');
});

test('registrar rejects before handler and audits only a stable code and channel', () => {
  const audit = [];
  const registrations = new Map();
  const register = operationRegistrar({handle: (channel, handler) => registrations.set(channel, handler)}, {
    guard: () => ({ok: false, code: 'SENDER_MISMATCH'}),
    onGuardFailure: (record) => audit.push(record)
  });
  let handlerCalls = 0;
  register('ui:version', () => { handlerCalls += 1; });
  assert.throws(() => registrations.get('ui:version')({sender: {id: 1}}, []), /IPC_SENDER_REJECTED/);
  assert.equal(handlerCalls, 0);
  assert.deepEqual(audit, [{channel: 'ui:version', code: 'SENDER_MISMATCH'}]);
  assert.ok(!JSON.stringify(audit).includes('E:/') && !JSON.stringify(audit).includes('file://'));
});

test('registrar accepts the sender guard object used by the live router', async () => {
  const guard = createSenderGuard();
  const {window, contents, mainFrame} = mainWindow();
  guard.bindWindow(window);
  const registrations = new Map();
  const register = operationRegistrar({handle: (channel, handler) => registrations.set(channel, handler)}, {guard, onGuardFailure: () => {}});
  register('ui:version', () => 'legitimate');
  assert.equal(await registrations.get('ui:version')(eventFor(contents, mainFrame), []), 'legitimate');
  assert.throws(() => registrations.get('ui:version')(eventFor(contents, mainFrame, {sender: {id: 8}}), []), /IPC_SENDER_REJECTED/);
});

test('every declared channel is registered behind the one common guard wrapper', async () => {
  const { readFileSync } = await import('node:fs');
  const declarations = JSON.parse(readFileSync('src/core/operations.json', 'utf8'));
  const channels = Object.values(declarations.operations).map((operation) => operation.channel);
  assert.ok(channels.length > 0);
  const registrations = new Map();
  const register = operationRegistrar({handle: (channel, handler) => registrations.set(channel, handler)}, {
    guard: (event) => ({ok: event.sender?.id === 7}),
    onGuardFailure: () => {}
  });
  for (const channel of channels) register(channel, () => 'legitimate');
  assert.equal(registrations.size, channels.length);
  for (const channel of [channels[0], channels[Math.floor(channels.length / 2)], channels[channels.length - 1]]) {
    assert.equal(await registrations.get(channel)({sender: {id: 7}}, []), 'legitimate');
    assert.throws(() => registrations.get(channel)({sender: {id: 8}}, []), /IPC_SENDER_REJECTED/);
  }
});
