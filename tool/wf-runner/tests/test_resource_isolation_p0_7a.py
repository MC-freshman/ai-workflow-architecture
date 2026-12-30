# -*- coding: utf-8 -*-
"""Tests for #142 P0-7a: platform store tree, strict bidirectional SHA256SUMS, and zero live fallback."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

RUNNER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = RUNNER_ROOT.parents[1]
if str(RUNNER_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNNER_ROOT))
if str(RUNNER_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(RUNNER_ROOT / "src"))

import resource_store  # noqa: E402
from engine_src import helpers_context, helpers_plan  # noqa: E402
from runtime_core import Rejected  # noqa: E402


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _seal(root: Path) -> str:
    rows = []
    for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(root).as_posix()):
        if p.is_file() and p != root / "SHA256SUMS":
            rows.append(f"{_sha_bytes(p.read_bytes())}  {p.relative_to(root).as_posix()}")
    data = ("\n".join(rows) + "\n").encode("utf-8")
    (root / "SHA256SUMS").write_bytes(data)
    return _sha_bytes(data)


def _make_pkg(root: Path, manifest: dict, extra: dict[str, bytes] | None = None) -> str:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for rel, content in (extra or {}).items():
        fp = root / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(content)
    return _seal(root)


class ResourceIsolationP07aTests(unittest.TestCase):
    def test_x_fields_registered(self):
        xf = json.loads((REPO_ROOT / "tool" / "_registry" / "x-fields.json").read_text(encoding="utf-8"))
        self.assertIn("x-resourceIsolation", xf["fields"])
        self.assertIn("x-embeddedParent", xf["fields"])

    def test_strict_bidirectional_verifier_rejects_all_anomalies(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td) / "pkg"
            sums_sha = _make_pkg(pkg, {"id": "p1"}, {"a.txt": b"hello\n"})
            self.assertEqual(resource_store.verify_tree_strict(pkg, sums_sha), sums_sha)

            # Unlisted extra file rejected (even .pyc or stray note)
            (pkg / "extra.txt").write_text("oops", encoding="utf-8")
            with self.assertRaises(ValueError):
                resource_store.verify_tree_strict(pkg, sums_sha)
            (pkg / "extra.txt").unlink()

            # Missing file rejected
            (pkg / "a.txt").unlink()
            with self.assertRaises(ValueError):
                resource_store.verify_tree_strict(pkg, sums_sha)
            (pkg / "a.txt").write_bytes(b"hello\n")

            # Tampered byte rejected
            (pkg / "a.txt").write_bytes(b"HELLX\n")
            with self.assertRaises(ValueError):
                resource_store.verify_tree_strict(pkg, sums_sha)
            (pkg / "a.txt").write_bytes(b"hello\n")

            # Casefold collision rejected
            h = _sha_bytes(b"hello\n")
            hm = _sha_bytes((pkg / "manifest.json").read_bytes())
            (pkg / "SHA256SUMS").write_text(f"{h}  a.txt\n{h}  A.txt\n{hm}  manifest.json\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                resource_store.verify_tree_strict(pkg)

            # Path segment validation
            for bad in ("../x", "a/b", "CON", "foo.", "foo ", "a:b"):
                with self.assertRaises(ValueError):
                    resource_store.validate_segment(bad)

    def test_materialize_readonly_reuse_and_corrupt_target_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            plat = base / "doubao"
            runs = plat / "runtime" / "tmp" / "case1" / "runs"
            runs.mkdir(parents=True)
            store = resource_store.store_root_for_runs_root(runs, plat)
            self.assertEqual(store, (plat / "runtime" / "tmp" / "case1" / "store").resolve())

            # Escaping platform runtime rejected
            with self.assertRaises(ValueError):
                resource_store.store_root_for_runs_root(base / "outside" / "runs", plat)

            src = base / "live" / "team-demo"
            sha = _make_pkg(src, {"id": "team-demo"}, {"workflow.md": b"v1\n"})
            dest, got_sha = resource_store.materialize_tree(store, "workflow", "team-demo", src)
            self.assertEqual(got_sha, sha)
            self.assertTrue((dest / "workflow.md").is_file())
            # Read-only bit set
            self.assertFalse(os.stat(dest / "workflow.md").st_mode & stat.S_IWRITE)

            # Reuse when already materialized
            dest2, got_sha2 = resource_store.materialize_tree(store, "workflow", "team-demo", src, expected_sha256=sha)
            self.assertEqual(dest2, dest)
            self.assertEqual(got_sha2, sha)

            # Corrupt existing store tree -> MUST fail closed (never overwrite or fallback)
            os.chmod(dest / "workflow.md", stat.S_IWRITE | stat.S_IREAD)
            (dest / "workflow.md").write_bytes(b"corrupt\n")
            with self.assertRaises(ValueError):
                resource_store.materialize_tree(store, "workflow", "team-demo", src, expected_sha256=sha)

            # rmtree_readonly cleans up read-only dirs cleanly
            resource_store.rmtree_readonly(store)
            self.assertFalse(store.exists())

    def test_isolation_metadata_no_downgrade_and_embedded_survives_live_reseal(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            plat = base / "doubao"
            runs = plat / "runtime" / "tmp" / "case2" / "runs"
            runs.mkdir(parents=True)
            store = resource_store.store_root_for_runs_root(runs, plat)

            # Absent -> None (legacy path)
            self.assertIsNone(resource_store.validate_isolation_meta({"execution": {}}))
            # Present but invalid -> ValueError (NO downgrade!)
            for bad in (None, {}, {"schema": "wrong", "mode": "platform-store-tree", "hashAlgo": "sha256", "rootResources": []}):
                with self.assertRaises(ValueError):
                    resource_store.validate_isolation_meta({"execution": {"x-resourceIsolation": bad}})

            # Build parent team with embedded agent + skill
            parent_live = base / "live" / "team-alpha"
            skill_live = parent_live / "agents" / "coder" / "skills" / "sk1"
            wf_live = parent_live / "agents" / "coder" / "workflow"
            _make_pkg(skill_live, {"id": "sk1", "entry": "SKILL.md"}, {"SKILL.md": b"original skill\n"})
            _make_pkg(wf_live, {"id": "coder-main"}, {"workflow.md": b"wf\n"})
            _make_pkg(parent_live / "agents" / "coder", {"id": "coder"}, {"prompt.md": b"p\n"})
            parent_sha = _make_pkg(parent_live, {"id": "team-alpha"})

            p_store, _ = resource_store.materialize_tree(store, "workflow", "team-alpha", parent_live, expected_sha256=parent_sha)
            # In-place reseal live tree!
            _make_pkg(skill_live, {"id": "sk1", "entry": "SKILL.md"}, {"SKILL.md": b"NEW RESEALED SKILL\n"})
            _make_pkg(parent_live / "agents" / "coder", {"id": "coder"}, {"prompt.md": b"NEW\n"})
            _make_pkg(parent_live, {"id": "team-alpha"})

            lock = {
                "selection": {
                    "agent": "agent:coder",
                    "workflow": "workflow:coder-main",
                    "runner": "runner:wf-runner",
                    "environment": [],
                    "x-embeddedParent": {"kind": "workflow", "id": "team-alpha", "sha256": parent_sha},
                },
                "resources": [
                    {"kind": "workflow", "id": "team-alpha", "sha256": parent_sha},
                    {"kind": "skill", "id": "sk1", "sha256": resource_store.sha256_file(p_store / "agents" / "coder" / "skills" / "sk1" / "SHA256SUMS")},
                ],
                "execution": {
                    "x-resourceIsolation": {
                        "schema": "ai-resource-isolation/v1",
                        "mode": "platform-store-tree",
                        "hashAlgo": "sha256",
                        "rootResources": [{"kind": "workflow", "id": "team-alpha", "sha256": parent_sha}],
                    }
                },
            }
            eng = SimpleNamespace(runs=runs, config={"platformRoot": str(plat), "toolRoot": str(base / "live"), "agentRoot": str(base / "live")})
            resolved_sk = helpers_plan._lock_resource_root(eng, lock, "skill", "sk1")
            self.assertEqual((resolved_sk / "SKILL.md").read_bytes(), b"original skill\n")

            # Mismatched x-embeddedParent.sha256 fails closed
            bad_lock = json.loads(json.dumps(lock))
            bad_lock["selection"]["x-embeddedParent"]["sha256"] = "0" * 64
            with self.assertRaises(Rejected) as ctx:
                helpers_plan._lock_resource_root(eng, bad_lock, "skill", "sk1")
            self.assertEqual(ctx.exception.code, "HASH_MISMATCH")

            # reference_reader.py derives store strictly from on-disk run-lock location
            run_dir = runs / "child-1"
            run_dir.mkdir()
            lock["runRoot"] = str(run_dir)
            lock_path = run_dir / "run-lock.json"
            lock_path.write_text(json.dumps(lock), encoding="utf-8")
            receipt = run_dir / "rr-receipt.json"
            proc = subprocess.run(
                [
                    sys.executable, "-B", str(RUNNER_ROOT / "reference_reader.py"),
                    "--run-lock", str(lock_path),
                    "--resource-kind", "skill", "--resource-id", "sk1",
                    "--path", "SKILL.md", "--start", "1", "--end", "1",
                    "--receipt", str(receipt),
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "original skill")

            resource_store.rmtree_readonly(store)


if __name__ == "__main__":
    unittest.main()
