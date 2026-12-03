"""D-192 最小复现：项目 state.json 损坏/类型错误时 kernel status 抛栈。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, parse_out, run_kernel  # noqa: E402


def main(argv):
    out = parse_out(argv)
    base = Path(out) / "D192"
    probes = []
    for label, content in [("invalid-json", "{not-json"), ("json-array", "[]")]:
        root = base / label / "root"
        pid = "p-repro-" + label
        state = root / pid / "state.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(content, encoding="utf-8")
        proc = run_kernel(["status", "--project", pid, "--end", "doubao",
                           "--state-root", str(root)])
        crashed = "Traceback" in (proc.stderr or "")
        try:
            parsed = json.loads(proc.stdout)
        except Exception:  # noqa: BLE001
            parsed = None
        probes.append({"probe": label, "state": str(state), "content": content,
                       "returncode": proc.returncode, "traceback": crashed,
                       "jsonParsed": parsed is not None,
                       "stdout": proc.stdout[-400:], "stderr": proc.stderr[-600:]})
    reproduced = any(p["traceback"] or not p["jsonParsed"] for p in probes)
    return emit("D-192", reproduced, {
        "probes": probes,
        "expectation": "损坏或非对象的 state 应结构化拒绝（INVALID_STATE），不应抛栈",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
