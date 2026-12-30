r"""扫三仓全部冻结版本：哪些文件含个人主路径（<local-user-path>"""
import json
import re
from pathlib import Path

enc = "utf-8-sig"
ROOT = Path(r"<workspace-root>")
REPOS = ["tool", "agent", "software"]
pat = re.compile(r"C:[\\/]+Users[\\/]+wk", re.I)
out = []
for repo in REPOS:
    versions = ROOT / repo / "versions"
    if not versions.is_dir():
        continue
    for vdir in sorted(versions.iterdir()):
        if not vdir.is_dir():
            continue
        cur = ""
        cp = ROOT / repo / "current.json"
        if cp.is_file():
            try:
                cur = json.loads(cp.read_text(encoding=enc)).get("version", "")
            except Exception:  # noqa: BLE001
                pass
        hits = []
        for f in vdir.rglob("*"):
            if not f.is_file() or f.suffix.lower() not in (
                    ".json", ".md", ".mjs", ".js", ".ts", ".txt", ".yaml", ".yml", ".py"):
                continue
            try:
                t = f.read_text(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                continue
            if pat.search(t):
                hits.append(f.relative_to(vdir).as_posix())
        if hits:
            out.append({"repo": repo, "version": vdir.name, "isCurrent": vdir.name == cur,
                        "files": hits})
print(json.dumps(out, ensure_ascii=False, indent=1))
print("offending versions:", len(out))
