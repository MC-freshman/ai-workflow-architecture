# -*- coding: utf-8 -*-
"""Dynamic platform config support in wf-kernel (fresh local bootstrap)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PKG_ROOT / "src"
STANDARD = ["codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"]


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


def _write(path: Path, text: str = "{}\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_junction(link: Path, target: Path):
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(str(target), str(link), target_is_directory=True)


class DynamicPlatformConfigTests(unittest.TestCase):
    def _import_src(self):
        if str(SRC_DIR) not in sys.path:
            sys.path.insert(0, str(SRC_DIR))
        from kernel_src import bootstrap, platform_paths
        return bootstrap, platform_paths

    def test_config_name_for_builtin_dynamic_and_unsafe(self):
        bootstrap, pp = self._import_src()
        orig = bootstrap.BASE
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            _write(base / "local" / "bridge" / "runner-config.json")
            _write(base / "alt" / "bridge" / "alt-config.json")
            (base / "ghost").mkdir(parents=True)
            (base / "evil" / "bridge").mkdir(parents=True)
            _write(base / "evil" / "bridge" / "runner-config.json")
            try:
                bootstrap.BASE = base
                self.assertEqual(pp._config_name_for("workbuddy"), "workbuddy-config.json")
                self.assertEqual(pp._config_name_for("codex"), "runner-config.json")
                self.assertEqual(pp._config_name_for("local"), "runner-config.json")
                self.assertEqual(pp._config_name_for("alt"), "alt-config.json")
                self.assertIsNone(pp._config_name_for("ghost"))
                self.assertIsNone(pp._config_name_for("missing"))
                self.assertIsNone(pp._config_name_for("../evil"))
                self.assertIsNone(pp._config_name_for("evil/.."))
                self.assertIsNone(pp._config_name_for("Local"))
                self.assertIsNone(pp._config_name_for(""))
                self.assertIsNone(pp._config_name_for(None))
            finally:
                bootstrap.BASE = orig

    def test_ends_lazy_loads_dynamic_platform(self):
        bootstrap, pp = self._import_src()
        orig = bootstrap.BASE
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            _write(
                base / "local" / "bridge" / "runner-config.json",
                json.dumps(
                    {
                        "platform": "local",
                        "platformRoot": "local",
                        "runner": "tool/wf-runner",
                        "contracts": "tool/runtime-contracts",
                        "scannerRelease": "tool/repo-lint",
                        "bridge": "local/bridge.json",
                    }
                ),
            )
            (base / "tool").mkdir()
            try:
                bootstrap.BASE = base
                ends = pp._Ends()
                spec = ends["local"]
                self.assertEqual(Path(spec["runner"]), base / "tool" / "wf-runner")
                self.assertEqual(Path(spec["config"]), base / "local" / "bridge" / "runner-config.json")
                with self.assertRaises(KeyError):
                    ends["ghost"]
            finally:
                bootstrap.BASE = orig

    def test_client_map_extra_platform_requires_existing_config(self):
        bootstrap, pp = self._import_src()
        orig_base, orig_ps, orig_prepare = bootstrap.BASE, pp.ps, pp._prepare_state
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            _write(base / "local" / "bridge" / "runner-config.json")
            try:
                bootstrap.BASE = base
                pp._prepare_state = lambda: pp.ps
                pp.ps = _FakePs(STANDARD + ["local"])
                doc = pp._client_map()
                self.assertIn("local", doc["platforms"])

                pp.ps = _FakePs(["local"])
                self.assertEqual(pp._client_map()["platforms"], ["local"])

                pp.ps = _FakePs(STANDARD + ["ghost"])
                with self.assertRaises(_FakeReject) as ctx:
                    pp._client_map()
                self.assertEqual(ctx.exception.code, "CLIENT_MAP_INVALID")

                pp.ps = _FakePs(["ghost"])
                with self.assertRaises(_FakeReject) as ctx:
                    pp._client_map()
                self.assertEqual(ctx.exception.code, "CLIENT_MAP_INVALID")
            finally:
                bootstrap.BASE = orig_base
                pp.ps = orig_ps
                pp._prepare_state = orig_prepare

    def test_bridge_junction_escape_rejected_for_builtin_and_dynamic(self):
        bootstrap, pp = self._import_src()
        orig_base, orig_ps, orig_prepare = bootstrap.BASE, pp.ps, pp._prepare_state
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as outside_td:
            base = Path(td).resolve()
            outside = Path(outside_td).resolve()
            _write(outside / "runner-config.json", json.dumps({"platform": "evil", "platformRoot": "evil"}))
            try:
                for platform in ("evil", "codex"):
                    (base / platform).mkdir(parents=True, exist_ok=True)
                    _make_junction(base / platform / "bridge", outside)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("junction/symlink unavailable: %s" % exc)
            try:
                bootstrap.BASE = base
                self.assertIsNone(pp._config_name_for("evil"))
                self.assertIsNone(pp._config_name_for("codex"))
                pp._prepare_state = lambda: pp.ps
                for platforms in (["evil"], ["codex"], STANDARD):
                    pp.ps = _FakePs(platforms)
                    with self.assertRaises(_FakeReject) as ctx:
                        pp._client_map()
                    self.assertEqual(ctx.exception.code, "CLIENT_MAP_INVALID")
            finally:
                bootstrap.BASE = orig_base
                pp.ps = orig_ps
                pp._prepare_state = orig_prepare

    def test_ends_missing_or_invalid_config_raises_client_map_invalid(self):
        bootstrap, pp = self._import_src()
        orig_base, orig_ps, orig_prepare = bootstrap.BASE, pp.ps, pp._prepare_state
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            try:
                bootstrap.BASE = base
                pp.ps = _FakePs([])
                pp._prepare_state = lambda: pp.ps
                ends = pp._Ends()
                with self.assertRaises(_FakeReject) as ctx:
                    ends["codex"]
                self.assertEqual(ctx.exception.code, "CLIENT_MAP_INVALID")
                _write(base / "codex" / "bridge" / "runner-config.json", "{not-json\n")
                ends_invalid = pp._Ends()
                with self.assertRaises(_FakeReject) as ctx_invalid:
                    ends_invalid["codex"]
                self.assertEqual(ctx_invalid.exception.code, "CLIENT_MAP_INVALID")
                with self.assertRaises(_FakeReject) as ctx_missing:
                    pp._end("local", "runner-config.json")
                self.assertEqual(ctx_missing.exception.code, "CLIENT_MAP_INVALID")
            finally:
                bootstrap.BASE = orig_base
                pp.ps = orig_ps
                pp._prepare_state = orig_prepare

    def test_artifact_cli_accepts_local_only_client_map(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for name in ("tool", "agent", "software", "config"):
                (root / name).mkdir(parents=True, exist_ok=True)
            pkg = root / "tool" / "wf-kernel"
            pkg.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PKG_ROOT / "kernel.py", pkg / "kernel.py")
            shutil.copy2(PKG_ROOT / "project_state.py", pkg / "project_state.py")
            cmap = root / "config" / "client-map.json"
            cmap.write_text(
                json.dumps(
                    {
                        "schema": "ai-client-map/v1",
                        "platforms": ["local"],
                        "clients": [
                            {
                                "client": "local",
                                "platform": "local",
                                "dispatch": "runnable",
                                "status": "active",
                                "displayName": "Local Default",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            _write(
                root / "local" / "bridge" / "runner-config.json",
                json.dumps(
                    {
                        "platform": "local",
                        "platformRoot": "local",
                        "runner": "tool/wf-runner",
                        "contracts": "tool/runtime-contracts",
                        "scannerRelease": "tool/repo-lint",
                    }
                ),
            )
            env = dict(
                os.environ,
                PYTHONUTF8="1",
                PYTHONDONTWRITEBYTECODE="1",
                AI_ROOT=str(root),
            )
            cmd = [
                sys.executable,
                "-B",
                str(pkg / "kernel.py"),
                "status",
                "--project",
                "smoke-none",
                "--end",
                "local",
                "--state-root",
                str(root / "state"),
                "--runs-root",
                str(root / "state-runs"),
            ]
            p = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertTrue(str(json.loads(p.stdout).get("recovery", "")).startswith("NO_CHECKPOINT"), p.stdout)

            doc = json.loads(cmap.read_text(encoding="utf-8"))
            doc["platforms"].append("ghost")
            cmap.write_text(json.dumps(doc), encoding="utf-8")
            p2 = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(p2.returncode, 2, p2.stdout + p2.stderr)
            out = json.loads(p2.stdout)
            self.assertEqual(out.get("code"), "CLIENT_MAP_INVALID", out)


if __name__ == "__main__":
    unittest.main()
