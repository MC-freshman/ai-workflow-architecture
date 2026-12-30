"""发布前核查：frozenRedacted 落实、无私密路径残留、与上一版差异规模。"""
import json
import re
from pathlib import Path

enc = "utf-8-sig"
S = Path(r"<workspace-root>\workbuddy\runtime\tmp\public-staging")
P = Path(r"<workspace-root>\workbuddy\runtime\tmp\github-public")
pat = re.compile(r"C:[\\/]+Users[\\/]+wk", re.I)

em = json.loads((S / "EXPORT-MANIFEST.json").read_text(encoding=enc))
print("sourceHead:", em.get("sourceHead", "")[:12])
print("frozenRedactedFiles:", em.get("frozenRedactedFiles"))
print("redactedFiles:", len(em.get("redactedFiles", [])))
print("removedPrefixes:", em.get("removedPrefixes"))

# 抽查两份已知脱敏文件
for f in ("software/xmind-mcp/versions/1.0.1/README.md",
          "tool/repo-lint/versions/0.8.1/scripts/entry_skill_check.py"):
    t = (S / f).read_text(encoding="utf-8", errors="replace")
    print(f, "-> personal-path residue:", bool(pat.search(t)), "| placeholder:", "<local-user-path>" in t)

# 隐私扫描（全 staging 文本）
residue = []
for f in S.rglob("*"):
    if not f.is_file() or f.suffix.lower() not in (
            ".json", ".md", ".mjs", ".js", ".ts", ".txt", ".yaml", ".yml", ".py", ".html", ".css"):
        continue
    try:
        t = f.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        continue
    if pat.search(t):
        residue.append(f.relative_to(S).as_posix())
print("privacy residue files:", len(residue), residue[:6])

# runtime/inbox 泄漏检查
leak = [str(f.relative_to(S)) for f in S.rglob("*")
        if f.is_dir() and f.name in ("runtime", "inbox") and "docs-site" not in str(f)]
print("runtime/inbox dirs:", leak[:6] or "none")

# 与上一版差异规模（按相对路径 + 内容哈希粗比）
import hashlib
prev = {}
for f in P.rglob("*"):
    if f.is_file() and ".git" not in f.parts:
        prev[str(f.relative_to(P))] = hashlib.sha256(f.read_bytes()).hexdigest()
new = {}
for f in S.rglob("*"):
    if f.is_file():
        new[str(f.relative_to(S))] = hashlib.sha256(f.read_bytes()).hexdigest()
added = [k for k in new if k not in prev]
removed = [k for k in prev if k not in new]
changed = [k for k in new if k in prev and new[k] != prev[k]]
print("added:", len(added), "removed:", len(removed), "changed:", len(changed))
for k in added[:8]:
    print("  +", k)
for k in removed[:6]:
    print("  -", k)
for k in changed[:10]:
    print("  ~", k)
