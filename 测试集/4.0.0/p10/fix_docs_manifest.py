"""P20 文档站：把清单中所有缺失原文的条目标记 retired（11-29 归档遗留），重跑同步直到干净。"""
import json
import shutil
import subprocess
from pathlib import Path

enc = "utf-8"
mp = Path(r"<workspace-root>\docs-site\data\docs-manifest.json")
m = json.loads(mp.read_text(encoding=enc))
entries = m.get("entries") or m.get("docs") or []
if not entries:
    # 探测结构
    for k, v in m.items():
        if isinstance(v, list) and v and isinstance(v[0], dict) and "id" in v[0]:
            entries = v
            key_used = k
            break
print("manifest container entries:", len(entries))
retired = []
for e in entries:
    src = e.get("source")
    if not src:
        continue
    p = Path(r"<workspace-root>") / src
    if not p.is_file():
        e["retired"] = True
        e["retiredReason"] = "source moved to inbox/archive (2026-11-29); docs page dropped"
        retired.append(e["id"])
mp.write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
print("retired:", retired)

shutil.copy(mp, Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\docs-manifest.json.bak"))
r = subprocess.run(["node", r"<workspace-root>\docs-site\scripts\sync-docs.mjs"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
print("sync exit:", r.returncode)
print((r.stdout or "")[-400:])
if r.returncode != 0:
    print("stderr tail:", (r.stderr or "")[-300:])
