# -*- coding: utf-8 -*-
"""Portability P1.2 (ARCH-02/PORT-08): local-only and multi-platform workspace contracts."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PKG_ROOT / "src"
KERNEL = PKG_ROOT / "kernel.py"
PROJECT_STATE = PKG_ROOT / "project_state.py"


class _FakeReject(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class _FakePs:
    Reject = _FakeReject

    def __init__(self, platforms):
        self._doc = {
            "schema": "ai-client-map/v1",
            "platforms": list(platforms),
            "clients": [
                {"client": p, "platform": p, "dispatch": "runnable", "status": "active"}
                for p in platforms
            ],
        }

    def client_map(self):
        return self._doc


def _write(path: Path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False)
    path.write_text(text, encoding="utf-8")


def _make_workspace(root: Path, platforms):
    for name in ("tool", "agent", "software"):
        (root / name).mkdir(parents=True, exist_ok=True)
    pkg = root / "tool" / "wf-kernel"
    pkg.mkdir(parents=True, exist_ok=True)
    shutil.copy2(KERNEL, pkg / "kernel.py")
    shutil.copy2(PROJECT_STATE, pkg / "project_state.py")
    _write(root / "config" / "client-map.json", {
        "schema": "ai-client-map/v1",
        "platforms": list(platforms),
        "clients": [
            {"client": p, "platform": p, "dispatch": "runnable", "status": "active"}
            for p in platforms
        ],
    })
    for p in platforms:
        _write(root / p / "bridge" / "runner-config.json", {
            "platform": p,
            "platformRoot": p,
            "runner": "tool/wf-runner",
            "contracts": "tool/runtime-contracts",
            "scannerRelease": "tool/repo-lint",
        })
    return pkg / "kernel.py"


def _run_kernel_in(root: Path, kernel_py: Path, argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", AI_ROOT=str(root))
    proc = subprocess.run(
        [sys.executable, "-B", str(kernel_py)] + argv,
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env,
    )
    out = proc.stdout.strip()
    if not out:
        doc = {}
    else:
        try:
            doc = json.loads(out)
        except json.JSONDecodeError:
            doc = json.loads(out.splitlines()[-1])
    return proc.returncode, doc, proc.stderr


class LocalAndMultiPlatformTests(unittest.TestCase):
    def test_platform_paths_default_end_local_and_multi_reject(self):
        if str(SRC_DIR) not in sys.path:
            sys.path.insert(0, str(SRC_DIR))
        from kernel_src import bootstrap, platform_paths as pp
        orig_base, orig_ps, orig_prepare = bootstrap.BASE, pp.ps, pp._prepare_state
        try:
            with tempfile.TemporaryDirectory() as td:
                base = Path(td).resolve()
                _write(base / "local" / "bridge" / "runner-config.json", {
                    "platform": "local", "platformRoot": "local",
                    "runner": "tool/wf-runner", "contracts": "tool/runtime-contracts",
                    "scannerRelease": "tool/repo-lint",
                })
                bootstrap.BASE = base
                pp.ps = _FakePs(["local"])
                pp._prepare_state = lambda: pp.ps
                self.assertEqual(pp._config_name_for("local"), "runner-config.json")
                self.assertEqual(pp._default_end(), "local")

                pp.ps = _FakePs(["local", "second"])
                with self.assertRaises(_FakeReject) as ctx:
                    pp._default_end()
                self.assertEqual(ctx.exception.code, "CLIENT_MAP_INVALID")
        finally:
            bootstrap.BASE = orig_base
            pp.ps = orig_ps
            pp._prepare_state = orig_prepare
            if str(SRC_DIR) in sys.path:
                sys.path.remove(str(SRC_DIR))

    def test_kernel_cli_local_only_default_and_explicit_end(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            kernel_py = _make_workspace(root, ["local"])
            self.assertFalse((root / "workbuddy").exists())
            self.assertFalse((root / "codex").exists())
            state_root = root / "local" / "runtime" / "tmp" / "state"
            runs_root = root / "local" / "runtime" / "tmp" / "runs"
            base_argv = ["status", "--project", "smoke-none", "--state-root", str(state_root), "--runs-root", str(runs_root)]
            rc, doc, err = _run_kernel_in(root, kernel_py, base_argv)
            self.assertEqual(rc, 0, (doc, err))
            self.assertTrue(str(doc.get("recovery", "")).startswith("NO_CHECKPOINT"), doc)
            rc2, doc2, err2 = _run_kernel_in(root, kernel_py, base_argv + ["--end", "local"])
            self.assertEqual(rc2, 0, (doc2, err2))
            self.assertTrue(str(doc2.get("recovery", "")).startswith("NO_CHECKPOINT"), doc2)

    def test_kernel_cli_multi_platform_requires_explicit_end(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            kernel_py = _make_workspace(root, ["local", "second"])
            state_root = root / "local" / "runtime" / "tmp" / "state"
            runs_root = root / "local" / "runtime" / "tmp" / "runs"
            argv = ["status", "--project", "smoke-none", "--state-root", str(state_root), "--runs-root", str(runs_root)]
            rc, doc, err = _run_kernel_in(root, kernel_py, argv)
            self.assertEqual(rc, 2, (doc, err))
            self.assertEqual(doc.get("code"), "CLIENT_MAP_INVALID", doc)
            rc2, doc2, err2 = _run_kernel_in(root, kernel_py, argv + ["--end", "local"])
            self.assertEqual(rc2, 0, (doc2, err2))


class MemApplyRollbackTests(unittest.TestCase):
    def _load_kernel(self):
        spec = importlib.util.spec_from_file_location("wf_kernel_portability_local", str(KERNEL))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._prepare_state()
        return mod

    def test_mem_apply_rollback_failure_surfaces_rollback_errors(self):
        mod = self._load_kernel()
        with tempfile.TemporaryDirectory() as td:
            mroot = Path(td).resolve() / "mem"
            mroot.mkdir(parents=True)
            f1 = mroot / "a.txt"
            f2 = mroot / "b.txt"
            f1.write_bytes(b"old-a\n")
            f2.write_bytes(b"old-b\n")
            real_write = mod._mem_write_bytes_atomic
            calls = {"n": 0}

            def flaky_write(memory_root, target, data):
                calls["n"] += 1
                if calls["n"] == 1:
                    return real_write(memory_root, target, data)
                if calls["n"] == 2:
                    raise OSError("disk full")
                if calls["n"] == 3:
                    raise OSError("rollback denied")
                return real_write(memory_root, target, data)

            with mock.patch.object(mod, "_mem_write_bytes_atomic", side_effect=flaky_write):
                with self.assertRaises(OSError) as ctx:
                    mod._mem_apply(mroot, [(f1, b"new-a\n"), (f2, b"new-b\n")], decision_row=None, expect_index_ok=False)
            exc = ctx.exception
            errors = getattr(exc, "rollbackErrors", None)
            self.assertIsInstance(errors, list, exc)
            self.assertTrue(errors, exc)
            self.assertEqual(Path(errors[0]["path"]), f1)
            self.assertIn("rollback denied", errors[0]["error"])
            self.assertTrue(errors[0]["code"])
            self.assertIn("rollbackErrors", str(exc))
            # dirty state remains visible instead of silently swallowed
            self.assertEqual(f1.read_bytes(), b"new-a\n")
            self.assertEqual(f2.read_bytes(), b"old-b\n")

    def test_mem_apply_decisions_truncate_failure_is_reported(self):
        mod = self._load_kernel()
        with tempfile.TemporaryDirectory() as td:
            mroot = Path(td).resolve() / "mem"
            mroot.mkdir(parents=True)
            with mock.patch.object(mod, "_mem_append_decisions", side_effect=OSError("append boom")):
                with mock.patch.object(mod, "_mem_truncate_decisions", side_effect=OSError("truncate denied")):
                    with self.assertRaises(OSError) as ctx:
                        mod._mem_apply(mroot, [], decision_row={"schema": "ai-memory-decision/v1"}, expect_index_ok=False)
            errors = getattr(ctx.exception, "rollbackErrors", None)
            self.assertTrue(errors, ctx.exception)
            self.assertEqual(Path(errors[0]["path"]), mod._mem_decisions_path(mroot))
            self.assertIn("truncate denied", errors[0]["error"])


if __name__ == "__main__":
    unittest.main()
