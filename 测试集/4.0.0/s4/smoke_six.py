"""S4 六端协议面冒烟：每端跑一次 prepare→next→stop，只取协议读数，不做业务。

run 落在各端自己的 runtime/runs，跑完立即 stop，不留终态以外的残留。
"""
import json
import subprocess
import sys
import uuid
from pathlib import Path

RUNNER_ROOT = Path(r"<workspace-root>\tool\wf-runner\versions")
ROOT = Path(r"<workspace-root>")
ENDS = {
    "codex": ("0.13.1", "runner-config.json"),
    "dsh": ("0.13.1", "runner-config.json"),
    "workbuddy": ("0.13.3", "workbuddy-config.json"),
    "zcode": ("0.13.1", "zcode-config.json"),
    "qoder": ("0.13.1", "qoder-config.json"),
    "doubao": ("0.13.1", "doubao-config.json"),
}
TMP = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s4")
OUT = TMP / "six-end-smoke.json"


def call(end, runner, config, op, run_id, payload, expected_rev=None):
    body = {
        "schemaVersion": "ai-run-protocol/v1.2" if op == "prepare" else "ai-run-protocol/v1.1",
        "kind": "request", "operation": op, "runId": run_id,
        "requestId": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
        "idempotencyKey": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
        "payload": payload,
    }
    if expected_rev is not None:
        body["expectedStateRevision"] = expected_rev
    path = TMP / (body["requestId"] + ".json")
    path.write_text(json.dumps(body, ensure_ascii=True), encoding="utf-8", newline="\n")
    proc = subprocess.run([sys.executable, "-B", str(RUNNER_ROOT / runner / "cli.py"),
                           "--config", str(config), "--request", str(path)],
                          capture_output=True, text=True, encoding="utf-8")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    return (json.loads(lines[-1]) if lines else
            {"ok": False, "error": {"code": "NO_RESPONSE", "message": (proc.stderr or "")[-160:]}})


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    rows = []
    for end, (runner, cfg_name) in ENDS.items():
        config = ROOT / end / "bridge" / cfg_name
        run_id = "s4smoke-" + end + "-" + uuid.uuid4().hex[:6]
        row = {"end": end, "runId": run_id, "runner": runner,
               "config": str(config), "configExists": config.is_file()}
        if not row["configExists"]:
            row["verdict"] = "BLOCKED: config missing"
            rows.append(row)
            continue

        prep_payload = {
            "platform": end, "parentRunId": None,
            "target": {"mode": "workflow", "id": "se-pipeline", "version": "1.3.0"},
            "parameters": {"objective": "s4 six end protocol smoke objective"},
            "inputSources": [], "rigor": "fast",
        }
        prep = call(end, runner, config, "prepare", run_id, prep_payload)
        row["prepare"] = {"ok": prep.get("ok"), "error": prep.get("error")}
        if not prep.get("ok"):
            row["verdict"] = "BLOCKED at prepare"
            rows.append(row)
            continue

        runs_root = Path(json.loads(config.read_text(encoding="utf-8-sig")).get("runsRoot") or "")
        state_path = runs_root / run_id / "state.json"
        rev = json.loads(state_path.read_text(encoding="utf-8"))["stateRevision"] if state_path.is_file() else 0
        nxt = call(end, runner, config, "next", run_id, {}, expected_rev=rev)
        task = (nxt.get("result") or {}).get("task") or {}
        row["next"] = {"ok": nxt.get("ok"), "stageId": task.get("stageId"),
                       "action": task.get("action"), "error": nxt.get("error")}

        rev2 = json.loads(state_path.read_text(encoding="utf-8"))["stateRevision"] if state_path.is_file() else rev
        stop = call(end, runner, config, "stop", run_id, {"reason": "s4 smoke cleanup"}, expected_rev=rev2)
        status_after = None
        if state_path.is_file():
            status_after = json.loads(state_path.read_text(encoding="utf-8")).get("status")
        row["stop"] = {"ok": stop.get("ok"), "statusAfter": status_after, "error": stop.get("error")}
        row["verdict"] = ("PASS" if (nxt.get("ok") and stop.get("ok") and status_after == "stopped")
                          else "FAIL")
        rows.append(row)

    summary = {"ends": rows,
               "pass": sum(1 for r in rows if r.get("verdict") == "PASS"),
               "total": len(rows)}
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary["pass"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
