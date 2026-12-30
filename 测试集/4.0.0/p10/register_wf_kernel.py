import json
import subprocess
import sys
from pathlib import Path

enc = "utf-8-sig"
reg_path = Path(r"<workspace-root>\tool\registry.json")
reg = json.loads(reg_path.read_text(encoding=enc))
print("registry keys:", list(reg.keys()))
container = None
for key in ("tools", "resources", "entries", "registry"):
    v = reg.get(key)
    if isinstance(v, list):
        container = key
        break
if container is None:
    reg["tools"] = [{"id": "wf-kernel", "current": "wf-kernel/current.json",
                     "enabled": True, "kind": "tool"}]
    container = "tools (new)"
else:
    names = [e.get("id") for e in reg[container] if isinstance(e, dict)]
    if "wf-kernel" not in names:
        reg[container].append({"id": "wf-kernel", "current": "wf-kernel/current.json",
                               "enabled": True, "kind": "tool"})
reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
print("registered under:", container)

r = subprocess.run([sys.executable, "-B", r"<workspace-root>\tool\wf-kernel\versions\1.0.0\kernel.py",
                    "select", "--end", "workbuddy"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=120)
ok = '"accepted": true' in (r.stdout or "")
print("select after registry edit:", "OK" if ok else ("FAIL: " + (r.stderr or r.stdout)[:240]))
