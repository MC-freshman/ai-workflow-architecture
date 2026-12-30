"""wf-kernel 1.0.2：ENDS 六端 runner → 0.13.4；select×6 + pipeline E2E 验证。"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

enc = "utf-8"
ROOT = Path(r"<workspace-root>\tool\wf-kernel")
V1 = ROOT / "versions" / "1.0.1"
V2 = ROOT / "versions" / "1.0.2"
if V2.exists():
    raise SystemExit("1.0.2 exists")
shutil.copytree(V1, V2)
k = V2 / "kernel.py"
t = k.read_text(encoding=enc)
t = t.replace('"<workspace-root>\\\\tool\\\\wf-runner\\\\versions\\\\" + runner', "SENTINEL_NOPE")  # noop guard
t = t.replace('_end("0.13.1", "0.7.0", "codex", "runner-config.json")', '_end("0.13.4", "0.7.0", "codex", "runner-config.json")')
t = t.replace('_end("0.13.1", "0.7.0", "dsh", "runner-config.json")', '_end("0.13.4", "0.7.0", "dsh", "runner-config.json")')
t = t.replace('_end("0.13.3", "0.7.2", "workbuddy", "workbuddy-config.json")', '_end("0.13.4", "0.7.2", "workbuddy", "workbuddy-config.json")')
t = t.replace('_end("0.13.1", "0.7.0", "zcode", "zcode-config.json")', '_end("0.13.4", "0.7.0", "zcode", "zcode-config.json")')
t = t.replace('_end("0.13.1", "0.7.0", "qoder", "qoder-config.json")', '_end("0.13.4", "0.7.0", "qoder", "qoder-config.json")')
t = t.replace('_end("0.13.1", "0.7.0", "doubao", "doubao-config.json")', '_end("0.13.4", "0.7.0", "doubao", "doubao-config.json")')
assert "0.13.1" not in t and '("0.13.3"' not in t, "ENDS not fully switched"
k.write_text(t, encoding=enc, newline="\n")
m = json.loads((V2 / "manifest.json").read_text(encoding="utf-8-sig"))
m["version"] = "1.0.2"
(V2 / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n",
                                  encoding=enc, newline="\n")
(V2 / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "wf-kernel", "version": "1.0.2",
    "derivedFrom": "1.0.1",
    "reason": "ENDS 六端 runner 钉版随各端采纳 0.13.4 同步（配置已切换并有逐端冒烟）。1.0.1 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
lines = []
for p in sorted(V2.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(V2).as_posix())
(V2 / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")
(ROOT / "current.json").write_text(json.dumps({"version": "1.0.2"}, ensure_ascii=False, indent=1) + "\n",
                                   encoding=enc, newline="\n")
print("released wf-kernel 1.0.2")

K = str(V2 / "kernel.py")
PY = sys.executable
sel_ok = 0
for end in ("codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"):
    r = subprocess.run([PY, "-B", K, "select", "--end", end], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    ok = '"accepted": true' in (r.stdout or "") and '"verdict": "OK"' in (r.stdout or "")
    sel_ok += ok
    print("select", end, "OK" if ok else "FAIL")
r = subprocess.run([PY, "-B", K, "pipeline", "--project", "p-adopt-e2e", "--ident", "se-pipeline",
                    "--end", "workbuddy", "--stages", "2"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=300)
print("E2E:", (r.stdout or "")[:220].strip())
