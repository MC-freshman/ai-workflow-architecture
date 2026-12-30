"""八端采纳第一步（六配置端）：备份 → 切 0.13.4 → 逐端 CLI 冒烟 → 逐端 select。"""
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

enc = "utf-8-sig"
ROOT = Path(r"<workspace-root>")
BK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\adopt-backup")
CLI = ROOT / "tool" / "wf-runner" / "versions" / "0.13.4" / "cli.py"
ENDS = {
    "codex": "runner-config.json", "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json", "zcode": "zcode-config.json",
    "qoder": "qoder-config.json", "doubao": "doubao-config.json",
}
rows = []
for end, cfg_name in ENDS.items():
    cfg_path = ROOT / end / "bridge" / cfg_name
    bridge_path = ROOT / end / "bridge.json"
    bk = BK / end
    bk.mkdir(parents=True, exist_ok=True)
    shutil.copy(cfg_path, bk / cfg_name)
    shutil.copy(bridge_path, bk / "bridge.json")

    cfg = json.loads(cfg_path.read_text(encoding=enc))
    old_runner = cfg["runner"]
    cfg["runner"] = str(CLI.parent)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8", newline="\n")
    bridge = json.loads(bridge_path.read_text(encoding=enc))
    if isinstance(bridge.get("runner"), dict):
        bridge["runner"]["version"] = "0.13.4"
    bridge_path.write_text(json.dumps(bridge, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8", newline="\n")

    # 逐端 CLI 冒烟：prepare→next→stop
    rid = "adopt-" + end + "-" + uuid.uuid4().hex[:6]
    work = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\adopt-work")
    work.mkdir(parents=True, exist_ok=True)

    def call(op, payload, expected_rev=None):
        body = {"schemaVersion": "ai-run-protocol/v1.2" if op == "prepare" else "ai-run-protocol/v1.1",
                "kind": "request", "operation": op, "runId": rid,
                "requestId": op + "-" + uuid.uuid4().hex[:8],
                "idempotencyKey": op + "-" + uuid.uuid4().hex[:8],
                "payload": payload}
        if expected_rev is not None:
            body["expectedStateRevision"] = expected_rev
        p = work / (op + "-" + end + "-" + uuid.uuid4().hex[:6] + ".json")
        p.write_text(json.dumps(body), encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(CLI), "--config", str(cfg_path),
                            "--request", str(p)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120)
        lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
        return json.loads(lines[-1]) if lines else {"ok": False}

    prep = call("prepare", {"platform": end, "parentRunId": None,
                            "target": {"mode": "workflow", "id": "se-pipeline", "version": "1.3.0"},
                            "parameters": {"objective": "runner 0.13.4 adoption smoke"},
                            "inputSources": [], "rigor": "fast"})
    state_p = Path(json.loads(cfg_path.read_text(encoding="utf-8-sig"))["runsRoot"]) / rid / "state.json"
    rev = json.loads(state_p.read_text(encoding="utf-8"))["stateRevision"] if state_p.is_file() else 0
    nxt = call("next", {}, expected_rev=rev)
    rev2 = json.loads(state_p.read_text(encoding="utf-8"))["stateRevision"] if state_p.is_file() else rev
    stop = call("stop", {"reason": "adoption smoke"}, expected_rev=rev2)
    final = json.loads(state_p.read_text(encoding="utf-8")).get("status") if state_p.is_file() else None
    smoke_ok = bool(prep.get("ok") and nxt.get("ok") and stop.get("ok") and final == "stopped")

    rows.append({"end": end, "oldRunner": old_runner.split("versions")[-1],
                 "smoke": "PASS" if smoke_ok else "FAIL",
                 "finalStatus": final})
print(json.dumps(rows, ensure_ascii=False, indent=1))
