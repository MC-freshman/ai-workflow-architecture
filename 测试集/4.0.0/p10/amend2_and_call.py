"""1.0.3 第二次候选修订 + 网关配置 environmentAllow + 重跑。"""
import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

enc = "utf-8"
gw = Path(r"<workspace-root>\software\_gateway\versions\1.0.3\gateway.py")
text = gw.read_text(encoding=enc)
old = """                            {'softwareId': manifest['id'], 'exit': proc.returncode,
                             'expected': expected})"""
new = """                            {'softwareId': manifest['id'], 'exit': proc.returncode,
                             'expected': expected,
                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None)})"""
if old in text:
    text = text.replace(old, new, 1)
    gw.write_text(text, encoding=enc, newline="\n")
    print("gateway amended (stderr tail)")

cfg_path = Path(r"<workspace-root>\workbuddy\bridge\software-gateway-config.json")
cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
cfg["environmentAllow"] = ["SYSTEMROOT", "WINDIR", "COMPUTERNAME", "USERPROFILE",
                           "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "PROGRAMDATA"]
cfg["x-environment-allow-note"] = "2026-11-30 P10：给配方子进程最小可用 Windows 环境（pkg_resources 需要 SYSTEMROOT 等）"
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
print("config environmentAllow set")

vdir = gw.parent
lines = []
for p in sorted(vdir.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(vdir).as_posix())
(vdir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

req = {"schema": "ai-software-call/v1", "softwareId": "dirsearch", "softwareVersion": "1.0.1",
       "capability": "version", "arguments": {},
       "runId": "p10-success-" + uuid.uuid4().hex[:6], "holder": "kernel-p10", "consented": True}
req_path = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p10\version-call-103.json")
req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
r = subprocess.run([sys.executable, "-B", str(vdir / "gateway.py"),
                    "--config", str(cfg_path)], stdin=open(req_path, "rb"),
                   capture_output=True, text=True, encoding="utf-8", timeout=120)
print("exit:", r.returncode)
print("stdout:", (r.stdout or "")[:500])
if r.stderr:
    print("stderr tail:", r.stderr[-200:])
