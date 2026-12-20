"""Map 3 / 1A: publish rows record content hash + commit; no pointer is switched.

The fixture is a flat resource tree (resource root + manifest.json + SHA256SUMS, no
current.json, no versions/<v>). The checker is a callback that writes a static-pass report,
so plan/apply/verify/revert run without subprocesses.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from architecture_ops import publish


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seal(root):
    rows = []
    for path in sorted(item for item in root.rglob("*") if item.is_file() and item.name != "SHA256SUMS"):
        rows.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.relative_to(root).as_posix())
    (root / "SHA256SUMS").write_text("\n".join(rows) + "\n", encoding="ascii")


def fake_checker(report):
    def run(argv):
        report_path = Path(argv[argv.index("--report") + 1])
        write_json(report_path, report)
        return 0
    return run


REPORT = {
    "version": "0.9.0",
    "schema": "ai-repo-lint-report/v1",
    "scope": "snapshot",
    "selection": "workflow:sample@1.1.0",
    "decision": {"status": "static-pass", "scope": "snapshot", "runtimeStatus": "not-validated",
                 "blockingFindings": []},
    "resources": [{"kind": "workflow", "id": "sample", "version": "1.1.0"}],
    "coverage": {"execution": "none"},
}


class PublishFlatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="publish-flat-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tool = self.root / "tool"
        self.agent = self.root / "agent"
        self.platform = self.root / "platform"
        self.sample = self.tool / "sample"
        write_json(self.sample / "manifest.json", {"id": "sample", "version": "1.1.0",
                                                   "schema": "ai-workflow/v2.1"})
        seal(self.sample)
        write_json(self.tool / "registry.json", {"workflows": [{"id": "sample", "enabled": True}],
                                                 "skills": [], "packs": [], "tools": [],
                                                 "governance": [], "contracts": []})
        write_json(self.agent / "registry.json", {"agents": []})
        self.checker = self.root / "checker" / "check.py"
        self.checker.parent.mkdir(parents=True)
        self.checker.write_text("# fake checker\n", encoding="utf-8")
        self.config_path = self.root / "config.json"
        write_json(self.config_path, {"platform": "test-platform", "toolRoot": str(self.tool),
                                      "agentRoot": str(self.agent), "platformRoot": str(self.platform)})

    def plan(self):
        _path, config = publish._load_config(self.config_path)
        checkpoint = self.platform / "runtime" / "maintenance" / "p1"
        document, exit_code, _exits = publish.run_plan(
            ["workflow:sample@1.0.0->1.1.0"], self.config_path, config, checkpoint,
            checker_path=self.checker, checker=fake_checker(REPORT))
        write_json(checkpoint / "publish.json", document)
        return document, exit_code, checkpoint

    def test_content_hash_and_null_commit_replace_the_version_row(self):
        document, exit_code, _checkpoint = self.plan()
        item = document["items"][0]
        expected = hashlib.sha256((self.sample / "SHA256SUMS").read_bytes()).hexdigest()
        self.assertEqual(exit_code, 0)
        self.assertEqual(item["verdict"], "PASS")
        self.assertEqual(item["sha256"], expected)
        self.assertIsNone(item["commit"])            # temp tree is not a git repository: null, not faked
        self.assertNotIn("version", item)
        self.assertNotIn("from", item)
        self.assertNotIn("manifestSha256", item)
        ledger = document["ledger"][0]
        self.assertEqual(set(ledger), {"kind", "id", "sha256", "commit", "publishId",
                                       "checkpointId", "source", "time"})
        self.assertEqual(ledger["sha256"], expected)
        self.assertEqual(ledger["checkpointId"], document["checkpoints"][0]["checkpointId"])

    def test_apply_verify_and_revert_never_touch_shared_bytes(self):
        document, _exit_code, checkpoint = self.plan()
        publish_path = checkpoint / "publish.json"
        sample_bytes = (self.sample / "manifest.json").read_bytes()
        self.assertEqual(publish.apply(SimpleNamespace(publish=str(publish_path))), 0)
        self.assertEqual(json.loads(publish_path.read_text(encoding="utf-8"))["status"], "published")
        self.assertEqual(publish.verify(SimpleNamespace(publish=str(publish_path))), 0)
        self.assertEqual(publish.revert(SimpleNamespace(publish=str(publish_path))), 0)
        receipt = json.loads((checkpoint / "revert-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["schema"], "ai-publish-revert-receipt/v2")
        self.assertEqual(receipt["reverted"], [])
        self.assertEqual((self.sample / "manifest.json").read_bytes(), sample_bytes)

    def test_apply_refuses_after_the_content_changed(self):
        _document, _exit_code, checkpoint = self.plan()
        publish_path = checkpoint / "publish.json"
        # The content hash is sha256 of the root SHA256SUMS bytes; resealing with a different
        # digest moves that identity, so apply must refuse instead of publishing stale evidence.
        (self.sample / "SHA256SUMS").write_text("0" * 64 + "  manifest.json\n", encoding="ascii")
        with self.assertRaises(publish.Refusal):
            publish.apply(SimpleNamespace(publish=str(publish_path)))

    def test_checkpoint_must_stay_under_the_calling_platform(self):
        _path, config = publish._load_config(self.config_path)
        with self.assertRaisesRegex(publish.Refusal, "platform's runtime/maintenance"):
            publish._checkpoint_path(config, str(self.root / "elsewhere"))

    def test_switch_modules_are_retired(self):
        package = Path(publish.__file__).resolve().parent
        self.assertFalse((package / "switch_current.py").exists())
        self.assertFalse((package / "switch_defaults.py").exists())
        self.assertFalse(hasattr(publish, "switch_current"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
