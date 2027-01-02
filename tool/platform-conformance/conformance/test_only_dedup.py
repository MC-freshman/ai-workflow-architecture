import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest


class OnlyAgentContentDedup(unittest.TestCase):
    """D-144: the --only agent-content audit must run and append once per id, not seven times.

    The fixture is a flat agent resource root (Map 3 §1: ``agent/<id>/manifest.json``, no
    current.json/versions) that carries no usable release bytes (no tool-lock/prompt/SHA256SUMS),
    so audit_agent legitimately fails closed and the command exits 1; that exit path is
    independent of this regression, which pins the report shape: exactly one agent-content row
    per requested id.
    """

    def test_agent_content_row_is_appended_once_per_id(self):
        with tempfile.TemporaryDirectory(prefix='only-dedup-') as temporary:
            root = pathlib.Path(temporary)
            capabilities = root / 'capabilities.json'
            capabilities.parent.mkdir(parents=True, exist_ok=True)
            capabilities.write_text(json.dumps({}), encoding='utf-8')
            for repo in ('tool', 'agent', 'software'):
                registry = root / repo / 'registry.json'
                registry.parent.mkdir(parents=True, exist_ok=True)
                registry.write_text(json.dumps({'workflows': [], 'agents': [], 'software': []}),
                                    encoding='utf-8')
            agent_root = root / 'agent' / 'probe'
            agent_root.mkdir(parents=True, exist_ok=True)
            (agent_root / 'manifest.json').write_text(json.dumps({
                'id': 'probe', 'version': '1.0.0',
                'toolLock': 'tool-lock.json', 'prompt': 'prompt.md',
            }), encoding='utf-8')
            config = root / 'config.json'
            config.write_text(json.dumps({
                'toolRoot': 'tool',
                'agentRoot': 'agent',
                'softwareRoot': 'software',
                'capabilities': capabilities.name,
            }), encoding='utf-8')
            release_root = pathlib.Path(__file__).resolve().parents[1]
            copied_release = root / 'tool' / 'platform-conformance'
            shutil.copytree(release_root, copied_release,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            result = subprocess.run(
                [sys.executable, '-B', '-m', 'conformance.conform',
                 '--config', str(config), '--only', 'probe'],
                cwd=str(copied_release), env=dict(os.environ, AI_ROOT=str(root)),
                capture_output=True, text=True)
            report, _ = json.JSONDecoder().raw_decode(result.stdout)
            self.assertEqual(len(report['selectedAgentContent']), 1)
            self.assertEqual(report['perOnlyId']['probe']['rows'], 1)
            self.assertEqual(report['unknownOnlyIds'], [])
            self.assertEqual(report['selectedAgentContent'][0]['id'], 'probe')


if __name__ == '__main__':
    unittest.main()
