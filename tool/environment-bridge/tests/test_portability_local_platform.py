# -*- coding: utf-8 -*-
"""Portability P1.2: environment-bridge local-only and multi-platform --end contracts."""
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
BRIDGE = PKG_ROOT / "bridge.py"


def _write(path: Path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _make_workspace(root: Path, platforms):
    for name in ("tool", "agent", "software"):
        (root / name).mkdir(parents=True, exist_ok=True)
    pkg = root / "tool" / "environment-bridge"
    pkg.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BRIDGE, pkg / "bridge.py")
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
    return pkg / "bridge.py"


def _run_bridge(root: Path, bridge_py: Path, argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", AI_ROOT=str(root))
    proc = subprocess.run(
        [sys.executable, "-B", str(bridge_py)] + argv,
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env,
    )
    out = proc.stdout.strip()
    doc = json.loads(out.splitlines()[-1]) if out else {}
    return proc.returncode, doc, proc.stderr


class BridgeLocalPlatformTests(unittest.TestCase):
    def test_local_only_summary_and_default_end_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            bridge_py = _make_workspace(root, ["local"])
            self.assertFalse((root / "workbuddy").exists())
            self.assertFalse((root / "codex").exists())
            rc, doc, err = _run_bridge(root, bridge_py, ["summary"])
            self.assertEqual(rc, 0, (doc, err))
            self.assertEqual(doc.get("schema"), "ai-bridge-result/v1")
            self.assertTrue(doc.get("ok"))
            # Missing --end resolves to local, then the verb's own validation rejects.
            rc2, doc2, _ = _run_bridge(root, bridge_py, ["env", "--project", "p-blind"])
            self.assertEqual(rc2, 2, doc2)
            self.assertEqual(((doc2.get("machine") or {}).get("error") or {}).get("code"), "INVALID_REQUEST", doc2)
            rc3, doc3, _ = _run_bridge(root, bridge_py, ["env", "--project", "p-blind", "--end", "local"])
            self.assertEqual(rc3, 2, doc3)
            self.assertEqual(((doc3.get("machine") or {}).get("error") or {}).get("code"), "INVALID_REQUEST", doc3)

    def test_multi_platform_without_end_rejects_client_map_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            bridge_py = _make_workspace(root, ["local", "second"])
            rc, doc, _ = _run_bridge(root, bridge_py, ["env", "--project", "p-blind"])
            self.assertEqual(rc, 2, doc)
            self.assertEqual(((doc.get("machine") or {}).get("error") or {}).get("code"), "CLIENT_MAP_INVALID", doc)
            rc2, doc2, err2 = _run_bridge(root, bridge_py, ["summary"])
            self.assertEqual(rc2, 0, (doc2, err2))
            self.assertTrue(doc2.get("ok"))


if __name__ == "__main__":
    unittest.main()
