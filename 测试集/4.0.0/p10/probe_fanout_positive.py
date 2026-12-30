"""fanout 正向探针（1.1.1，mock submit）。"""
import importlib.util
import json
import tempfile
from pathlib import Path

spec2 = importlib.util.spec_from_file_location(
    "drv111", r"<workspace-root>\tool\team-group\versions\1.1.1\wfat_driver.py")
mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(mod)
root = Path(tempfile.mkdtemp(prefix="d2-positive-"))
run_id = "t-fan"
base = root / run_id
child = root / (run_id + "-fanout_1-1")
(child / "evidence").mkdir(parents=True)
(base / "team").mkdir(parents=True)
(base / "run-lock.json").write_text("{}", encoding="utf-8")
(child / "run-lock.json").write_text("{}", encoding="utf-8")
(child / "state.json").write_text(json.dumps({"runId": child.name, "status": "succeeded"}), encoding="utf-8")
(base / "state.json").write_text(json.dumps({
    "runId": run_id, "status": "running", "stateRevision": 5,
    "activeAttempt": {"stageId": "FANOUT_1", "attempt": 1, "inputSha256": "x"},
}), encoding="utf-8")
(base / "team" / "stage-map.json").write_text(json.dumps({
    "fanout": {"FANOUT_1": [{"worker": "w", "stage": "S"}]},
    "agents": {"w": "w"},
}), encoding="utf-8")
(base / "plan.json").write_text(json.dumps({
    "stages": [{"id": "FANOUT_1", "gates": []}],
    "gateDefinitions": {},
}), encoding="utf-8")
drv = mod.Driver.__new__(mod.Driver)
drv.runs = root
captured = {}


def fake_call(operation, rid_, payload, expected_rev=None):
    captured["op"] = operation
    captured["payload"] = payload
    return {"ok": True, "result": {}}, None


drv.call = fake_call
out = drv.complete_fanout(run_id)
print("op:", captured.get("op"), "| fanoutStatus:", captured.get("payload", {}).get("status"))
print("branches:", [b["status"] for b in captured.get("payload", {}).get("branches", [])])
print("guard_rejected:", False)
