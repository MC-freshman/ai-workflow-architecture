"""发布 wf-runner 0.13.4（D-1：INVALID_REQUEST 透出 str(exc)）+ fanout 正向探针 + 改进演示。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

enc = "utf-8"

# ---------- 1: 发布 0.13.4 ----------
src = Path(r"<workspace-root>\tool\wf-runner\versions\0.13.3")
dst = Path(r"<workspace-root>\tool\wf-runner\versions\0.13.4")
if dst.exists():
    raise SystemExit("0.13.4 exists")
shutil.copytree(src, dst)
cli = dst / "cli.py"
t = cli.read_text(encoding=enc)
OLD = '''        _emit(_envelope("INVALID_REQUEST", "request or review payload is not valid", rid=rid, op=op, run_id=run_id,'''
NEW = '''        _emit(_envelope("INVALID_REQUEST", "request or review payload is not valid: " + str(e)[:300], rid=rid, op=op, run_id=run_id,'''
assert OLD in t, "cli anchor"
t = t.replace(OLD, NEW, 1)
cli.write_text(t, encoding=enc, newline="\n")
m = json.loads((dst / "manifest.json").read_text(encoding="utf-8-sig"))
m["version"] = "0.13.4"
(dst / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n",
                                   encoding=enc, newline="\n")
(dst / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "wf-runner", "version": "0.13.4",
    "derivedFrom": "0.13.3",
    "reason": "D-1 修复：INVALID_REQUEST 的 message 透出 str(exc) 前 300 字（diagnosticRef 仍保留）。"
              "0.13.3 字节零改动。发布≠采纳：各端 config 仍钉各自版本。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
lines = []
for p in sorted(dst.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(dst).as_posix())
(dst / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")
cur = Path(r"<workspace-root>\tool\wf-runner\current.json")
old = json.loads(cur.read_text(encoding="utf-8-sig"))["version"]
cur.write_text(json.dumps({"version": "0.13.4"}, ensure_ascii=False, indent=1) + "\n",
               encoding=enc, newline="\n")
print(json.dumps({"released": "0.13.4", "oldPointer": old,
                  "adoption": "各端 config 未动（发布≠采纳）"}, ensure_ascii=False))

# ---------- 2: D-1 改进演示（坏请求直打 0.13.4）----------
work = Path(tempfile.mkdtemp(prefix="d1-demo-"))
rid = "d1-demo-" + uuid.uuid4().hex[:6]
bad = {"schemaVersion": "ai-run-protocol/v1.2", "kind": "request", "operation": "prepare",
       "runId": rid, "requestId": rid, "idempotencyKey": rid,
       "payload": {"platform": "workbuddy", "parentRunId": None,
                   "target": {"mode": "workflow", "id": "se-pipeline", "version": "1.3.0"},
                   "parameters": {"objective": "x"}, "inputSources": [], "rigor": "fast",
                   "scenario": None}}
rp = work / "req.json"
rp.write_text(json.dumps(bad), encoding="utf-8")
r = subprocess.run([sys.executable, "-B", str(dst / "cli.py"), "--config",
                    r"<workspace-root>\workbuddy\bridge\workbuddy-config.json", "--request", str(rp)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
print("== D-1 演示（0.13.4）==")
print((r.stdout or "")[:420])

# ---------- 3: fanout 正向探针（1.1.1，mock submit）----------
spec = __import__("importlib.util", fromlist=["util"]).util
import importlib.util  # noqa: E402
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
    "runId": run_id, "status": "running",
    "activeAttempt": {"stageId": "FANOUT_1", "attempt": 1, "inputSha256": "x"},
}), encoding="utf-8")
(base / "team" / "stage-map.json").write_text(json.dumps({
    "fanout": {"FANOUT_1": [{"worker": "w", "stage": "S"}]},
    "agents": {"w": "w"},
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
print("== fanout 正向（1.1.1）==")
print("op:", captured.get("op"), "| fanoutStatus:", captured.get("payload", {}).get("status"))
print("branches:", [b["status"] for b in captured.get("payload", {}).get("branches", [])])
