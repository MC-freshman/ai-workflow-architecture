import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

enc = "utf-8"
gw = Path(r"<workspace-root>\software\_gateway\versions\1.0.3\gateway.py")
text = gw.read_text(encoding=enc)
old = """            argv = []
            for token in version_call:
                if token == '${pythonPath}/python.exe':
                    argv.append((self.config.get('interpreterAliases') or {}).get('PPython') or interpreter)
                elif Path(token).is_absolute():
                    argv.append(token)
                else:
                    argv.append(str(body.parent / token))"""
new = """            argv = []
            for token in version_call:
                if token.startswith('${') and token.endswith('.exe}'):
                    name = token[2:-6]
                    argv.append((self.config.get('interpreterAliases') or {}).get(name)
                                or interpreter)
                elif token == '${pythonPath}/python.exe':
                    argv.append((self.config.get('interpreterAliases') or {}).get('PPython') or interpreter)
                else:
                    argv.append(token)"""
if old not in text:
    print("ANCHOR MISS")
    raise SystemExit(1)
text = text.replace(old, new, 1)
gw.write_text(text, encoding=enc, newline="\n")
print("gateway amended (token passthrough)")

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
req_path = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\version-call-103c.json")
req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
r = subprocess.run([sys.executable, "-B", str(vdir / "gateway.py"),
                    "--config", str(cfg_path)], stdin=open(req_path, "rb"),
                   capture_output=True, text=True, encoding="utf-8", timeout=120)
print("exit:", r.returncode)
print((r.stdout or "")[:700])
