"""发布 team-group 1.1.0：复制 1.0.4 → 覆盖候选 wfat_driver（D-2 修复）→ bump manifest → sums → 切指针。"""
import hashlib
import json
import shutil
from pathlib import Path

enc = "utf-8"
SRC = Path(r"<workspace-root>\tool\team-group\versions\1.0.4")
DST = Path(r"<workspace-root>\tool\team-group\versions\1.1.0")
CAND = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p2\candidate\wfat_driver.py")

if DST.exists():
    raise SystemExit("1.1.0 already exists")
shutil.copytree(SRC, DST)
shutil.copy(CAND, DST / "wfat_driver.py")

manifest = json.loads((DST / "manifest.json").read_text(encoding="utf-8-sig"))
manifest["version"] = "1.1.0"
(DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                   encoding=enc, newline="\n")
(DST / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "team-group", "version": "1.1.0",
    "derivedFrom": "1.0.4",
    "reason": "D-2 修复：REVIEW blocked 时先落盘该次输出再抛 Rejected，repair 可读 targets；"
              "候选补丁（runtime/tmp/4.0.0-p2/candidate，四例 harness 已验）。1.0.4 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")

lines = []
for p in sorted(DST.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(DST).as_posix())
(DST / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

cur = Path(r"<workspace-root>\tool\team-group\current.json")
old = json.loads(cur.read_text(encoding="utf-8-sig"))["version"]
cur.write_text(json.dumps({"version": "1.1.0"}, ensure_ascii=False, indent=1) + "\n",
               encoding=enc, newline="\n")
print(json.dumps({"released": "1.1.0", "oldPointer": old, "candidateSha": 
                  hashlib.sha256((DST / "wfat_driver.py").read_bytes()).hexdigest()[:16]},
                 ensure_ascii=False, indent=1))
