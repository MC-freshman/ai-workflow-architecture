"""Map 45. Only synthetic homes, registry files and vaults in an isolated workspace."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE / 'tool/harness-adapters'))
import projector as adapter


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_bytes())


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}


class ShellTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='适配器 test ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'home'
        self.base = self.root / 'repo'
        self.home.mkdir()
        self.base.mkdir()
        self.package = self.base / 'tool/harness-adapters'
        for name in ('tool/harness-adapters', 'tool/wf-kernel', 'config'):
            shutil.copytree(SOURCE / name, self.base / name, ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('agent', 'software'):
            (self.base / name).mkdir()
        shutil.copyfile(SOURCE / 'AGENTS.md', self.base / 'AGENTS.md')
        for context in (
            patch.dict(os.environ, AI_ROOT=str(self.base), USERPROFILE=str(self.home), HOME=str(self.home)),
            patch.object(Path, 'home', return_value=self.home),
            patch.multiple(adapter, BASE=self.base, ADAPTER_DIR=self.package,
                           MANIFEST_PATH=self.package / 'manifest.json', SUMS_PATH=self.package / 'SHA256SUMS',
                           SOURCE_DIR=self.package / 'source', HOSTS_DIR=self.package / 'hosts'),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.guard = patch.object(adapter, '_guard_writes')
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.shell = 'codex'

    def upgrade_source(self):
        source = self.package / 'source/entry-rules.md'
        save(source, source.read_bytes() + '测试用新规则。\n'.encode())
        lines = []
        for name in sorted(snapshot(self.package)):
            if name != 'SHA256SUMS':
                lines.append(hashlib.sha256((self.package / name).read_bytes()).hexdigest() + '  ' + name)
        save(self.package / 'SHA256SUMS', ('\n'.join(lines) + '\n').encode())

    def install(self, plan=None, rollback=False, tamper=False, shadows=False, payload=None):
        plan = None if rollback else plan or adapter.plan(self.shell)
        hashes = {} if rollback else plan['to']
        args = argparse.Namespace(shell=self.shell, rollback=rollback, overwrite_tamper=tamper,
                                  retire_shadows=shadows, source=hashes.get('sourceSha256'),
                                  renderer=hashes.get('rendererSha256'))
        with patch.object(sys, 'stdin', io.StringIO(json.dumps(plan) if payload is None else payload)):
            return adapter._install(args)

    def test_full_seven_shells_and_absence_rules(self):
        self.guard.stop()
        self.assertFalse(adapter.validate()['ok'])
        control = adapter.render('architecture-manager')
        for item in control['artifacts']:
            self.assertNotIn('dispatch --mode', item['content'])
            save(self.base / control['target']['path'] / item['path'], item['content'].encode())
        for self.shell in ['workbuddy', 'codebuddy', 'trae', 'codex', 'zcode', 'antigravity']:
            before = snapshot(self.root)
            view = adapter.plan(self.shell)
            self.assertEqual(view, adapter.plan(self.shell))
            self.assertEqual(snapshot(self.root), before)
            self.assertEqual(view['from']['status'], 'absent')
            self.assertFalse(self.install(view)['receipt']['rollbackAvailable'])
        self.assertTrue(adapter.validate()['ok'])  # uninstalled external homes do not count
        for self.shell in ['qoder', 'qoder-cn']:
            self.install()
        doc = adapter.validate()
        self.assertTrue(doc['ok'])
        self.assertTrue(all(r['status'] == 'in-sync' for r in doc['rows']))
        self.assertEqual(set(doc['descriptors']), set(adapter.SHELL_ORDER + ['architecture-manager']))
        self.assertEqual(len(adapter.SHELL_ORDER), 8)
        self.assertTrue(all(set(r) == adapter.RECEIPT_KEYS for r in doc['receipts'].values()))
        self.assertTrue(doc['budget']['pass'])
        self.assertEqual(adapter.render('qoder-cn')['sourceSha256'], control['sourceSha256'])

    def test_bridge_reports_drift_and_preserves_the_approved_diff(self):
        for name in ('tool/environment-bridge', 'tool/environment-renderer'):
            shutil.copytree(SOURCE / name, self.base / name, ignore=shutil.ignore_patterns('__pycache__'))

        def call(*args, preview=None):
            cmd = [sys.executable, '-B', 'tool/environment-bridge/bridge.py', *args]
            result = subprocess.run(cmd, input=json.dumps(preview) if preview is not None else '',
                                    cwd=self.base, capture_output=True, encoding='utf-8', timeout=25)
            doc = json.loads(result.stdout)
            self.assertEqual(doc['schema'], 'ai-bridge-result/v1')
            self.assertEqual(result.returncode, 0 if doc['ok'] else 2)
            return doc

        def check():
            return call('upgrade-check', '--shell', self.shell)

        self.install()
        self.assertNotIn('humanSummary', check())
        self.upgrade_source()
        stale = check()
        self.assertTrue(stale['ok'])
        self.assertEqual(len(stale['humanSummary'].splitlines()), 1)
        self.assertLessEqual(len(stale['humanSummary']), 80)
        self.assertEqual(stale['humanSummary'].count('bridge.py upgrade-check --shell codex'), 1)
        self.assertEqual(stale['machine']['from']['status'], 'stale-upstream')
        item = self.base / adapter.render(self.shell)['target']['path'] / 'wf/SKILL.md'
        save(item, item.read_bytes() + b'local edit')
        before = snapshot(self.root)
        refusal = check()
        self.assertFalse(refusal['ok'])
        self.assertEqual(refusal['machine']['error']['code'], 'VERSION_CONFLICT')
        self.assertNotIn('reason', refusal['machine']['error'])
        self.assertEqual(len(refusal['humanSummary'].splitlines()), 4)
        self.assertIn('默认停', refusal['humanSummary'])
        self.assertTrue(refusal['machine']['diff'])
        target = refusal['machine']['to']
        args = ['upgrade-apply', '--shell', self.shell, '--source', target['sourceSha256'],
                '--renderer', target['rendererSha256']]
        self.assertFalse(call(*args, preview=refusal)['ok'])
        wrong = json.loads(json.dumps(refusal))
        wrong['machine']['error']['code'] = 'INVALID_REQUEST'
        self.assertFalse(call(*args, '--overwrite-tamper', preview=wrong)['ok'])
        self.assertEqual(before, snapshot(self.root))
        save(item, item.read_bytes() + b'new edit')
        before = snapshot(self.root)
        self.assertFalse(call(*args, '--overwrite-tamper', preview=refusal)['ok'])
        self.assertEqual(before, snapshot(self.root))
        refreshed = check()
        self.assertTrue(call(*args, '--overwrite-tamper', preview=refreshed)['ok'])
        self.assertEqual(check()['machine']['from']['status'], 'in-sync')

        policy = self.base / 'test-policy.json'
        save(policy, {'writeRoots': ['codex/runtime/tmp'], 'readOnlyEnvironments': ['share']})
        self.assertTrue(call('guard', '--policy', str(policy), '--path', 'codex/runtime/tmp/ok')['ok'])
        denied = call('guard', '--policy', str(policy), '--path', 'share/denied')
        self.assertFalse(denied['ok'])
        self.assertEqual(denied['machine']['verdict'], 'DENIED')
        self.assertEqual(denied['machine']['error']['code'], 'UNAUTHORIZED')
        self.assertEqual(len(denied['humanSummary'].splitlines()), 4)
        broken = self.base / 'memory'
        save(broken / 'index.json', b'invalid')
        rejected = call('guard', '--memory-check', '--memory-root', str(broken))
        self.assertFalse(rejected['ok'])
        self.assertEqual(rejected['machine']['status'], 'INVALID_INDEX')
        self.assertEqual(rejected['machine']['error']['code'], 'INVALID_REQUEST')

    def test_preview_no_stdin_and_stale_bytes(self):
        first = adapter.plan(self.shell)
        with self.assertRaises(adapter.ProjectorError):
            self.install(first, payload='')
        self.install(first)
        path = self.base / first['writeSet'][0]['path']
        old = adapter.plan(self.shell)
        save(path, path.read_bytes() + b'edit')
        changed = snapshot(self.root)
        with self.assertRaises(adapter.ProjectorError):
            self.install(old, tamper=True)
        self.assertEqual(snapshot(self.root), changed)
        self.assertTrue(adapter.plan(self.shell)['riskFlags']['overwriteTamper'])
        self.install(tamper=True)
        path.unlink()
        self.assertEqual(adapter.plan(self.shell)['from']['status'], 'local-tamper')
        self.assertFalse(adapter.validate()['ok'])
        self.assertFalse(self.install(tamper=True)['receipt']['rollbackAvailable'])

    def test_shadow_fingerprints_and_separate_approvals(self):
        self.shell = 'zcode'
        body = self.base / '.zcode/skills/wf/SKILL.md'
        shadow = self.home / '.zcode/commands/wf.md'
        other = shadow.with_name('math.md')
        save(body, b'local changes')
        save(shadow, b'old')
        save(other, b'stay')
        old = adapter.plan(self.shell)
        save(shadow, b'new')
        changed = snapshot(self.root)
        for options in ({'plan': old, 'tamper': True, 'shadows': True}, {'tamper': True}, {'shadows': True}):
            with self.assertRaises(adapter.ProjectorError):
                self.install(**options)
            self.assertEqual(snapshot(self.root), changed)
        with patch.object(adapter, '_write_receipt', side_effect=OSError('receipt locked')):
            with self.assertRaisesRegex(OSError, 'receipt locked'):
                self.install(tamper=True, shadows=True)
        self.assertEqual(snapshot(self.root), changed)
        self.install(tamper=True, shadows=True)
        self.assertFalse(shadow.exists())
        self.assertEqual(other.read_bytes(), b'stay')

    def test_registry_other_plugins_and_rollback(self):
        self.shell = 'qoder-cn'
        registry = self.home / '.qoder-cn/plugins/installed_plugins_v2.json'
        save(registry, {'version': 2, 'plugins': {'other': [{'rev': 1}]}})
        plan = adapter.plan(self.shell)
        save(registry, {'version': 2, 'plugins': {'other': [{'rev': 2}]}})
        self.install(plan)
        self.assertEqual(read(registry)['plugins']['other'], [{'rev': 2}])
        self.upgrade_source()
        plan = adapter.plan(self.shell)
        self.assertEqual(plan['from']['status'], 'stale-upstream')
        doc = read(registry)
        doc['plugins']['ai-workflow-hub@local'][0]['installPath'] = 'foreign'
        save(registry, doc)
        with self.assertRaises(adapter.ProjectorError):
            self.install(plan, tamper=True)
        def locked(*_):
            concurrent = read(registry)
            concurrent['plugins']['other'][0]['rev'] = 3
            save(registry, concurrent)
            raise OSError('locked')
        with patch.object(adapter, '_write_receipt', side_effect=locked):
            with self.assertRaisesRegex(OSError, '^locked$'):
                self.install(tamper=True)
        doc['plugins']['other'][0]['rev'] = 3
        self.assertEqual(read(registry), doc)
        self.assertTrue(self.install(tamper=True)['receipt']['rollbackAvailable'])
        self.assertEqual(self.install(rollback=True)['status'], 'stale-upstream')
        self.assertEqual(read(registry)['plugins']['other'], [{'rev': 3}])

    def test_no_rotation_on_repair_or_repeated_restore(self):
        self.install()
        with self.assertRaises(adapter.ProjectorError):
            self.install(rollback=True)
        self.upgrade_source()
        self.install()
        current = snapshot(self.root)
        self.install()
        self.assertEqual(snapshot(self.root), current)
        self.install(rollback=True)
        restored = snapshot(self.root)
        self.install(rollback=True)
        self.assertEqual(snapshot(self.root), restored)
        self.assertEqual(adapter.plan(self.shell)['from']['status'], 'stale-upstream')
        slot = self.base / 'inbox/backup/harness-shell-vault/codex/previous/slot.json'
        meta = read(slot)
        meta['artifacts'].pop('wf/SKILL.md')
        save(slot, meta)
        damaged = snapshot(self.root)
        with self.assertRaises(adapter.ProjectorError):
            self.install(rollback=True)
        self.assertEqual(snapshot(self.root), damaged)

    def test_injected_rename_failure_at_every_cutover(self):
        self.shell = 'workbuddy'
        self.install()
        self.upgrade_source()
        self.install()
        self.upgrade_source()
        unrelated = self.base / '.workbuddy/skills/wfa/notes.txt'
        save(unrelated, b'keep')
        prior = snapshot(self.root)
        replace = os.replace
        failed = 0
        for index in range(1, 24):
            calls = []
            def fail_once(src, dst):
                calls.append(dst)
                if len(calls) == index:
                    raise PermissionError('locked')
                replace(src, dst)
            with patch.object(os, 'replace', side_effect=fail_once):
                try:
                    self.install()
                except PermissionError:
                    failed += 1
                    self.assertEqual(snapshot(self.root), prior)
                    continue
            break
        self.assertGreaterEqual(failed, 12)
        self.assertEqual(unrelated.read_bytes(), b'keep')
        self.assertEqual(adapter.plan(self.shell)['from']['status'], 'in-sync')

    def test_client_map_drives_shells_descriptors_and_rendering(self):
        doc = adapter.validate()
        self.assertEqual(set(doc['descriptors']),
                         {'workbuddy', 'codebuddy', 'trae', 'qoder', 'qoder-cn', 'codex', 'zcode',
                          'antigravity', 'architecture-manager'})
        for shell in ['workbuddy', 'codebuddy', 'trae', 'qoder', 'qoder-cn', 'codex', 'zcode', 'antigravity']:
            rendered = adapter.render(shell)
            bodies = [item['content'] for item in rendered['artifacts'] if item['path'].endswith('SKILL.md')]
            self.assertEqual(len(bodies), 3, shell)
            for body in bodies:
                self.assertIn('client: ' + shell, body)
                self.assertIn('[client:' + shell + ']', body)
                self.assertIn('--client ' + shell, body)
                self.assertIn('--end ', body)
                self.assertNotIn('委托标记', body)
        # Descriptor conflicting with the single map source fails as VERSION_CONFLICT.
        desc = adapter._descriptor('codebuddy')
        desc['platform'] = 'codebuddy'
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._validate_descriptor(desc, 'codebuddy')
        self.assertEqual(ctx.exception.code, 'VERSION_CONFLICT')
        # Another shell's managed target may not be declared as a shadow.
        workbuddy = adapter._descriptor('workbuddy')
        workbuddy['shadowPaths'] = [{'root': 'repo', 'path': '.codebuddy/skills/wf'}]
        all_desc = {d['shellId']: d for d in adapter._descriptors()}
        all_desc['workbuddy'] = workbuddy
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._check_cross_shell(all_desc)
        self.assertEqual(ctx.exception.code, 'VERSION_CONFLICT')
        # Removing one mapped shell descriptor is rejected, not silently skipped.
        trae_path = self.package / 'hosts/trae.json'
        original = trae_path.read_bytes()
        trae_path.unlink()
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._descriptors()
        self.assertEqual(ctx.exception.code, 'VERSION_CONFLICT')
        trae_path.write_bytes(original)
        # Missing map fails closed as CLIENT_MAP_INVALID, never falling back to a built-in list.
        map_path = self.base / 'config/client-map.json'
        map_bytes = map_path.read_bytes()
        map_path.unlink()
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter.validate()
        self.assertEqual(ctx.exception.code, 'CLIENT_MAP_INVALID')
        map_path.write_bytes(map_bytes)

    def test_wrong_descriptor_receipt_or_package_fails_closed(self):
        desc = adapter._descriptor('codex')
        desc['writeSet'][0]['path'] = '../outside'
        with self.assertRaises(adapter.ProjectorError):
            adapter._validate_descriptor(desc, 'codex')
        self.install()
        receipt = adapter._receipt_path('codex')
        save(receipt, {**read(receipt), 'unexpected': 1})
        with self.assertRaises(adapter.ProjectorError):
            adapter.validate()
        save(self.package / 'source/entry-rules.md', b'changed')
        with self.assertRaisesRegex(adapter.ProjectorError, 'VERSION_CONFLICT'):
            adapter.plan('qoder')


if __name__ == '__main__':
    unittest.main()
