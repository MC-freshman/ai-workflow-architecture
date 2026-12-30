# -*- coding: utf-8 -*-
"""Tests for #142 P0-7b: inflight-query (scope/embedded/DB<->disk reconciliation) and store-gc."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
KERNEL = PKG_ROOT / "kernel.py"
sys.path.insert(0, str(REPO_ROOT / "tool" / "wf-runner"))
import resource_store  # noqa: E402


def _run_kernel(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-B", str(KERNEL)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    out = p.stdout.strip()
    doc = json.loads(out.splitlines()[-1]) if out else {}
    return p.returncode, doc, p.stderr


def _seal(root: Path) -> str:
    rows = []
    for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(root).as_posix()):
        if p.is_file() and p != root / "SHA256SUMS":
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            rows.append(f"{h}  {p.relative_to(root).as_posix()}")
    data = ("\n".join(rows) + "\n").encode("utf-8")
    (root / "SHA256SUMS").write_bytes(data)
    return hashlib.sha256(data).hexdigest()


class InflightAndStoreGcTests(unittest.TestCase):
    def setUp(self):
        self.base = REPO_ROOT / "doubao" / "runtime" / "tmp" / "p0-7b-test"
        if self.base.exists():
            resource_store.rmtree_readonly(self.base)
        self.runs = self.base / "runs"
        self.state = self.base / "state"
        self.store = self.base / "store"
        self.runs.mkdir(parents=True)
        self.state.mkdir(parents=True)

        # Materialize two fake trees into store (parent + orphan)
        src_p = self.base / "src-parent"
        src_p.mkdir()
        (src_p / "manifest.json").write_text('{"id":"team-alpha"}', encoding="utf-8")
        self.p_sha = _seal(src_p)
        resource_store.materialize_tree(self.store, "workflow", "team-alpha", src_p, self.p_sha)

        src_o = self.base / "src-orphan"
        src_o.mkdir()
        (src_o / "manifest.json").write_text('{"id":"team-old"}', encoding="utf-8")
        self.o_sha = _seal(src_o)
        resource_store.materialize_tree(self.store, "workflow", "team-old", src_o, self.o_sha)

    def tearDown(self):
        if self.base.exists():
            resource_store.rmtree_readonly(self.base)

    def _write_run(self, rid, lock, status):
        rd = self.runs / rid
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "run-lock.json").write_text(json.dumps(lock), encoding="utf-8")
        (rd / "state.json").write_text(json.dumps({"runId": rid, "status": status}), encoding="utf-8")

    def _init_db(self, rows):
        db = self.state / "platform.db"
        conn = sqlite3.connect(str(db))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS run_state (run_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, "
            "state_sha256 TEXT NOT NULL, state_rev INTEGER NOT NULL, last_seq INTEGER NOT NULL)"
        )
        for rid, st in rows:
            sjson = json.dumps({"runId": rid, "status": st})
            conn.execute(
                "INSERT OR REPLACE INTO run_state VALUES (?, ?, ?, 1, 1)",
                (rid, sjson, hashlib.sha256(sjson.encode()).hexdigest()),
            )
        conn.commit()
        conn.close()

    def test_scope_global_vs_embedded_and_db_disk_mismatch_and_gc(self):
        iso_parent = {
            "schema": "ai-resource-isolation/v1", "mode": "platform-store-tree",
            "hashAlgo": "sha256", "rootResources": [{"kind": "workflow", "id": "team-alpha", "sha256": self.p_sha}],
        }
        iso_orphan = {
            "schema": "ai-resource-isolation/v1", "mode": "platform-store-tree",
            "hashAlgo": "sha256", "rootResources": [{"kind": "workflow", "id": "team-old", "sha256": self.o_sha}],
        }
        self._write_run("g-1", {
            "runId": "g-1", "selection": {}, "resources": [{"kind": "agent", "id": "coder", "sha256": "1" * 64}],
            "execution": {"x-resourceIsolation": iso_orphan},
        }, "succeeded")
        self._write_run("c-1", {
            "runId": "c-1",
            "selection": {"x-embeddedParent": {"kind": "workflow", "id": "team-alpha", "sha256": self.p_sha}},
            "resources": [{"kind": "agent", "id": "coder", "sha256": "2" * 64}],
            "execution": {"x-resourceIsolation": iso_parent},
        }, "running")
        self._write_run("g-2", {
            "runId": "g-2", "selection": {}, "resources": [{"kind": "agent", "id": "coder", "sha256": "3" * 64}],
            "execution": {},
        }, "running")
        self._init_db([("g-1", "succeeded"), ("c-1", "running"), ("g-2", "running")])

        # --scope global excludes embedded c-1
        rc, doc, err = _run_kernel(["inflight-query", "--end", "doubao", "--kind", "agent", "--id", "coder", "--scope", "global", "--runs-root", str(self.runs)])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual([r["runId"] for r in doc["runs"]], ["g-2"])
        self.assertFalse(doc["runs"][0]["isolated"])

        # --scope embedded matches c-1 with isolated=True & storeOk=True
        rc, doc, err = _run_kernel(["inflight-query", "--end", "doubao", "--kind", "agent", "--id", "coder", "--scope", "embedded", "--embedded-parent", "team-alpha", "--runs-root", str(self.runs)])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual([r["runId"] for r in doc["runs"]], ["c-1"])
        self.assertTrue(doc["runs"][0]["isolated"])
        self.assertTrue(doc["runs"][0]["storeOk"])

        # --scope embedded by parent team id matches c-1
        rc, doc, _ = _run_kernel(["inflight-query", "--end", "doubao", "--kind", "workflow", "--id", "team-alpha", "--scope", "embedded", "--runs-root", str(self.runs)])
        self.assertEqual(rc, 0, doc)
        self.assertEqual([r["runId"] for r in doc["runs"]], ["c-1"])

        # store-gc dry-run with --prune-terminal retains team-alpha (child non-terminal) and flags team-old
        rc, doc, err = _run_kernel(["store-gc", "--end", "doubao", "--runs-root", str(self.runs), "--prune-terminal"])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual(doc["mode"], "dry-run")
        self.assertEqual([k["id"] for k in doc["kept"]], ["team-alpha"])
        self.assertTrue(any("team-old" in c for c in doc["candidates"]), doc)

        # store-gc --apply removes team-old while keeping team-alpha intact
        rc, doc, err = _run_kernel(["store-gc", "--end", "doubao", "--runs-root", str(self.runs), "--prune-terminal", "--apply"])
        self.assertEqual(rc, 0, (doc, err))
        self.assertFalse((self.store / "items" / "workflow" / "team-old" / self.o_sha).exists())
        self.assertTrue((self.store / "items" / "workflow" / "team-alpha" / self.p_sha).is_dir())

        # Reverse orphan in DB (db-run-missing-lock) blocks BOTH inflight-query AND store-gc (no --force!)
        self._init_db([("g-1", "succeeded"), ("c-1", "running"), ("g-2", "running"), ("ghost-1", "running")])
        rc, doc, _ = _run_kernel(["inflight-query", "--end", "doubao", "--kind", "agent", "--id", "coder", "--runs-root", str(self.runs)])
        self.assertEqual(rc, 1, doc)
        self.assertFalse(doc["ok"])
        self.assertTrue(any(m["kind"] == "db-run-missing-lock" and m["runId"] == "ghost-1" for m in doc["mismatches"]), doc)

        rc_gc, doc_gc, _ = _run_kernel(["store-gc", "--end", "doubao", "--runs-root", str(self.runs), "--apply"])
        self.assertEqual(rc_gc, 1, doc_gc)
        self.assertFalse(doc_gc["ok"])

        # Escaping --runs-root rejected
        rc_esc, doc_esc, _ = _run_kernel(["inflight-query", "--end", "doubao", "--kind", "workflow", "--id", "x", "--runs-root", str(REPO_ROOT / "codex" / "runtime" / "runs")])
        self.assertEqual(rc_esc, 1, doc_esc)


if __name__ == "__main__":
    unittest.main()
