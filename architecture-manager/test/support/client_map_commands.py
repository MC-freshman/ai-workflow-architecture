"""Map 67 P2: disposable workspace tests for client-map validation and --client contracts."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True


class ClientMapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='map67-p2 ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'repo'
        self.root.mkdir()
        for name in ('tool/wf-kernel', 'tool/environment-bridge', 'tool/wf-runner', 'config'):
            shutil.copytree(SOURCE / name, self.root / name, ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('agent', 'software'):
            (self.root / name).mkdir()
        self.env = {**os.environ, 'AI_ROOT': str(self.root), 'PYTHONUTF8': '1', 'PYTHONDONTWRITEBYTECODE': '1'}

    def run_json(self, script, *args, env=None):
        proc = subprocess.run([sys.executable, '-B', str(self.root / script), *args],
                              cwd=str(self.root), env=env or self.env, capture_output=True,
                              text=True, encoding='utf-8', timeout=30)
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, data, proc.stderr

    def kernel_dispatch(self, *extra):
        return self.run_json('tool/wf-kernel/kernel.py', 'dispatch', '--project', 'p2-check',
                             '--ident', 'se-pipeline', '--mode', 'workflow', '--objective', 'o',
                             '--state-root', str(self.root / 'state'), *extra)

    def test_kernel_rejects_unknown_platform_client_mismatch_and_empty_client(self):
        cases = [
            (['--end', 'bogus', '--client', 'workbuddy'], 'unknown platform "bogus"'),
            (['--end', 'trae'], 'unknown platform "trae"'),
            (['--end', 'workbuddy', '--client', 'nope'], 'unknown client "nope"'),
            (['--end', 'workbuddy', '--client', ''], 'unknown client ""'),
            (['--end', 'workbuddy', '--client', 'qoder-cn'], 'belongs to platform "qoder", not --end "workbuddy"'),
        ]
        for extra, fragment in cases:
            code, data, err = self.kernel_dispatch(*extra)
            self.assertEqual(code, 2, (extra, data, err))
            self.assertEqual(data['error']['code'], 'INVALID_REQUEST', (extra, data))
            self.assertIn(fragment, data['error']['message'], (extra, data))

    def test_kernel_steps_reject_mismatch_and_echo_optional_client(self):
        code, data, _ = self.run_json('tool/wf-kernel/kernel.py', 'run-status', '--run-id', 'r1',
                                      '--end', 'zcode', '--client', 'doubao')
        self.assertEqual(code, 2)
        self.assertEqual(data['error']['code'], 'INVALID_REQUEST')
        self.assertIn('belongs to platform "doubao", not --end "zcode"', data['error']['message'])
        script = r'''
import argparse, contextlib, importlib.util, io, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tool/wf-kernel'))
spec = importlib.util.spec_from_file_location('kernel_under_test', root / 'tool/wf-kernel/kernel.py')
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)
k._prepare_state()
parser = k.main.__globals__['argparse'].ArgumentParser()
# Build through the real parser by calling main() is not needed for validation helpers.
results = {}
results['omitted'] = k._validate_invocation('workbuddy', None)
for label, args in (('empty', ('workbuddy', '')), ('match', ('workbuddy', 'codebuddy')),
                    ('mismatch', ('qoder', 'workbuddy')), ('unknown', ('workbuddy', 'x'))):
    try:
        results[label] = ['ok', k._validate_invocation(*args)]
    except k.ps.Reject as exc:
        results[label] = ['err', exc.code, exc.message]
prefixes = [
    ('plain', 'do task', 'workbuddy', 'codebuddy'),
    ('idem', '[client:codebuddy] do task', 'workbuddy', 'codebuddy'),
    ('leading_ws', '  [client:codebuddy] do task', 'workbuddy', None),
    ('body_only', 'do [client:foo] task', 'workbuddy', 'codebuddy'),
    ('marker_only', '[client:qoder-cn] task', 'qoder', None),
    ('marker_unknown', '[client:nope] task', 'workbuddy', None),
    ('marker_mismatch', '[client:qoder-cn] task', 'qoder', 'qoder'),
    ('marker_wrong_platform', '[client:qoder-cn] task', 'workbuddy', None),
]
for label, objective, end, client in prefixes:
    try:
        results[label] = ['ok', *k._apply_client_prefix(objective, end, client)]
    except k.ps.Reject as exc:
        results[label] = ['err', exc.code, exc.message]
# Optional --client echo on step result with patched run/call boundaries.
captured = {}
def fake_checked(params):
    return Path(params.runs_root), {'stateRevision': 3}
def fake_call(op, run_id, payload, expected_rev=None, end=None, runs_root=None):
    captured.update(op=op, run_id=run_id, end=end)
    return {'ok': True, 'result': {'status': 'running'}}, 0
k._checked_run = fake_checked
k._call = fake_call
k._read_json_file = lambda path, default=None: default if default is not None else {'status': 'running', 'stateRevision': 3}
step = argparse.Namespace(end='workbuddy', client='codebuddy', run_id='r1', project=None,
                          runs_root='/tmp/runs', state_root='/tmp/state', cmd='run-status')
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = k._run_operation(step, 'status', {})
results['step_echo'] = ['ok' if rc == 0 else 'rc', json.loads(buf.getvalue())]
print(json.dumps(results, ensure_ascii=False))
'''
        proc = subprocess.run([sys.executable, '-B', '-c', script, str(self.root)], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out['omitted'], None)
        self.assertEqual(out['empty'][0:2], ['err', 'INVALID_REQUEST'])
        self.assertTrue(out['empty'][2].startswith('unknown client ""'))
        self.assertEqual(out['match'], ['ok', 'codebuddy'])
        self.assertEqual(out['mismatch'], ['err', 'INVALID_REQUEST',
                         'client "workbuddy" belongs to platform "workbuddy", not --end "qoder"'])
        self.assertEqual(out['unknown'][0:2], ['err', 'INVALID_REQUEST'])
        self.assertTrue(out['unknown'][2].startswith('unknown client "x"'))
        self.assertEqual(out['plain'], ['ok', '[client:codebuddy] do task', 'codebuddy'])
        self.assertEqual(out['idem'], ['ok', '[client:codebuddy] do task', 'codebuddy'])
        self.assertEqual(out['leading_ws'], ['ok', '  [client:codebuddy] do task', 'codebuddy'])
        self.assertEqual(out['body_only'], ['ok', '[client:codebuddy] do [client:foo] task', 'codebuddy'])
        self.assertEqual(out['marker_only'], ['ok', '[client:qoder-cn] task', 'qoder-cn'])
        self.assertEqual(out['marker_unknown'][0:2], ['err', 'INVALID_REQUEST'])
        self.assertEqual(out['marker_mismatch'][0:2], ['err', 'INVALID_REQUEST'])
        self.assertEqual(out['marker_wrong_platform'][0:2], ['err', 'INVALID_REQUEST'])
        self.assertEqual(out['step_echo'][0], 'ok')
        self.assertEqual(out['step_echo'][1]['client'], 'codebuddy')
        self.assertEqual(out['step_echo'][1]['ok'], True)

    def test_bridge_rejects_with_same_error_envelope_and_passes_client_through(self):
        code, data, _ = self.run_json('tool/environment-bridge/bridge.py', 'dispatch',
                                      '--project', 'p2-check', '--ident', 'se-pipeline', '--mode', 'workflow',
                                      '--end', 'workbuddy', '--client', 'qoder-cn', '--objective', 'o')
        self.assertEqual(code, 2)
        self.assertEqual(data['schema'], 'ai-bridge-result/v1')
        self.assertFalse(data['ok'])
        self.assertEqual(data['machine']['error']['code'], 'INVALID_REQUEST')
        self.assertIn('belongs to platform "qoder", not --end "workbuddy"', data['machine']['error']['message'])
        code, data, _ = self.run_json('tool/environment-bridge/bridge.py', 'status', '--run-id', 'r1',
                                      '--end', 'workbuddy', '--client', 'qoder-cn')
        self.assertEqual(code, 2)
        self.assertEqual(data['machine']['error']['code'], 'INVALID_REQUEST')
        script = r'''
import contextlib, importlib.util, io, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tool/environment-bridge'))
spec = importlib.util.spec_from_file_location('bridge_under_test', root / 'tool/environment-bridge/bridge.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
b.BASE = root
b.TOOL = root / 'tool'
seen = []
def fake_kernel(argv):
    seen.append(argv)
    client = argv[argv.index('--client') + 1] if '--client' in argv else None
    return {'ok': True, 'runId': 'r1', 'client': client}, 0
b._kernel = fake_kernel
parser = b._build_parser()
out = {}
for label, argv in (
    ('dispatch_client', ['dispatch', '--project', 'p', '--ident', 'i', '--mode', 'workflow',
                         '--end', 'workbuddy', '--client', 'codebuddy', '--objective', 'o']),
    ('dispatch_plain', ['dispatch', '--project', 'p', '--ident', 'i', '--mode', 'workflow',
                        '--end', 'workbuddy', '--objective', 'o']),
    ('step_client', ['status', '--run-id', 'r1', '--end', 'workbuddy', '--client', 'codebuddy']),
    ('step_plain', ['next', '--run-id', 'r1', '--end', 'workbuddy'])):
    args = parser.parse_args(argv)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = args.func(args)
    out[label] = {'rc': rc, 'argv': seen[-1], 'result': json.loads(buf.getvalue())}
print(json.dumps(out, ensure_ascii=False))
'''
        proc = subprocess.run([sys.executable, '-B', '-c', script, str(self.root)], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out['dispatch_client']['argv'][-2:], ['--client', 'codebuddy'])
        self.assertNotIn('--client', out['dispatch_plain']['argv'])
        self.assertEqual(out['dispatch_plain']['result']['machine'].get('client'), None)
        self.assertIn('--client', out['step_client']['argv'])
        self.assertEqual(out['step_client']['result']['machine']['client'], 'codebuddy')
        self.assertNotIn('--client', out['step_plain']['argv'])

    def test_missing_or_invalid_map_fails_closed_everywhere(self):
        map_path = self.root / 'config/client-map.json'
        original = map_path.read_bytes()
        map_path.unlink()
        code, data, _ = self.kernel_dispatch('--end', 'workbuddy', '--client', 'workbuddy')
        self.assertEqual(code, 2)
        self.assertEqual(data['error']['code'], 'CLIENT_MAP_INVALID')
        self.assertIn('config/client-map.json', data['error']['message'])
        code, data, _ = self.run_json('tool/environment-bridge/bridge.py', 'dispatch', '--project', 'p',
                                      '--ident', 'i', '--mode', 'workflow', '--end', 'workbuddy',
                                      '--client', 'workbuddy', '--objective', 'o')
        self.assertEqual(code, 2)
        self.assertEqual(data['machine']['error']['code'], 'CLIENT_MAP_INVALID')
        code, data, _ = self.run_json('tool/wf-kernel/kernel.py', 'memory-check')
        self.assertEqual(code, 0, data)  # memory-check does not consume the map; smoke only
        map_path.write_text(json.dumps({'schema': 'ai-client-map/v1', 'platforms': ['workbuddy'],
                                        'clients': [{'client': 'workbuddy', 'platform': 'workbuddy',
                                                     'dispatch': 'runnable', 'status': 'active', 'extra': 1}]}),
                            encoding='utf-8')
        code, data, _ = self.kernel_dispatch('--end', 'workbuddy', '--client', 'workbuddy')
        self.assertEqual(code, 2)
        self.assertEqual(data['error']['code'], 'CLIENT_MAP_INVALID')
        self.assertIn('unknown field', data['error']['message'])
        map_path.write_bytes(original)

    def test_project_state_actor_is_limited_to_mapped_platforms(self):
        ps_script = r'''
import contextlib, importlib.util, io, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tool/wf-kernel'))
spec = importlib.util.spec_from_file_location('project_state_under_test', root / 'tool/wf-kernel/project_state.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
p.set_root(str(root / 'state'))
out = {}
for actor in ('workbuddy', 'trae', 'codebuddy', 'qoder-cn', 'codex', 'dsh', 'doubao', 'qoder', 'zcode'):
    try:
        p.init('proj-' + actor, actor)
        out[actor] = ['ok']
    except p.Reject as exc:
        out[actor] = ['err', exc.code]
print(json.dumps(out))
'''
        proc = subprocess.run([sys.executable, '-B', '-c', ps_script, str(self.root)], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        for actor in ('workbuddy', 'codex', 'dsh', 'doubao', 'qoder', 'zcode'):
            self.assertEqual(out[actor], ['ok'], actor)
        for actor in ('trae', 'codebuddy', 'qoder-cn'):
            self.assertEqual(out[actor][0], 'err', actor)
            self.assertEqual(out[actor][1], 'ROSTER_INVALID', actor)
        (self.root / 'config/client-map.json').unlink()
        proc = subprocess.run([sys.executable, '-B', str(self.root / 'tool/wf-kernel/project_state.py'),
                               'init', 'proj-missing-map', 'workbuddy'], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)['code'], 'CLIENT_MAP_INVALID')

    def test_sandbox_platform_dirs_are_mapped_platforms_only(self):
        script = r'''
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tool/wf-runner'))
spec = importlib.util.spec_from_file_location('sandbox_under_test', root / 'tool/wf-runner/sandbox.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
out = {}
for rel in ('codex/runtime/machine-local.json', 'workbuddy/bridge/x.json',
            'trae/runtime/x.json', 'codebuddy/x.json', 'qoder-cn/x.json', 'outside/x.json'):
    out[rel] = s._platform_from_path(str(root / rel), root)
out['dirs'] = list(s.PLATFORM_DIRS)
print(json.dumps(out))
'''
        proc = subprocess.run([sys.executable, '-B', '-c', script, str(self.root)], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out['codex/runtime/machine-local.json'], 'codex')
        self.assertEqual(out['workbuddy/bridge/x.json'], 'workbuddy')
        for rel in ('trae/runtime/x.json', 'codebuddy/x.json', 'qoder-cn/x.json', 'outside/x.json'):
            self.assertIsNone(out[rel], rel)
        self.assertEqual(sorted(out['dirs']), sorted(['codex', 'dsh', 'workbuddy', 'zcode', 'qoder', 'doubao']))
        (self.root / 'config/client-map.json').unlink()
        script2 = r'''
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tool/wf-runner'))
spec = importlib.util.spec_from_file_location('sandbox_under_test', root / 'tool/wf-runner/sandbox.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
try:
    s._platform_from_path(str(root / 'codex/runtime/machine-local.json'), root)
    print(json.dumps({'ok': True}))
except s.Rejected as exc:
    print(json.dumps({'ok': False, 'code': exc.code, 'message': str(exc)}))
'''
        proc = subprocess.run([sys.executable, '-B', '-c', script2, str(self.root)], cwd=str(self.root),
                              env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertFalse(out['ok'])
        self.assertEqual(out['code'], 'CLIENT_MAP_INVALID')
        self.assertIn('config/client-map.json', out['message'])


if __name__ == '__main__':
    unittest.main()
