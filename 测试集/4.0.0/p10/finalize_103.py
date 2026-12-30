import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

enc = "utf-8"
vdir = Path(r"<workspace-root>\software\_gateway\versions\1.0.3")
gw = vdir / "gateway.py"
text = gw.read_text(encoding=enc)
if 'GATEWAY_VERSION = "1.0.2"' in text:
    text = text.replace('GATEWAY_VERSION = "1.0.2"', 'GATEWAY_VERSION = "1.0.3"', 1)
    gw.write_text(text, encoding=enc, newline="\n")
    print("GATEWAY_VERSION bumped")
else:
    print("GATEWAY_VERSION not found as 1.0.2 (already bumped?)")

lines = []
for p in sorted(vdir.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(vdir).as_posix())
(vdir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

cfg_path = Path(r"<workspace-root>\workbuddy\bridge\software-gateway-config.json")
rid = "p10-success-" + uuid.uuid4().hex[:6]
req = {"schema": "ai-software-call/v1", "softwareId": "dirsearch", "softwareVersion": "1.0.1",
       "capability": "version", "arguments": {},
       "runId": rid, "holder": "kernel-p10", "consented": True,
       "requestId": rid + "-req", "idempotencyKey": rid + "-idem"}
req_path = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\version-call-final.json")
req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
r = subprocess.run([sys.executable, "-B", str(gw), "--config", str(cfg_path)],
                   stdin=open(req_path, "rb"), capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=120)
resp = json.loads(r.stdout)
print("ok:", resp.get("ok"), "gatewayVersion:", resp.get("gatewayVersion"))
print("stdout:", resp.get("result", {}).get("output", {}).get("stdout", "").strip())
print("evidencePath:", resp.get("result", {}).get("evidencePath"))
ev = Path(r"<workspace-root>\workbuddy") / resp.get("result", {}).get("evidencePath", "")
print("evidence exists:", ev.is_file())
