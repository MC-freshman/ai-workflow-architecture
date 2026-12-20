import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {viewStateProps} from '../src/renderer/shared/view-state.mjs';

test('view state semantics are consistent for loading, empty and error', () => {
  assert.deepEqual(viewStateProps({kind: 'loading', title: '载入中', detail: 'x'}), {
    className: 'module-empty-state view-state view-state-loading panel-loading',
    role: 'status', ariaLive: 'polite', title: '载入中', detail: 'x'
  });
  assert.equal(viewStateProps({kind: 'empty', title: '空'}).role, 'note');
  assert.equal(viewStateProps({kind: 'detached', title: '已拆卸'}).role, 'note');
  assert.equal(viewStateProps({kind: 'error', title: '失败'}).role, 'alert');
  assert.equal(viewStateProps({kind: 'error', title: '失败'}).ariaLive, 'assertive');
  assert.throws(() => viewStateProps({kind: 'unknown', title: 'x'}), /UNKNOWN_VIEW_STATE/);
});

test('all 13 registry views share complete heading and panel metadata', () => {
  const views = JSON.parse(readFileSync(join(process.cwd(), 'src/app/view-definitions.json'), 'utf8')).views;
  const registry = JSON.parse(readFileSync(join(process.cwd(), 'src/app/module-registry.json'), 'utf8'));
  const panelIds = new Set(registry.modules.filter((row) => row.kind === 'panel').map((row) => row.id));
  assert.equal(views.length, 13);
  assert.equal(new Set(views.map((row) => row.id)).size, 13);
  for (const view of views) {
    assert.ok(view.label && view.description && view.group, view.id);
    const sections = view.sections || [{panels: view.panels}];
    assert.ok(sections.length > 0, view.id);
    for (const section of sections) {
      assert.ok(Array.isArray(section.panels) && section.panels.length > 0, view.id);
      for (const panel of section.panels) assert.ok(panelIds.has(panel), `${view.id}/${panel}`);
    }
  }
});
