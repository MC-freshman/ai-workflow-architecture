"""最小复现脚本共用工具：只写 runtime/tmp，不碰 share 与平台真实状态。"""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(r"<workspace-root>")
TOOL = BASE / "tool"
AGENT = BASE / "agent"


def kernel_path():
    version = json.loads((TOOL / "wf-kernel" / "current.json").read_text(encoding="utf-8-sig"))["version"]
    return TOOL / "wf-kernel" / "versions" / version / "kernel.py", version


def run_kernel(args, timeout=60):
    path, _ = kernel_path()
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run([sys.executable, "-B", str(path)] + args,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=timeout)


def load_project_state():
    path, _ = kernel_path()
    sys.path.insert(0, str(path.parent))
    import project_state as ps  # noqa: PLC0415
    return ps, path.parent / "project_state.py"


def out_root(out, name):
    path = Path(out) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def sha(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def emit(defect, reproduced, observed, evidence=None):
    payload = {"defect": defect, "reproduced": bool(reproduced), "observed": observed,
               "evidence": evidence or [], "checkedAt": datetime.now(timezone.utc).isoformat()}
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if reproduced else 1


def parse_out(argv):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(BASE / "workbuddy" / "runtime" / "tmp"
                                             / ("4.0.0-repro-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))))
    return parser.parse_args(argv).out
