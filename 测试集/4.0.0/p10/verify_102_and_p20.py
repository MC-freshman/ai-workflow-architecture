"""1.0.2 修复后：六端 select + pipeline E2E + P20 静态同源核查。"""
import json
import subprocess
import sys
from pathlib import Path

K = r"<workspace-root>\tool\wf-kernel\versions\1.0.2\kernel.py"
PY = sys.executable
ok_all = True
for end in ("codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"):
    r = subprocess.run([PY, "-B", K, "select", "--end", end], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    ok = '"accepted": true' in (r.stdout or "") and '"verdict": "OK"' in (r.stdout or "")
    ok_all &= ok
    print("select", end, "OK" if ok else "FAIL")
print("select_all:", ok_all)

r = subprocess.run([PY, "-B", K, "pipeline", "--project", "p-adopt-e2e2", "--ident", "se-pipeline",
                    "--end", "workbuddy", "--stages", "2"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=300)
print("E2E:", (r.stdout or "")[:260].strip())

# P20 静态同源核查：管理台是否读同一配置/桥/契约事实
admin = Path(r"<workspace-root>\architecture-manager\src")
hits = {"workbuddy-config": 0, "bridge.json": 0, "conformDigest": 0, "scannerRelease": 0}
for p in admin.rglob("*.mjs"):
    try:
        t = p.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        continue
    hits["workbuddy-config"] += t.count("workbuddy-config.json")
    hits["bridge.json"] += t.count("bridge.json")
    hits["conformDigest"] += t.count("conformDigest")
    hits["scannerRelease"] += t.count("scannerRelease")
print("P20 static hits:", json.dumps(hits))
