r"""修正版扫描：software 为三级布局（<配方>/versions/<semver>）。"""
import json
import re
from pathlib import Path

enc = "utf-8-sig"
ROOT = Path(r"<workspace-root>")
pat = re.compile(r"C:[\\/]+Users[\\/]+wk", re.I)
TEXT_SUFFIXES = (".json", ".md", ".mjs", ".js", ".ts", ".txt", ".yaml", ".yml", ".py", ".html", ".css")


def scan_version(vdir, repo, recipe, cur):
    hits = []
    for f in vdir.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            t = f.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        if pat.search(t):
            hits.append(f.relative_to(vdir).as_posix())
    if hits:
        return {"repo": repo, "recipe": recipe, "version": vdir.name,
                "isCurrent": vdir.name == cur, "files": hits}
    return None


out = []
for repo in ("tool", "agent"):
    for item in sorted((ROOT / repo).iterdir()):
        if not item.is_dir() or item.name.startswith("."):
            continue
        versions = item / "versions"
        if not versions.is_dir():
            continue
        cur = ""
        cp = item / "current.json"
        if cp.is_file():
            cur = json.loads(cp.read_text(encoding=enc)).get("version", "")
        for vd in sorted(versions.iterdir()):
            if vd.is_dir() and vd.name[0].isdigit():
                r = scan_version(vd, repo, item.name, cur)
                if r:
                    out.append(r)
for recipe in sorted((ROOT / "software").iterdir()):
    if not recipe.is_dir() or recipe.name.startswith("_") and recipe.name != "_gateway":
        continue
    cur = ""
    cp = ROOT / "software" / recipe.name / "current.json"
    if cp.is_file():
        cur = json.loads(cp.read_text(encoding=enc)).get("version", "")
    for vd in sorted((recipe / "versions").iterdir() if (recipe / "versions").is_dir() else []):
        if vd.is_dir() and vd.name[0].isdigit():
            r = scan_version(vd, "software", recipe.name, cur)
            if r:
                out.append(r)
print(json.dumps(out, ensure_ascii=False, indent=1))
print("offending versions:", len(out))
