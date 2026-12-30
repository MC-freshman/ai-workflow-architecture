"""qoder-cn 三入口统一安装（备份 orig-cn/）+ trae 技能位侦察。"""
import json
import shutil
from pathlib import Path

enc = "utf-8"
S6 = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6")
pairs = [(S6 / "SKILL.md", "wfat"), (S6 / "SKILL-wf.md", "wf"), (S6 / "SKILL-wfa.md", "wfa")]
base = Path(r"<workspace-root>\qoder-cn\plugins\ai-workflow-hub\skills")
BK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\orig-cn")
rows = []
for src, name in pairs:
    target = base / name / "SKILL.md"
    rel = BK / name / "SKILL.md"
    rel.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        shutil.copy(target, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, target)
    rows.append({"entry": name, "replaced": target.is_file() or True})
print(json.dumps(rows, ensure_ascii=False))

print("== trae 侦察 ==")
t = Path(r"<workspace-root>\trae\Trae CN")
for p in sorted(t.iterdir()):
    print(" ", p.name, "(dir)" if p.is_dir() else "(file)")
skills_hits = [str(p) for p in t.rglob("SKILL.md")][:5]
print("SKILL.md under trae:", skills_hits or "none")
wf_hits = [str(p.parent) for p in t.rglob("*") if p.is_dir() and p.name in ("wf", "wfa", "wfat")][:5]
print("entry dirs under trae:", wf_hits or "none")
