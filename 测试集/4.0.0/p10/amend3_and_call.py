import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

enc = "utf-8"
gw = Path(r"<workspace-root>\software\_gateway\versions\1.0.3\gateway.py")
text = gw.read_text(encoding=enc)
old = """                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None)})"""
new = """                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None),
                             'argv': argv,
                             'stdoutTail': out[-200:] or None})"""
if old in text:
    text = text.replace(old, new, 1)
    gw.write_text(text, encoding=enc, newline="\n")
    print("gateway amended (stdout tail + argv)")

vdir = gw.parent
lines = []
for p in sorted(vdir.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(vdir).as_posix())
(vdir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

cfg_path = Path(r"<workspace-root>\workbuddy\bridge\software-gateway-config.json")
req = {"schema": "ai-software-call/v1", "softwareId": "dirsearch", "softwareVersion": "1.0.1",
       "capability": "version", "arguments": {},
       "runId": "p10-success-" + uuid.uuid4().hex[:6], "holder": "kernel-p10", "consented": True}
req_path = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\version-call-103b.json")
req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
r = subprocess.run([sys.executable, "-B", str(vdir / "gateway.py"),
                    "--config", str(cfg_path)], stdin=open(req_path, "rb"),
                   capture_output=True, text=True, encoding="utf-8", timeout=120)
print("exit:", r.returncode)
print((r.stdout or "")[:900])
