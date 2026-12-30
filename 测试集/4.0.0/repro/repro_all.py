"""D-187–D-192 最小复现总入口：逐个运行并汇总，全部复现成功时退出 0。"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
BASE = Path(r"<workspace-root>")
CASES = [
    ("D-187", "repro_D187.py"),
    ("D-188", "repro_D188.py"),
    ("D-189", "repro_D189.py"),
    ("D-190", "repro_D190.py"),
    ("D-191", "repro_D191.py"),
    ("D-192", "repro_D192.py"),
]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(BASE / "workbuddy" / "runtime" / "tmp"
                                             / ("4.0.0-repro-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))))
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    rows = []
    for defect, script in CASES:
        proc = subprocess.run([sys.executable, "-B", str(HERE / script), "--out", str(out)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=120)
        try:
            payload = json.loads(proc.stdout)
        except Exception:  # noqa: BLE001
            payload = {"defect": defect, "reproduced": False,
                       "observed": {"stdout": proc.stdout[-500:], "stderr": proc.stderr[-800:]}}
        rows.append({"defect": defect, "script": script,
                     "exit": proc.returncode,
                     "reproduced": bool(payload.get("reproduced")),
                     "observed": payload.get("observed"),
                     "stderr": proc.stderr[-300:] if not payload.get("reproduced") else ""})
    summary = {"out": str(out), "checkedAt": datetime.now(timezone.utc).isoformat(),
               "total": len(rows), "reproduced": sum(1 for r in rows if r["reproduced"]),
               "cases": rows}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["reproduced"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
