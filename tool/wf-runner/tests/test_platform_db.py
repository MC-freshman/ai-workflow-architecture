# -*- coding: utf-8 -*-
"""Comprehensive PB.2a tests for wf-runner platform.db (Python 3.9.13 / SQLite 3.37.2)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
sys.path.insert(0, str(PKG_ROOT))

import engine as eng_mod  # noqa: E402
from cli import _resolve_config_paths  # noqa: E402
from runtime_core import Contracts, Rejected, event_for  # noqa: E402


class PlatformDbTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="pb2a-test-")
        self.addCleanup(self.td.cleanup)
        self.platform_root = Path(self.td.name) / "doubao"
        self.runs_root = self.platform_root / "runtime" / "runs"
        self.runs_root.mkdir(parents=True)
        self.c = Contracts(REPO_ROOT / "tool/runtime-contracts", REPO_ROOT / "tool/repo-lint")
        self.lock = {
            "schemaVersion": "ai-run-lock/v1.2",
            "recordType": "execution",
            "runId": "r-pb2a",
            "parentRunId": None,
            "platform": "doubao",
            "createdAt": "2026-12-24T00:00:00+00:00",
            "runRoot": str(self.runs_root / "r-pb2a"),
            "canonicalization": "sha256-cjson-safe-v1",
            "selection": {"agent": None, "workflow": "workflow:game-scope-check", "runner": "runner:wf-runner", "environment": []},
            "resources": [],
            "input": {"parameters": {}, "parametersSha256": self.c.hash({}), "files": [], "manifestSha256": self.c.hash([]), "snapshotSha256": "0" * 64},
            "execution": {"maxParallel": 1, "resume": False, "stages": []},
        }

    def _make_store(self, run_id="r-pb2a", owner_end="doubao", fault=None):
        rdir = self.runs_root / run_id
        rdir.mkdir(parents=True, exist_ok=True)
        return eng_mod.PlatformStore(rdir, self.c, self.runs_root, owner_end, self.platform_root, fault=fault)

    def _initial_state(self, run_id="r-pb2a", lock=None):
        lk = lock or self.lock
        return {
            "schemaVersion": "ai-run-state/v1.1",
            "runId": run_id,
            "lockSha256": self.c.hash(lk),
            "stateRevision": 0,
            "lastEventSequence": 1,
            "lastEventSha256": "0" * 64,
            "status": "prepared",
            "outcome": "known",
            "stopRequested": False,
            "activeAttempt": None,
            "completed": [],
            "managedProcesses": [],
            "finalOutput": [],
            "error": None,
            "updatedAt": "2026-12-24T00:00:00+00:00",
        }

    def _receipt(self, run_id, req_id, idem_key, events, op="next", ok=True, resp_state=None):
        req = {
            "schemaVersion": "ai-run-protocol/v1.2",
            "kind": "request",
            "requestId": req_id,
            "operation": op,
            "runId": run_id,
            "idempotencyKey": idem_key,
            "expectedStateRevision": 0,
            "payload": {},
        }
        resp = {
            "schemaVersion": "ai-run-protocol/v1.2",
            "kind": "response",
            "requestId": req_id,
            "operation": op,
            "runId": run_id,
            "ok": ok,
            "result": {"lockSha256": self.c.hash(self.lock), "state": resp_state, "task": None, "reason": "waiting"} if op == "next" else {"lockSha256": self.c.hash(self.lock), "state": resp_state},
        }
        return {
            "schemaVersion": "ai-run-transaction/v1.1",
            "transactionId": req_id,
            "platform": "doubao",
            "runId": run_id,
            "idempotencyKey": idem_key,
            "requestSha256": self.c.hash({k: v for k, v in req.items() if k != "requestId"}),
            "request": req,
            "phase": "committed",
            "effectBoundaryCrossed": False,
            "eventSequences": [e["sequence"] for e in events],
            "response": resp,
        }

    def test_db_location_pragmas_wal_fail_closed_and_owner_boundary(self):
        expected_db = self.platform_root / "runtime" / "state" / "platform.db"
        self.assertEqual(eng_mod.derive_platform_db_path(self.runs_root), expected_db.resolve())
        conn = eng_mod.open_platform_db(self.runs_root, "doubao", self.platform_root, create=True)
        try:
            self.assertEqual(str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "wal")
            self.assertEqual(int(conn.execute("PRAGMA synchronous").fetchone()[0]), 2)
            self.assertEqual(int(conn.execute("PRAGMA foreign_keys").fetchone()[0]), 1)
            self.assertEqual(int(conn.execute("PRAGMA busy_timeout").fetchone()[0]), 5000)
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertTrue({"meta", "events", "run_state", "receipts", "commits", "leases"}.issubset(tables))
            self.assertNotIn("object_authority", tables)
            rs_cols = {r[1] for r in conn.execute("PRAGMA table_info(run_state)").fetchall()}
            self.assertIn("activation_id", rs_cols)
            self.assertIn("authority_state", rs_cols)
        finally:
            conn.close()

        # Cross-end readonly access must fail with UNAUTHORIZED
        with self.assertRaises(Rejected) as ctx:
            eng_mod.open_platform_db(self.runs_root, "codex", self.platform_root, readonly=True)
        self.assertEqual(ctx.exception.code, "UNAUTHORIZED")

        # DB path inside runs_root must fail containment
        bad_runs = self.platform_root / "runtime" / "runs"
        with mock.patch.object(eng_mod, "derive_platform_db_path", return_value=bad_runs / "platform.db"):
            with self.assertRaises(Rejected) as ctx2:
                eng_mod.open_platform_db(bad_runs, "doubao", self.platform_root, create=True)
            self.assertEqual(ctx2.exception.code, "UNAUTHORIZED")

        # Non-WAL journal mode must fail closed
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
            with self.assertRaises(Rejected) as ctx3:
                eng_mod.open_platform_db(self.runs_root, "doubao", self.platform_root, create=True)
            self.assertEqual(ctx3.exception.code, "PERSISTENCE_ERROR")
            self.assertTrue(fake.closed)

    def test_exact_13_event_fields_no_pending_commit_and_controlled_receipt_upsert(self):
        store = self._make_store()
        store.write("run-lock.json", self.lock, exclusive=True)
        st = self._initial_state()
        ev = event_for(self.c, self.lock, st, None, "req-1", "prepared")
        rec_path = "transactions/" + self.c.hash("idem-1") + ".json"
        rec = self._receipt("r-pb2a", "req-1", "idem-1", [ev], op="next", resp_state=st)
        store.commit(None, st, [ev], rec, rec_path)

        # No pending-commit.json / commits/*.json written
        self.assertFalse((store.root / "pending-commit.json").exists())
        self.assertFalse((store.root / "commits").exists())
        # Event JSON has NO commitId inside JSON (exact 13 keys!)
        conn = eng_mod.open_platform_db(self.runs_root, "doubao", self.platform_root, readonly=True)
        try:
            row = conn.execute("SELECT commit_id, event_json FROM events WHERE run_id='r-pb2a'").fetchone()
            self.assertTrue(row["commit_id"])
            ev_obj = json.loads(row["event_json"])
            self.assertNotIn("commitId", ev_obj)
            self.assertEqual(len(ev_obj), 13)
        finally:
            conn.close()

        # Controlled UPSERT: same requestSha256 OK (fast v1.3 -claim enrichment)
        rec2 = dict(rec, effectBoundaryCrossed=True)
        store.write_receipt_upsert(rec_path, rec2)
        self.assertTrue(store.get_receipt("idem-1")["effectBoundaryCrossed"])

        # Different requestSha256 -> IDEMPOTENCY_CONFLICT
        rec_bad = dict(rec, requestSha256="f" * 64)
        with self.assertRaises(Rejected) as ctx:
            store.write_receipt_upsert(rec_path, rec_bad)
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_CONFLICT")

    def test_lease_fencing_pid_reuse_unknown_probe_and_expiry_ignored(self):
        store = self._make_store()
        store.write("run-lock.json", self.lock, exclusive=True)
        st0 = self._initial_state()
        ev0 = event_for(self.c, self.lock, st0, None, "req-0", "prepared")
        store.commit(None, st0, [ev0])

        # Acquire live lease epoch 1
        fence1 = store.acquire_executor_lease(ttl_seconds=0)
        self.assertEqual(fence1[1], 1)
        # Even though TTL=0 (expires_at already past), live PID+start_time STILL blocks takeover and reports live!
        self.assertTrue(store.has_live_executor_lease())
        with self.assertRaises(Rejected) as ctx:
            store.acquire_executor_lease()
        self.assertEqual(ctx.exception.code, "REVISION_CONFLICT")

        # Unknown PID liveness (None) fails closed
        with mock.patch.object(eng_mod, "probe_pid_alive", return_value=None):
            with self.assertRaises(Rejected) as ctx_u:
                store.acquire_executor_lease()
            self.assertEqual(ctx_u.exception.code, "REVISION_CONFLICT")

        # Simulate PID reuse (different holder_start_time) -> takeover bumps epoch to 2!
        with mock.patch.object(eng_mod, "get_process_start_time", return_value="999999999999"):
            fence2 = store.acquire_executor_lease()
        self.assertEqual(fence2[1], 2)
        self.assertNotEqual(fence2[0], fence1[0])

        # Stale fence1 commit fails with REVISION_CONFLICT + LEASE_LOST message
        st1 = dict(st0, status="running")
        ev1 = event_for(self.c, self.lock, st1, st0, "req-stale", "stage-claimed")
        with self.assertRaises(Rejected) as ctx_f:
            store.commit(st0, st1, [ev1], executor_fence=fence1)
        self.assertEqual(ctx_f.exception.code, "REVISION_CONFLICT")
        self.assertIn("LEASE_LOST", str(ctx_f.exception))
        store.release_executor_lease(fence2)

    def test_after_commit_before_snapshot_window_and_repair(self):
        hit = []
        def inject(point):
            if point == "after-commit-before-snapshot" and not hit:
                hit.append(point)
                raise RuntimeError("simulated crash before snapshot")
        store = self._make_store(fault=inject)
        store.write("run-lock.json", self.lock, exclusive=True)
        st0 = self._initial_state()
        ev0 = event_for(self.c, self.lock, st0, None, "req-0", "prepared")
        with self.assertRaises(RuntimeError):
            store.commit(None, st0, [ev0])

        # Disk state.json absent, BUT observe() reads fresh DB state with ZERO writes!
        self.assertFalse((store.root / "state.json").exists())
        self.assertEqual(store.observe()["stateRevision"], 0)
        self.assertFalse((store.root / "state.json").exists())

        # repair_platform_runs catches up disk snapshot and marker
        rep = eng_mod.repair_platform_runs(self.runs_root, "doubao", self.c, run_id="r-pb2a", platform_root=self.platform_root)
        self.assertEqual(rep["count"], 1)
        self.assertTrue((store.root / "state.json").is_file())
        self.assertTrue((store.root / "events.jsonl").is_file())
        self.assertTrue((store.root / ".state-authority.json").is_file())

    def test_concurrent_commits_only_one_wins_and_three_drills(self):
        store = self._make_store()
        store.write("run-lock.json", self.lock, exclusive=True)
        st0 = self._initial_state()
        ev0 = event_for(self.c, self.lock, st0, None, "req-0", "prepared")
        store.commit(None, st0, [ev0])

        outcomes = []
        def compete(idx):
            s = self._make_store()
            nxt = dict(st0, status="running")
            ev = event_for(self.c, self.lock, nxt, st0, f"req-c-{idx}", "stage-claimed")
            try:
                s.commit(st0, nxt, [ev])
                outcomes.append("ok")
            except Rejected as exc:
                outcomes.append(exc.code)
        ts = [threading.Thread(target=compete, args=(i,)) for i in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(outcomes.count("ok"), 1, outcomes)
        self.assertEqual(outcomes.count("REVISION_CONFLICT"), 3, outcomes)

        # Drill: export --seal -> negative write refuse (VERSION_CONFLICT) -> reconcile
        exp = eng_mod.export_platform_runs(self.runs_root, "doubao", self.c, export_all=True, seal=True, platform_root=self.platform_root)
        self.assertEqual(exp["dbState"], "sealed")
        cur = store.observe()
        nxt2 = dict(cur, status="stopped", stopRequested=True)
        ev2 = event_for(self.c, self.lock, nxt2, cur, "req-after-seal", "stopped")
        with self.assertRaises(Rejected) as ctx:
            store.commit(cur, nxt2, [ev2])
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")
        rec = eng_mod.reconcile_platform_runs(self.runs_root, "doubao", self.c, platform_root=self.platform_root)
        self.assertEqual(rec["dbState"], "active")
        store.commit(cur, nxt2, [ev2])
        self.assertEqual(store.observe()["status"], "stopped")

        # Drill: migrate legacy run JSON directory (with transaction receipt)
        leg_dir = self.runs_root / "r-leg"
        leg_dir.mkdir(parents=True)
        leg_lock = dict(self.lock, runId="r-leg", runRoot=str(leg_dir))
        leg_st = self._initial_state("r-leg", leg_lock)
        leg_ev = event_for(self.c, leg_lock, leg_st, None, "req-leg", "prepared")
        leg_rec = self._receipt("r-leg", "req-leg", "idem-leg", [leg_ev], op="next", resp_state=leg_st)
        (leg_dir / "run-lock.json").write_bytes(self.c.canonical(leg_lock) + b"\n")
        (leg_dir / "state.json").write_bytes(self.c.canonical(leg_st) + b"\n")
        (leg_dir / "events.jsonl").write_bytes(self.c.canonical(leg_ev) + b"\n")
        (leg_dir / "transactions").mkdir()
        (leg_dir / "transactions" / (self.c.hash("idem-leg") + ".json")).write_bytes(self.c.canonical(leg_rec) + b"\n")
        m = eng_mod.migrate_legacy_run(self.runs_root, "doubao", "r-leg", self.c, platform_root=self.platform_root)
        self.assertTrue(m["migrated"])
        self.assertEqual(m["events"], 1)
        self.assertEqual(m["receipts"], 1)

    def test_manager_readonly_inspector_compat_on_materialized_run(self):
        # Verify architecture-manager read-only inspectors parse our materialized run without touching manager code.
        # Since S-11, architecture-manager fails closed without config/client-map.json in the inspected workspace.
        cfg_dir = Path(self.td.name) / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / "config" / "client-map.json", cfg_dir / "client-map.json")
        store = self._make_store()
        store.write("run-lock.json", self.lock, exclusive=True)
        st0 = self._initial_state()
        ev0 = event_for(self.c, self.lock, st0, None, "req-0", "prepared")
        rec_path = "transactions/" + self.c.hash("idem-mgr") + ".json"
        rec = self._receipt("r-pb2a", "req-0", "idem-mgr", [ev0], op="next", resp_state=st0)
        store.commit(None, st0, [ev0], rec, rec_path)

        node_code = (
            "import { inspectRunDirectory, inspectRunTimeline, listPlatformRuns, listRunLedger } from './architecture-manager/src/domains/runs/runs.mjs';\n"
            "import { inspectRunGraph } from './architecture-manager/src/domains/runs/run-graph.mjs';\n"
            f"const runRoot = {json.dumps(str(store.root))};\n"
            f"const wsRoot = {json.dumps(str(self.td.name))};\n"
            "const d = inspectRunDirectory(runRoot);\n"
            "const lp = listPlatformRuns(wsRoot, 'doubao');\n"
            "const lg = listRunLedger(wsRoot);\n"
            "const t = inspectRunTimeline({ workspaceRoot: wsRoot, platformId: 'doubao', runId: 'r-pb2a' });\n"
            "const g = inspectRunGraph({ workspaceRoot: wsRoot, platformId: 'doubao', runId: 'r-pb2a' });\n"
            "if (!d || d.runId !== 'r-pb2a') throw new Error('bad inspectRunDirectory');\n"
            "if (lp.total !== 1) throw new Error('bad listPlatformRuns');\n"
            "if (lg.totalRuns !== 1) throw new Error('bad listRunLedger');\n"
            "if (t.error || !Array.isArray(t.events) || t.events.length < 1) throw new Error('bad timeline: ' + JSON.stringify(t));\n"
            "if (!g || g.runId !== 'r-pb2a') throw new Error('bad graph: ' + JSON.stringify(g));\n"
            "console.log(JSON.stringify({ ok: true, runId: d.runId, events: t.events.length, hasGraph: !!g }));\n"
        )
        p = subprocess.run(["node", "--input-type=module", "-e", node_code], cwd=str(REPO_ROOT), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertTrue(json.loads(p.stdout.strip().splitlines()[-1])["ok"])


if __name__ == "__main__":
    unittest.main()
