# -*- coding: utf-8 -*-
"""Comprehensive P2-5 (wf-runner 0.17.0) tests covering checkpoints 5.1 through 5.5."""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from jsonschema import Draft202012Validator

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
sys.path.insert(0, str(PKG_ROOT))

import acl_guard
import cli as runner_cli
import compile_graph as cg
import engine as eng_mod
import envelope_checks as ec
import resolution
import resource_store
import software_gate
from runtime_core import Contracts, Rejected, event_for


class P25WfRunnerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p25-wf-")
        self.addCleanup(self.td.cleanup)
        self.base = Path(self.td.name)
        self.c = Contracts(REPO_ROOT / "tool/runtime-contracts", REPO_ROOT / "tool/repo-lint")

    # ── 5.1 ──
    def test_5_1_resolution_boundary_non_retryable_and_views(self):
        # resolution.py:85 isolated_parent_root bypasses live table
        fake_parent = self.base / "store-parent"
        emb_agent = fake_parent / "agents" / "peer-a"
        emb_agent.mkdir(parents=True)
        (fake_parent / "manifest.json").write_text(json.dumps({"id": "team-p", "peerLock": "peer-lock.json"}), encoding="utf-8")
        (fake_parent / "peer-lock.json").write_text(json.dumps({"schema": "ai-peer-lock/v2", "peers": ["peer-a"]}), encoding="utf-8")
        (emb_agent / "manifest.json").write_text(json.dumps({"id": "peer-a"}), encoding="utf-8")
        (emb_agent / "SHA256SUMS").write_text("", encoding="utf-8")
        with mock.patch.object(resolution, "_lookup_table_entry", side_effect=AssertionError("must not hit live table")):
            pr, parent_r, _ = resolution._resolve_embedded_agent_root(
                self.base / "tool", self.base / "agent", "peer-a",
                {"kind": "workflow", "id": "team-p", "sha256": "a" * 64},
                isolated_parent_root=fake_parent,
            )
            self.assertEqual(pr, emb_agent.resolve())
            self.assertEqual(parent_r, fake_parent.resolve())

        # software_gate integer ports
        self.assertTrue(software_gate._is_valid_boundary({"hosts": ["127.0.0.1"], "ports": [8080, 443]}))
        self.assertFalse(software_gate._is_valid_boundary({"ports": ["8080"]}))
        self.assertFalse(software_gate._is_valid_boundary({"ports": [0]}))
        self.assertFalse(software_gate._is_valid_boundary({"ports": [70000]}))
        self.assertFalse(software_gate._is_valid_boundary({"ports": [True]}))

        # cli.py NON_RETRYABLE (#145 + #147 G4 Option A adds GATE_FAILED)
        for code in ("INTERNAL_ERROR", "TIMEOUT", "EXECUTION_TIMEOUT", "GATE_FAILED"):
            self.assertIn(code, runner_cli.NON_RETRYABLE)

        # cli._envelope extracts validated x-errorReason
        env = runner_cli._envelope("UNAUTHORIZED", "ACL_DENY[acl-tool-denied]: missing test-run", rid="r1", op="prepare", run_id="run1", phase="prepare")
        self.assertEqual(env["error"]["x-errorReason"], "acl-tool-denied")
        env_bad = runner_cli._envelope("UNAUTHORIZED", "ACL_DENY[acl-forged]: x", rid="r1", op="prepare", run_id="run1", phase="prepare")
        self.assertNotIn("x-errorReason", env_bad["error"])

    # ── 5.2 ──
    def test_5_2_platform_db_v2_migration_owner_first_invariants_and_lock_dispatch(self):
        plat_root = self.base / "doubao"
        runs_root = plat_root / "runtime" / "runs"
        runs_root.mkdir(parents=True)
        db_file = plat_root / "runtime" / "state" / "platform.db"
        db_file.parent.mkdir(parents=True)

        # Seed a legacy v1 DB owned by 'doubao'
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE events (run_id TEXT NOT NULL, sequence INTEGER NOT NULL, commit_id TEXT NOT NULL, event_json TEXT NOT NULL, event_sha256 TEXT NOT NULL, PRIMARY KEY(run_id, sequence))")
        conn.execute("CREATE TABLE run_state (run_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, state_sha256 TEXT NOT NULL, state_rev INTEGER NOT NULL, last_seq INTEGER NOT NULL, activation_id TEXT NOT NULL, authority_state TEXT NOT NULL, materialized_rev INTEGER NOT NULL DEFAULT -1, updated_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE receipts (run_id TEXT NOT NULL, idempotency_hash TEXT NOT NULL, request_sha256 TEXT NOT NULL, receipt_path TEXT NOT NULL, receipt_json TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(run_id, idempotency_hash))")
        conn.execute("CREATE TABLE commits (commit_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, prev_rev INTEGER, new_rev INTEGER NOT NULL, event_count INTEGER NOT NULL, receipt_hash TEXT, created_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE leases (run_id TEXT NOT NULL, kind TEXT NOT NULL, holder_end TEXT NOT NULL, holder_pid INTEGER NOT NULL, holder_start_time TEXT, holder_token TEXT NOT NULL, epoch INTEGER NOT NULL, acquired_at TEXT NOT NULL, heartbeat_at TEXT NOT NULL, expires_at TEXT NOT NULL, PRIMARY KEY(run_id, kind))")
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'ai-platform-db/v1')")
        conn.execute("INSERT INTO meta VALUES ('owner_end', 'doubao')")
        conn.execute("INSERT INTO meta VALUES ('db_state', 'active')")
        conn.commit()
        conn.close()

        # Owner mismatch rejected BEFORE any DDL (db bytes unchanged!)
        before_bytes = db_file.read_bytes()
        with self.assertRaises(Rejected) as ctx:
            eng_mod.open_platform_db(runs_root, "codex", plat_root, create=True, readonly=False)
        self.assertEqual(ctx.exception.code, "UNAUTHORIZED")
        self.assertEqual(db_file.read_bytes(), before_bytes)

        # readonly=True does NOT migrate v1 DB
        ro_conn = eng_mod.open_platform_db(runs_root, "doubao", plat_root, create=False, readonly=True)
        sv = ro_conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
        ro_conn.close()
        self.assertEqual(sv, "ai-platform-db/v1")

        # Writable open migrates v1 -> v2 idempotently
        w_conn = eng_mod.open_platform_db(runs_root, "doubao", plat_root, create=True, readonly=False)
        self.assertEqual(w_conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "ai-platform-db/v2")
        tables = {r[0] for r in w_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertTrue({"channel_values", "interrupts", "run_children"}.issubset(tables))
        lcols = {r[1] for r in w_conn.execute("PRAGMA table_info(leases)").fetchall()}
        self.assertTrue({"client", "claim_session_id"}.issubset(lcols))
        # Partial unique index forbids 2 raised interrupts on same run_id
        w_conn.execute("INSERT INTO interrupts(run_id, interrupt_id, node_id, superstep, status, raised_event_seq, raised_at) VALUES ('r1','i1','N1',0,'raised',1,'2026-12-28T00:00:00Z')")
        with self.assertRaises(sqlite3.IntegrityError):
            w_conn.execute("INSERT INTO interrupts(run_id, interrupt_id, node_id, superstep, status, raised_event_seq, raised_at) VALUES ('r1','i2','N2',0,'raised',2,'2026-12-28T00:00:00Z')")
        w_conn.execute("DELETE FROM interrupts WHERE run_id='r1'")
        w_conn.close()

        # Unknown higher schema_version fails closed with VERSION_CONFLICT
        c2 = sqlite3.connect(str(db_file))
        c2.execute("UPDATE meta SET value='ai-platform-db/v99' WHERE key='schema_version'")
        c2.commit()
        c2.close()
        with self.assertRaises(Rejected) as ctx2:
            eng_mod.open_platform_db(runs_root, "doubao", plat_root, create=True, readonly=False)
        self.assertEqual(ctx2.exception.code, "VERSION_CONFLICT")

        # resource_store strict version dispatch on v1.5 vs v1.4
        good_iso = {"schema": "ai-resource-isolation/v1", "mode": "platform-store-tree", "hashAlgo": "sha256", "rootResources": [{"kind": "workflow", "id": "p", "sha256": "b" * 64}]}
        self.assertEqual(resource_store.validate_isolation_meta({"schemaVersion": "ai-run-lock/v1.5", "execution": {"resourceIsolation": good_iso}}), good_iso)
        with self.assertRaises(ValueError):
            resource_store.validate_isolation_meta({"schemaVersion": "ai-run-lock/v1.5", "execution": {"x-resourceIsolation": good_iso}})

        # host-claim lease lifecycle: holder_pid==0, monotonic epoch, tombstone keeps row
        plat2 = self.base / "codex"
        runs2 = plat2 / "runtime" / "runs"
        rdir = runs2 / "r-hc"
        rdir.mkdir(parents=True)
        store = eng_mod.PlatformStore(rdir, self.c, runs2, "codex", plat2)
        c_res = store.claim_host_lease(client="codex", session_id="s1", timeout_seconds=120, lease_ttl_seconds=60, token_override="tok-1")
        row = store.get_host_claim_lease()
        self.assertEqual(row["holder_pid"], 0)
        self.assertIsNone(row["holder_start_time"])
        self.assertEqual(row["epoch"], 1)
        # Renew preserves epoch
        r_res = store.renew_host_lease(("tok-1", 1), timeout_seconds=120, lease_ttl_seconds=60)
        self.assertEqual(r_res["epoch"], 1)
        # Tombstone keeps row & bumps epoch
        store.tombstone_host_lease(bump_epoch=True)
        row_t = store.get_host_claim_lease()
        self.assertIsNotNone(row_t)
        self.assertEqual(row_t["epoch"], 2)
        self.assertNotEqual(row_t["holder_token"], "tok-1")

        # commit() cross-table invariant: interrupted state without raised row rolls back
        lock = {
            "schemaVersion": "ai-run-lock/v1.5", "recordType": "execution", "runId": "r-hc", "parentRunId": None,
            "platform": "codex", "createdAt": "2026-12-28T00:00:00Z", "runRoot": str(rdir),
            "canonicalization": "sha256-cjson-safe-v1",
            "selection": {"agent": None, "workflow": "workflow:ex", "runner": "runner:wf-runner", "environment": []},
            "resources": [{"kind": "workflow", "id": "ex", "sha256": "c" * 64}, {"kind": "runner", "id": "wf-runner", "sha256": "c" * 64}, {"kind": "contracts", "id": "runtime-contracts", "sha256": "c" * 64}],
            "input": {"parameters": {}, "parametersSha256": self.c.hash({}), "files": [], "manifestSha256": self.c.hash([]), "snapshotSha256": self.c.hash({"parametersSha256": self.c.hash({}), "manifestSha256": self.c.hash([])})},
            "execution": {"maxParallel": 1, "resume": False, "graphHashKind": "ai-expanded-graph/v2", "expandedGraphSha256": "d" * 64, "stages": [{"id": "s1", "action": "prompt", "dependsOn": [], "requiredGates": []}]},
        }
        st_p = {"schemaVersion": "ai-run-state/v1.3", "runId": "r-hc", "lockSha256": self.c.hash(lock), "stateRevision": 0, "lastEventSequence": 1, "lastEventSha256": "0" * 64, "status": "prepared", "outcome": "known", "stopRequested": False, "activeAttempt": None, "completed": [], "managedProcesses": [], "finalOutput": [], "error": None, "updatedAt": "2026-12-28T00:00:00Z"}
        ev_p = event_for(self.c, lock, st_p, None, "tx-0", "prepared")
        self.assertEqual(ev_p["schemaVersion"], "ai-run-event/v1.3")
        store.commit(None, st_p, [ev_p])
        # Second commit tries to enter 'interrupted' without inserting a raised row -> rolls back!
        st_int = copy.deepcopy(st_p)
        st_int["status"] = "interrupted"
        ev_int = event_for(self.c, lock, st_int, st_p, "tx-1", "interrupt-raised")
        with self.assertRaises(Rejected) as ctx_inv:
            store.commit(st_p, st_int, [ev_int])
        self.assertEqual(ctx_inv.exception.code, "INTEGRITY_MISMATCH")
        self.assertEqual(store.observe()["status"], "prepared")

    # ── 5.3 ──
    def test_5_3_five_envelope_validators_parity_with_json_schemas(self):
        sdir = REPO_ROOT / "tool" / "repo-lint" / "schemas"
        h = "a" * 64
        cases = [
            ("ai-run-interrupt-raised-v1.schema.json", ec.validate_interrupt_raised,
             {"schema": "ai-run-interrupt-raised/v1", "runId": "r-1", "interruptId": "i-1", "nodeId": "INT_1", "superstep": 0},
             {"schema": "ai-run-interrupt-raised/v1", "runId": "r-1", "interruptId": "i-1", "nodeId": "INT_1", "superstep": -1}),
            ("ai-run-interrupt-decision-v1.schema.json", ec.validate_interrupt_decision,
             {"schema": "ai-run-interrupt-decision/v1", "runId": "r-1", "interruptId": "i-1", "actor": "h1", "decision": {"action": "continue"}},
             {"schema": "ai-run-interrupt-decision/v1", "runId": "r-1", "interruptId": "i-1", "actor": "h1", "decision": "bad"}),
            ("ai-run-children-scheduled-v1.schema.json", ec.validate_children_scheduled,
             {"schema": "ai-run-children-scheduled/v1", "runId": "r-1", "nodeId": "N1", "superstep": 1, "branches": [{"branchIndex": 0, "childRunId": "c0", "childPlatform": "codex", "childLockSha256": h}]},
             {"schema": "ai-run-children-scheduled/v1", "runId": "r-1", "nodeId": "N1", "superstep": 0, "branches": []}),
            ("ai-run-channel-snapshot-v1.schema.json", ec.validate_channel_snapshot,
             {"schema": "ai-run-channel-snapshot/v1", "runId": "r-1", "superstep": 1, "channels": [{"channel": "arch", "path": "evidence/channels/" + h + ".json", "sha256": h, "size": 10}]},
             {"schema": "ai-run-channel-snapshot/v1", "runId": "r-1", "superstep": 1, "channels": [{"channel": "arch", "path": "../bad", "sha256": h, "size": 10}]}),
            ("ai-node-remote-receipt-v1.schema.json", ec.validate_remote_receipt,
             {"schema": "ai-node-remote-receipt/v1", "parentRunId": "p1", "childRunId": "c1", "childLockSha256": h, "childRunLockFileRef": {"childRunId": "c1", "base": "child-run", "path": "run-lock.json", "sha256": h, "size": 123}, "platform": "codex", "status": "succeeded", "finalOutput": [], "artifacts": [], "stages": [], "manifestSha256": h, "objectiveSha256": h, "embeddedParent": None, "versions": {}},
             {"schema": "ai-node-remote-receipt/v1", "parentRunId": "p1", "childRunId": "c1", "childLockSha256": "bad"}),
        ]
        for sname, fn, good, bad in cases:
            v = Draft202012Validator(json.loads((sdir / sname).read_text(encoding="utf-8")))
            self.assertEqual(list(v.iter_errors(good)), [], sname)
            self.assertIsNone(fn(good), sname)
            self.assertTrue(list(v.iter_errors(bad)), sname)
            self.assertIsNotNone(fn(bad), sname)

    # ── 5.4 ──
    def test_5_4_acl_guard_all_9_reasons_and_boundary(self):
        self.assertEqual(len(acl_guard.ACL_ERROR_REASONS), 9)
        with self.assertRaises(acl_guard.AclDenyError) as c1:
            acl_guard.check_role_action_acl("script", None)
        self.assertEqual(c1.exception.reason, "acl-role-missing")
        with self.assertRaises(acl_guard.AclDenyError) as c2:
            acl_guard.check_role_action_acl("script", {"name": "r", "tools": ["repo-read"], "canWrite": False})
        self.assertEqual(c2.exception.reason, "acl-tool-denied")
        with self.assertRaises(acl_guard.AclDenyError) as c3:
            acl_guard.check_role_action_acl("prompt", {"name": "r", "tools": ["bogus"], "canWrite": False})
        self.assertEqual(c3.exception.reason, "acl-unknown-tool")
        with self.assertRaises(acl_guard.AclDenyError) as c4:
            acl_guard.check_role_action_acl("prompt", {"name": "r", "tools": ["fs-write"], "canWrite": False})
        self.assertEqual(c4.exception.reason, "acl-write-conflict")
        with self.assertRaises(acl_guard.AclDenyError) as c5:
            acl_guard.check_role_action_acl("prompt", {"name": "r", "tools": ["repo-read"], "canWrite": False}, write_roots=["out"])
        self.assertEqual(c5.exception.reason, "acl-write-denied")
        with self.assertRaises(acl_guard.AclDenyError) as c6:
            acl_guard.check_write_roots_against_platform(["tool/wf-runner"], True, ["work"], self.base)
        self.assertEqual(c6.exception.reason, "acl-writeroot-outside")
        with self.assertRaises(acl_guard.AclDenyError) as c7:
            acl_guard.check_concurrent_write_overlaps([("A", ["out/Sub"]), ("B", ["out/sub/child"])])
        self.assertEqual(c7.exception.reason, "acl-writeroot-overlap")
        with self.assertRaises(acl_guard.AclDenyError) as c8:
            acl_guard.check_role_action_acl("software-call", {"name": "r", "tools": ["repo-read"], "canWrite": False}, software_id="nmap", capability="version")
        self.assertEqual(c8.exception.reason, "acl-capability-denied")
        with self.assertRaises(acl_guard.AclDenyError) as c9:
            acl_guard.check_node_external_boundary({"hosts": ["evil.com"]}, "loopback", "none", True)
        self.assertEqual(c9.exception.reason, "acl-boundary-denied")

    # ── 5.5 ──
    def test_5_5_compile_graph_no_runtime_core_and_merged_semantics(self):
        # Zero runtime_core import check in compile_graph.py and compile_graph_cli.py
        for fn in ("compile_graph.py", "compile_graph_cli.py"):
            src = (PKG_ROOT / fn).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    self.assertFalse(any(a.name == "runtime_core" for a in node.names), fn)
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotEqual(node.module, "runtime_core", fn)

        valid_graph = {
            "schema": "ai-team-graph/v2",
            "workflowId": "team-sw-demo",
            "workflowVersion": "1.0.0",
            "entry": "INTAKE",
            "roles": [
                {"name": "product", "tools": ["repo-read", "doc-search"], "canWrite": False},
                {"name": "dev", "tools": ["repo-read", "fs-write", "test-run"], "canWrite": True, "allowedCapabilities": ["nmap:version"]},
            ],
            "channels": {
                "objective": {"type": "string", "reducer": "keep_first"},
                "intake": {"type": "object", "reducer": "last_value"},
                "arch": {"type": "object", "reducer": "last_value"},
                "critique": {"type": "object", "reducer": "last_value"},
                "gate1Decision": {"type": "object", "reducer": "last_value"},
            },
            "nodes": [
                {"id": "INTAKE", "kind": "prompt", "worker": "product", "reads": ["objective", "memoryRecall"], "writes": ["intake"], "sideEffect": "none", "forkPolicy": "allow"},
                {"id": "INT_G1", "kind": "interrupt", "reads": ["intake"], "writes": ["gate1Decision"], "sideEffect": "none", "forkPolicy": "allow"},
                {"id": "DEV", "kind": "prompt", "worker": "dev", "reads": ["intake", "critique"], "writes": ["arch"], "writeRoots": ["src/out"], "sideEffect": "external", "forkPolicy": "deny"},
                {"id": "REVIEW", "kind": "prompt", "worker": "product", "reads": ["arch"], "writes": ["critique"], "sideEffect": "none", "forkPolicy": "allow"},
            ],
            "edges": [{"from": "DEV", "to": "REVIEW"}],
            "conditionalEdges": [
                {"from": "INTAKE", "cases": [{"when": {"channel": "intake", "pointer": "/status", "op": "eq", "value": "ok"}, "to": "DEV", "edgeKind": "forward"}], "default": {"to": "INT_G1", "edgeKind": "forward"}},
                {"from": "INT_G1", "cases": [{"when": {"channel": "gate1Decision", "pointer": "/action", "op": "eq", "value": "continue"}, "to": "DEV", "edgeKind": "forward"}], "default": {"to": "$fail", "edgeKind": "forward"}},
                {"from": "REVIEW", "cases": [{"when": {"channel": "critique", "pointer": "/status", "op": "eq", "value": "pass"}, "to": "$end", "edgeKind": "forward"}, {"when": {"channel": "critique", "pointer": "/status", "op": "eq", "value": "fix"}, "to": "DEV", "edgeKind": "back"}], "default": {"to": "$fail", "edgeKind": "forward"}},
            ],
            "limits": {"maxSupersteps": 20, "repeatLimit": 2},
            "interruptTargets": {"G1": "INT_G1"},
        }
        out = cg.compile_graph(valid_graph)
        self.assertEqual(out["graphHashKind"], "ai-expanded-graph/v2")
        h1 = out["graphSha256"]

        # Permuting role tools set preserves hash
        perm = copy.deepcopy(valid_graph)
        perm["roles"][1]["tools"] = ["test-run", "repo-read", "fs-write"]
        self.assertEqual(cg.compile_graph(perm)["graphSha256"], h1)

        # Reordering conditionalEdges.cases[] CHANGES hash!
        reord = copy.deepcopy(valid_graph)
        reord["conditionalEdges"][2]["cases"].reverse()
        self.assertNotEqual(cg.compile_graph(reord)["graphSha256"], h1)

        # CLI fails non-zero & leaves no partial output on bad graph
        bad_in = self.base / "bad.json"
        bad_out = self.base / "bad.compiled.json"
        bad_g = copy.deepcopy(valid_graph)
        bad_g["nodes"][2]["sideEffect"] = "none"
        bad_in.write_text(json.dumps(bad_g), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", str(PKG_ROOT / "compile_graph_cli.py"), "--input", str(bad_in), "--output", str(bad_out)], capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(bad_out.exists())


if __name__ == "__main__":
    unittest.main()
