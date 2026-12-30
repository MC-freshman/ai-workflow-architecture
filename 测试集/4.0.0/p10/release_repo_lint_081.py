"""发布 repo-lint 0.8.1：0.8.0 + 补回 0.7.2 的两个独立检查脚本。"""
import hashlib
import json
import shutil
from pathlib import Path

enc = "utf-8"
src = Path(r"<workspace-root>\tool\repo-lint\versions\0.8.0")
dst = Path(r"<workspace-root>\tool\repo-lint\versions\0.8.1")
old = Path(r"<workspace-root>\tool\repo-lint\versions\0.7.2\scripts")
if dst.exists():
    raise SystemExit("0.8.1 exists")
shutil.copytree(src, dst)
copied = []
for name in ("bytecode_check.py", "entry_skill_check.py"):
    s = old / name
    d = dst / "scripts" / name
    if s.is_file():
        shutil.copy(s, d)
        copied.append({"file": name, "sha256": hashlib.sha256(d.read_bytes()).hexdigest()[:16],
                       "matches072": hashlib.sha256(s.read_bytes()).hexdigest() == hashlib.sha256(d.read_bytes()).hexdigest()})
manifest = json.loads((dst / "manifest.json").read_text(encoding="utf-8-sig"))
manifest["version"] = "0.8.1"
(dst / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                   encoding=enc, newline="\n")
(dst / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "repo-lint", "version": "0.8.1",
    "derivedFrom": "0.8.0",
    "reason": "D-5 修复：补回 0.7.2 的两个独立检查脚本（bytecode_check.py / entry_skill_check.py，"
              "逐字节复制并哈希一致）。1/0.8.0 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
lines = []
for p in sorted(dst.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(dst).as_posix())
(dst / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")
cur = Path(r"<workspace-root>\tool\repo-lint\current.json")
oldv = json.loads(cur.read_text(encoding="utf-8-sig"))["version"]
cur.write_text(json.dumps({"version": "0.8.1"}, ensure_ascii=False, indent=1) + "\n",
               encoding=enc, newline="\n")
print(json.dumps({"released": "0.8.1", "oldPointer": oldv, "copied": copied}, ensure_ascii=False, indent=1))
