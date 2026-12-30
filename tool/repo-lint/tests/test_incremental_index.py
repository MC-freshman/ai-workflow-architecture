"""Mutation and boundary tests for content-derived indexes; no business dispatch."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_repo_lint import RepositoryFixture, repo_lint, seal, write_json


class IncrementalIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='incremental-index-')
        self.addCleanup(self.temp.cleanup)
        self.fixture = RepositoryFixture(Path(self.temp.name))
        self.fixture.workflow('alpha')

    def scanner(self):
        return repo_lint.Scanner(self.fixture.tool, self.fixture.agent)

    def test_lazy_registration_does_not_read_unrelated_root(self):
        self.fixture.workflow('unrelated')
        original = repo_lint.read_json
        reads = []
        def observe(path):
            reads.append(str(path)); return original(path)
        with patch.object(repo_lint, 'read_json', observe):
            scanner = self.scanner(); scanner.discover()
            # Map 3 / 1A: discover() reads no resource root at all, and there is no pointer to read.
            self.assertEqual(set(scanner.current), set())
            scanner.release('workflow','alpha','1.0.0')
        self.assertFalse(any('unrelated' in path for path in reads), reads)
        self.assertFalse(any(path.endswith('current.json') for path in reads), reads)
        self.assertEqual({(kind, ident) for kind, ident, _ in scanner.resources},
                         {('workflow', 'alpha')})

    def test_registry_content_change_disables_then_duplicate_blocks(self):
        scanner=self.scanner(); scanner.discover(resolve_current=False)
        self.assertIn('alpha', scanner.registered['workflow'])
        path=self.fixture.tool/'registry.json'; value=json.loads(path.read_text())
        row=next(row for row in value['workflows'] if row['id']=='alpha')
        row['enabled']=False; write_json(path,value)
        scanner=self.scanner(); scanner.discover(resolve_current=False)
        self.assertNotIn('alpha', scanner.registered['workflow'])
        row['enabled']=True; value['workflows'].append(dict(row)); write_json(path,value)
        scanner=self.scanner(); scanner.discover(resolve_current=False)
        self.assertTrue(any(row['code']=='duplicate-id' for row in scanner.findings))

    def test_stray_pointer_content_is_never_parsed(self):
        """Map 3 / 1A: read_current() is retired; a stray current.json cannot invalidate metadata."""
        scanner=self.scanner(); scanner.discover()
        self.assertFalse(hasattr(scanner,'read_current'))
        write_json(self.fixture.tool/'alpha/current.json', {
            'schema':'ai-workflow-pointer/v1', 'id':'wrong', 'version':'1.0.0',
            'hashManifest':'SHA256SUMS'})
        seal(self.fixture.tool/'alpha')
        report=self.scanner().run()
        self.assertFalse(any(row['path'].endswith('current.json') for row in report['findings']),
                         report['findings'])
        self.assertEqual(report['decision']['status'],'static-pass',report['findings'])

    def test_catalog_content_change_updates_enabled_index(self):
        """Map 78 P4: skills are registered directly in tool/registry.json (state=active/declared/temporary)."""
        self.fixture.skill('delta')
        scanner=self.scanner();scanner.discover(resolve_current=False)
        self.assertIn('delta',scanner.registered['skill'])
        self.fixture.tool_registry['skills'] = [r for r in self.fixture.tool_registry['skills'] if r.get('id') != 'delta']
        self.fixture.save_registries()
        scanner=self.scanner();scanner.discover(resolve_current=False)
        self.assertNotIn('delta',scanner.registered['skill'])

    def test_global_r2_stays_visible_as_preexisting_after_cached_manifest_and_definition(self):
        self.fixture.workflow('unrelated')
        self.scanner().run()
        folder=self.fixture.tool/'unrelated'
        path=folder/'manifest.json'; value=json.loads(path.read_text()); value['id']='different'; write_json(path,value)
        scanner=repo_lint.Scanner(self.fixture.tool,self.fixture.agent,select='workflow:alpha@1.0.0')
        report=scanner.run()
        self.assertTrue(any(row['rule']=='R2' and row['id']=='unrelated' for row in report['decision']['preExisting']))
        self.assertFalse(any(row['rule']=='R2' and row['id']=='unrelated' for row in report['decision']['blockingFindings']))
        value['id']='unrelated'; write_json(path,value)
        definition=folder/value['entry']; text=definition.read_text(); definition.write_text(text.replace('unrelated','different'),encoding='utf-8')
        report=repo_lint.Scanner(self.fixture.tool,self.fixture.agent,select='workflow:alpha@1.0.0').run()
        self.assertTrue(any(row['code']=='definition-mismatch' and row['id']=='unrelated' for row in report['decision']['preExisting']))
        self.assertFalse(any(row['code']=='definition-mismatch' and row['id']=='unrelated' for row in report['decision']['blockingFindings']))

    def test_missing_file_not_satisfied_by_content_cache(self):
        path=self.fixture.tool/'registry.json'; repo_lint.read_json(path)
        path.unlink()
        with self.assertRaises(FileNotFoundError): repo_lint.read_json(path)

    def test_cached_root_cannot_turn_into_link(self):
        root=Path(self.temp.name); source=root/'ordinary'; outside=root/'outside'
        source.mkdir(); outside.mkdir(); (outside/'data.json').write_text('{}')
        repo_lint.safe_path(source,'data.json'); source.rmdir()
        if os.name=='nt':
            result=subprocess.run(['cmd','/c','mklink','/J',str(source),str(outside)],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
        else: source.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(repo_lint.InvalidData): repo_lint.safe_path(source,'data.json')

    def test_cached_json_returns_independent_value(self):
        path=self.fixture.tool/'registry.json'; value=repo_lint.read_json(path); value['schema']='mutated'
        self.assertEqual(repo_lint.read_json(path)['schema'],'ai-tool-registry/v2')


if __name__=='__main__': unittest.main()
