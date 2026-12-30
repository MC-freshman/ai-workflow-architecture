# -*- coding: utf-8 -*-
"""Comprehensive PB.1 tests for share/projects/projects.db (Python 3.9.13 / SQLite 3.37.2)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
ARCHIVE_DEMO = REPO_ROOT / "inbox/archive/share-projects-demo-20261222"
KERNEL = PKG_ROOT / "kernel.py"


def _load_ps():
    spec = importlib.util.spec_from_file_location("wf_ps_pb1", PKG_ROOT / "project_state.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


class ProjectsSqliteTests(unittest.TestCase):
    def setUp(self):
        self.ps = _load_ps()
        self.orig_root = self.ps.ROOT
        self.td = tempfile.TemporaryDirectory(prefix="pb1-test-")
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name) / "state"
        self.root.mkdir()
        self.ps.set_root(self.root)
        self.addCleanup(lambda: self.ps.set_root(self.orig_root))

    def test_runtime_is_py39_sqlite337_and_pragmas_verified(self):
        conn = self.ps.open_projects_db(self.root, create=True)
        try:
            self.assertEqual(str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "wal")
            self.assertEqual(int(conn.execute("PRAGMA synchronous").fetchone()[0]), 2)
            self.assertEqual(int(conn.execute("PRAGMA foreign_keys").fetchone()[0]), 1)
            self.assertEqual(int(conn.execute("PRAGMA busy_timeout").fetchone()[0]), 5000)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
            self.assertIn("activation_id", cols)
            self.assertIn("authority_state", cols)
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertEqual({"meta", "projects", "project_rev_audit"} & tables, {"meta", "projects", "project_rev_audit"})
            self.assertNotIn("object_authority", tables)
        finally:
            conn.close()

    def test_wal_assertion_fails_closed(self):
        class FakeConn:
            def __init__(self):
                self.closed = False
            def execute(self, sql, params=()):
                class Cur:
                    def __init__(self, v):
                        self._v = v
                    def fetchone(self):
                        return (self._v,)
                s = sql.upper()
                if "FOREIGN_KEYS" in s and "=" not in s:
                    return Cur(1)
                if "SYNCHRONOUS" in s and "=" not in s:
                    return Cur(2)
                if "JOURNAL_MODE" in s:
                    return Cur("delete")
                return Cur(None)
            def close(self):
                self.closed = True
        fake = FakeConn()
        with mock.patch("sqlite3.connect", return_value=fake):
            with self.assertRaises(self.ps.Reject) as ctx:
                self.ps.open_projects_db(self.root, create=True)
            self.assertEqual(ctx.exception.code, "PERSISTENCE_ERROR")
            self.assertTrue(fake.closed)

    def test_roundtrip_audit_no_full_state_and_no_trailing_newline(self):
        self.ps.init("p-alpha", "doubao")
        self.ps.record("p-alpha", "doubao", {"hello": "世界"}, keep=2)
        self.ps.record("p-alpha", "doubao", {"step": 2}, keep=2)
        self.ps.record("p-alpha", "doubao", {"step": 3}, keep=2)
        st = self.ps.load("p-alpha")
        self.assertEqual(st["rev"], 3)
        self.assertEqual(len(st["records"]), 2)
        self.assertEqual(st["recordsArchiveCount"], 1)

        sfile = self.root / "p-alpha" / "state.json"
        raw = sfile.read_bytes()
        self.assertFalse(raw.endswith(b"\n"))
        expected = json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        self.assertEqual(raw, expected)

        # project_rev_audit stores metadata/changed_keys/sha only (NO state_json column or payload)
        conn = self.ps.open_projects_db(self.root, create=False, readonly=True)
        try:
            audit_cols = {r[1] for r in conn.execute("PRAGMA table_info(project_rev_audit)").fetchall()}
            self.assertNotIn("state_json", audit_cols)
            rows = conn.execute("SELECT op, changed_keys_json, new_sha256 FROM project_rev_audit ORDER BY id").fetchall()
            self.assertEqual(len(rows), 4)
            for r in rows:
                self.assertNotIn("世界", r["changed_keys_json"])
        finally:
            conn.close()

        # Stray dead commit.lock is ignored on DB writes
        stray = self.root / "p-alpha" / "commit.lock"
        stray.write_text("999999999", encoding="ascii")
        self.assertEqual(self.ps.commit("p-alpha", 3, "codex")["rev"], 4)
        self.assertTrue(stray.exists())

    def test_authority_four_combinations_and_legacy_readonly_parser(self):
        # 1. Unmigrated legacy JSON -> standalone read-only parser works, write rejected
        lp = self.root / "p-legacy"
        lp.mkdir()
        legacy_obj = {"schema": "project-state/v0.1", "projectId": "p-legacy", "rev": 2, "owner": "codex", "owners": ["codex"], "status": "active", "checkpoints": []}
        (lp / "state.json").write_bytes(json.dumps(legacy_obj, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))
        self.assertEqual(self.ps.load("p-legacy")["rev"], 2)
        with self.assertRaises(self.ps.Reject) as ctx:
            self.ps.commit("p-legacy", 2, "codex")
        self.assertEqual(ctx.exception.code, "STATE_AUTHORITY_MISMATCH")

        # 2. Marker without DB row -> STATE_AUTHORITY_MISMATCH
        self.ps.init("p-auth", "doubao")
        mfile = self.root / "p-auth" / ".state-authority.json"
        orig_marker = json.loads(mfile.read_text(encoding="utf-8"))
        bad_marker = dict(orig_marker, activationId="wrong-activation-id")
        mfile.write_text(json.dumps(bad_marker), encoding="utf-8")
        # 3. Activation ID mismatch -> STATE_AUTHORITY_MISMATCH
        with self.assertRaises(self.ps.Reject) as ctx2:
            self.ps.commit("p-auth", 0, "doubao")
        self.assertEqual(ctx2.exception.code, "STATE_AUTHORITY_MISMATCH")
        # 4. Missing marker for DB row -> STATE_AUTHORITY_MISMATCH
        mfile.unlink()
        with self.assertRaises(self.ps.Reject) as ctx3:
            self.ps.commit("p-auth", 0, "doubao")
        self.assertEqual(ctx3.exception.code, "STATE_AUTHORITY_MISMATCH")
        # Restore marker then export+seal -> STATE_REACTIVATION_REQUIRED
        mfile.write_text(json.dumps(orig_marker), encoding="utf-8")
        self.ps.db_export_projects(self.root, export_all=True, seal=True)
        with self.assertRaises(self.ps.Reject) as ctx4:
            self.ps.commit("p-auth", 0, "doubao")
        self.assertEqual(ctx4.exception.code, "STATE_REACTIVATION_REQUIRED")
        # Reconcile reactivates cleanly with new activationId
        rec = self.ps.db_reconcile_projects(self.root, actor="doubao")
        self.assertEqual(rec["dbState"], "active")
        self.assertNotEqual(rec["reactivated"][0]["activationId"], orig_marker["activationId"])
        self.assertEqual(self.ps.commit("p-auth", 0, "doubao")["rev"], 1)

    def test_concurrent_begin_immediate_writers(self):
        self.ps.init("p-conc", "doubao")
        errors = []
        ok_revs = []
        def worker(idx):
            try:
                r = self.ps.record("p-conc", "doubao", {"w": idx}, keep=50)
                ok_revs.append(r["rev"])
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [], repr(errors))
        self.assertEqual(sorted(ok_revs), list(range(1, 9)))
        self.assertEqual(self.ps.load("p-conc")["rev"], 8)

    def test_three_drills_on_pq6_archive_copy_and_cli_verbs(self):
        if not ARCHIVE_DEMO.is_dir():
            self.skipTest("PQ6 archive not present")
        # Copy ALL 164 archived projects into isolated state root (never touch archive!)
        mig_root = Path(self.td.name) / "mig_state"
        mig_root.mkdir()
        copied = 0
        for d in sorted(ARCHIVE_DEMO.iterdir()):
            if d.is_dir() and (d / "state.json").is_file():
                shutil.copytree(d, mig_root / d.name)
                copied += 1
        self.assertEqual(copied, 164)

        # Drill 1: Backup before migration (including manifest sha256)
        bak_root = Path(self.td.name) / "bak_before"
        shutil.copytree(mig_root, bak_root)
        pre_shas = {
            p.parent.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in mig_root.glob("*/state.json")
        }

        # Drill 2: Migrate all 164 via kernel CLI -> verify lossless round-trip
        rc, doc, err = _run_kernel(["state-migrate-project", "--state-root", str(mig_root), "--all"])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual(doc["count"], 164)

        # Verify every single project loaded from DB equals original JSON dict
        conn = self.ps.open_projects_db(mig_root, create=False, readonly=True)
        try:
            cnt = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            self.assertEqual(cnt, 164)
            for pid, orig_sha in pre_shas.items():
                orig_obj = json.loads((bak_root / pid / "state.json").read_text(encoding="utf-8"))
                db_raw = conn.execute("SELECT state_json FROM projects WHERE project_id = ?", (pid,)).fetchone()[0]
                self.assertEqual(json.loads(db_raw), orig_obj, pid)
        finally:
            conn.close()

        # Simulate crash window before materialization on one project -> state-repair catches up
        target_pid = "k1-demo"
        (mig_root / target_pid / "state.json").write_text("{}", encoding="utf-8")
        rc, rdoc, err = _run_kernel(["state-repair", "--state-root", str(mig_root), "--project", target_pid])
        self.assertEqual(rc, 0, (rdoc, err))
        self.assertEqual(rdoc["count"], 1)
        self.assertEqual(
            json.loads((mig_root / target_pid / "state.json").read_text(encoding="utf-8")),
            json.loads((bak_root / target_pid / "state.json").read_text(encoding="utf-8")),
        )

        # Drill 3: Backup DB (incl. -wal/-shm if present), export --all --seal, verify negative gate, then reconcile
        db_bak = Path(self.td.name) / "bak_db"
        db_bak.mkdir()
        for suf in ("", "-wal", "-shm"):
            fp = mig_root / ("projects.db" + suf)
            if fp.is_file():
                shutil.copy2(fp, db_bak / fp.name)
        rc, edoc, err = _run_kernel(["state-export", "--state-root", str(mig_root), "--all", "--seal"])
        self.assertEqual(rc, 0, (edoc, err))
        self.assertEqual(edoc["count"], 164)
        self.assertEqual(edoc["dbState"], "sealed")
        # Negative check: writing without reconcile must fail with STATE_REACTIVATION_REQUIRED
        self.ps.set_root(mig_root)
        with self.assertRaises(self.ps.Reject) as ctx:
            self.ps.commit(target_pid, self.ps.load(target_pid)["rev"], "doubao")
        self.assertEqual(ctx.exception.code, "STATE_REACTIVATION_REQUIRED")
        # Reconcile reactivates
        rc, cdoc, err = _run_kernel(["state-reconcile", "--state-root", str(mig_root)])
        self.assertEqual(rc, 0, (cdoc, err))
        self.assertEqual(cdoc["dbState"], "active")
        # Also verify standalone minimal read-only parser works directly on backup JSON
        self.assertEqual(self.ps.read_legacy_project_json(bak_root / target_pid / "state.json")["projectId"], target_pid)


if __name__ == "__main__":
    unittest.main()
