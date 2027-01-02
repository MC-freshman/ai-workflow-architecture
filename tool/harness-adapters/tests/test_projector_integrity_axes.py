# -*- coding: utf-8 -*-
"""Integrity-axis isolation tests: coreRendererSha256 vs descriptor vs package seal."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True

REPO_SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_SOURCE / "tool" / "harness-adapters"))
import projector as adapter  # noqa: E402


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_bytes())


def descriptor(shell_id, target_path):
    artifacts = ["wf/SKILL.md", "wfa/SKILL.md", "wfat/SKILL.md"]
    return {
        "shellId": shell_id,
        "client": shell_id,
        "platform": "codex",
        "dispatch": "delegated",
        "targets": [{"root": "repo", "path": target_path, "role": "primary"}],
        "projection": {"forms": ["skill"], "artifacts": artifacts},
        "writeSet": [{"root": "repo", "path": target_path + "/" + name} for name in artifacts],
        "preflight": [{"id": "frontmatter", "rule": "统一补齐 YAML frontmatter", "blocking": False}],
        "shadowPaths": [],
        "rollbackSlot": {"root": "repo", "path": "inbox/backup/harness-shell-vault/" + shell_id},
        "reload": {"kind": "new-session", "hint": "新开 " + shell_id + " 会话"},
        "activation": {
            "signal": "新会话由 /wf、/wfa 或 /wfat 产生 codex/runtime/runs 证据且 objective 带 [client:" + shell_id + "]",
            "status": "unverified",
        },
    }


class IntegrityAxisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="适配器 axis test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        self.base = self.root / "repo"
        self.home.mkdir()
        self.base.mkdir()
        self.package = self.base / "tool/harness-adapters"
        for name in ("tool/harness-adapters", "tool/wf-kernel", "config"):
            shutil.copytree(REPO_SOURCE / name, self.base / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("agent", "software"):
            (self.base / name).mkdir()
        shutil.copyfile(REPO_SOURCE / "AGENTS.md", self.base / "AGENTS.md")
        for context in (
            patch.dict(os.environ, AI_ROOT=str(self.base), USERPROFILE=str(self.home), HOME=str(self.home)),
            patch.object(Path, "home", return_value=self.home),
            patch.multiple(adapter, BASE=self.base, ADAPTER_DIR=self.package,
                           MANIFEST_PATH=self.package / "manifest.json", SUMS_PATH=self.package / "SHA256SUMS",
                           SOURCE_DIR=self.package / "source", HOSTS_DIR=self.package / "hosts"),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.guard = patch.object(adapter, "_guard_writes")
        self.guard.start()
        self.addCleanup(self.guard.stop)
        for stale in (self.package / "hosts").glob("*.json"):
            stale.unlink()
        save(self.base / "config/client-map.json", {
            "schema": "ai-client-map/v1",
            "platforms": ["codex"],
            "clients": [
                {"client": "foo", "platform": "codex", "dispatch": "delegated",
                 "status": "active", "displayName": "Foo"},
                {"client": "bar", "platform": "codex", "dispatch": "delegated",
                 "status": "active", "displayName": "Bar"},
            ],
        })
        save(self.package / "hosts/foo.json", descriptor("foo", ".foo/skills"))
        save(self.package / "hosts/bar.json", descriptor("bar", ".bar/skills"))
        self.seal()

    def seal(self):
        lines = []
        for path in sorted(self.package.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.package).as_posix()
            if rel == "SHA256SUMS" or "__pycache__" in path.parts:
                continue
            lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + rel)
        save(self.package / "SHA256SUMS", ("\n".join(lines) + "\n").encode())

    def install(self, shell):
        plan = adapter.plan(shell)
        hashes = plan["to"]
        args = argparse.Namespace(
            shell=shell, rollback=False, overwrite_tamper=False, retire_shadows=False,
            source=hashes["sourceSha256"], renderer=hashes["rendererSha256"],
        )
        with patch.object(sys, "stdin", io.StringIO(json.dumps(plan))):
            return adapter._install(args)

    def primary_rows(self, doc):
        return {row["shellId"]: row for row in doc["rows"] if row["role"] == "primary"}

    def test_host_descriptor_edit_does_not_change_core_or_peer_shell(self):
        self.install("foo")
        self.install("bar")
        before = adapter._identity()
        rows = self.primary_rows(adapter.validate(["foo", "bar"]))
        self.assertEqual(rows["foo"]["status"], "in-sync")
        self.assertEqual(rows["bar"]["status"], "in-sync")

        doc = read(self.package / "hosts/foo.json")
        doc["reload"]["hint"] = doc["reload"]["hint"] + "（更新）"
        save(self.package / "hosts/foo.json", doc)
        self.seal()

        after = adapter._identity()
        self.assertEqual(before["coreRendererSha256"], after["coreRendererSha256"])
        self.assertEqual(before["rendererSha256"], after["rendererSha256"])
        self.assertNotEqual(before["packageSha256"], after["packageSha256"])
        rows = self.primary_rows(adapter.validate(["foo", "bar"]))
        self.assertEqual(rows["bar"]["status"], "in-sync")
        self.assertEqual(rows["foo"]["status"], "stale-upstream")
        self.assertEqual(rows["foo"]["descriptorSha256"], adapter._descriptor_sha(read(self.package / "hosts/foo.json")))

    def test_test_file_edit_keeps_both_shells_in_sync(self):
        self.install("foo")
        self.install("bar")
        before = adapter._identity()
        save(self.package / "tests/test_probe_created.py", b"# probe\n")
        self.seal()
        after = adapter._identity()
        self.assertEqual(before["coreRendererSha256"], after["coreRendererSha256"])
        self.assertNotEqual(before["packageSha256"], after["packageSha256"])
        rows = self.primary_rows(adapter.validate(["foo", "bar"]))
        self.assertEqual(rows["foo"]["status"], "in-sync")
        self.assertEqual(rows["bar"]["status"], "in-sync")

    def test_source_edit_flips_both_shells_to_stale_upstream(self):
        self.install("foo")
        self.install("bar")
        before = adapter._identity()
        rules = self.package / "source/entry-rules.md"
        save(rules, rules.read_bytes() + "测试用新规则。\n".encode())
        self.seal()
        after = adapter._identity()
        self.assertNotEqual(before["coreRendererSha256"], after["coreRendererSha256"])
        rows = self.primary_rows(adapter.validate(["foo", "bar"]))
        self.assertEqual(rows["foo"]["status"], "stale-upstream")
        self.assertEqual(rows["bar"]["status"], "stale-upstream")

    def test_validate_only_scopes_rows_budget_and_exit_code(self):
        self.install("foo")
        self.install("bar")
        save(self.base / ".bar/skills/wf/SKILL.md", b"tampered\n")

        full = adapter.validate()
        rows = self.primary_rows(full)
        self.assertEqual(rows["bar"]["status"], "local-tamper")
        self.assertFalse(full["ok"])

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = adapter.main(["validate", "--only", "foo"])
        out = json.loads(buffer.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(out["scope"], ["foo"])
        self.assertTrue(out["ok"])
        self.assertEqual(set(self.primary_rows(out)), {"foo"})
        self.assertEqual(set(out["descriptors"]), {"foo"})
        self.assertEqual(set(out["receipts"]), {"foo"})
        self.assertTrue(all(shell["shellId"] == "foo" for shell in out["budget"]["shells"]))
        self.assertEqual(out["budget"]["architectureManager"], [])

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = adapter.main(["validate", "--only", "foo,bar"])
        out = json.loads(buffer.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(out["scope"], ["foo", "bar"])
        self.assertFalse(out["ok"])

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = adapter.main(["validate", "--only", "unknown"])
        self.assertEqual(code, 2)
        self.assertIn("INVALID_REQUEST", buffer.getvalue())

    def test_plan_scopes_budget_and_ignores_unrelated_descriptor_drift(self):
        self.install("foo")
        calls = []
        original = adapter._budget_report

        def spy(descriptors, *args, **kwargs):
            ids = [item["shellId"] for item in descriptors]
            calls.append(ids)
            if "bar" in ids:
                raise adapter.ProjectorError("CONTEXT_BUDGET_EXCEEDED", "bar over budget")
            return original(descriptors, *args, **kwargs)

        with patch.object(adapter, "_budget_report", side_effect=spy):
            view = adapter.plan("foo")
        self.assertEqual(view["shellId"], "foo")
        self.assertTrue(calls and all(ids == ["foo"] for ids in calls))

        with patch.object(adapter, "_budget_report", side_effect=spy):
            with self.assertRaises(adapter.ProjectorError) as ctx:
                adapter.plan("bar")
        self.assertEqual(ctx.exception.code, "CONTEXT_BUDGET_EXCEEDED")

        save(self.package / "hosts/bar.json", b"{not valid json")
        self.seal()
        view = adapter.plan("foo")
        self.assertEqual(view["shellId"], "foo")
        with self.assertRaises(adapter.ProjectorError):
            adapter.plan("bar")

    def test_legacy_receipt_is_stale_upstream_not_local_tamper(self):
        self.install("foo")
        legacy_full = hashlib.sha256(b"legacy-full-package-seal").hexdigest()
        receipt_path = self.home / ".foo/harness-adapters/receipt.json"
        receipt = read(receipt_path)
        receipt["rendererSha256"] = legacy_full
        save(receipt_path, receipt)
        for entry in ("wf", "wfa", "wfat"):
            path = self.base / ".foo/skills" / entry / "SKILL.md"
            lines = path.read_text(encoding="utf-8").splitlines()
            rewritten = []
            for line in lines:
                if line.startswith("coreRendererSha256: ") or line.startswith("descriptorSha256: "):
                    continue
                if line.startswith("rendererSha256: "):
                    line = "rendererSha256: " + legacy_full
                rewritten.append(line)
            path.write_bytes(("\n".join(rewritten) + "\n").encode("utf-8"))
        rows = self.primary_rows(adapter.validate(["foo"]))
        self.assertEqual(rows["foo"]["status"], "stale-upstream")

    def test_sunmao_rollback_slot_accepted_and_control_default(self):
        doc = read(self.package / "hosts/foo.json")
        doc["rollbackSlot"] = {"root": "repo", "path": ".sunmao/backup/harness-shell-vault/foo"}
        save(self.package / "hosts/foo.json", doc)
        self.seal()
        self.assertEqual(adapter._descriptor("foo")["rollbackSlot"]["root"], "repo")
        self.assertEqual(adapter._am_control(), adapter.AM_CONTROL)
        save(self.base / "config/harness-control.json", {
            "shellId": "architecture-manager",
            "platform": "architecture-manager",
            "dispatch": "control-only",
            "root": "repo",
            "path": "architecture-manager/src/runtime/entry-skills",
            "artifacts": ["wf/SKILL.md", "wfa/SKILL.md", "wfat/SKILL.md"],
        })
        self.assertEqual(adapter._am_control()["path"], "architecture-manager/src/runtime/entry-skills")


if __name__ == "__main__":
    unittest.main()
