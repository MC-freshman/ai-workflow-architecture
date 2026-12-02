"""三入口齐：wf/wfa 统一模板安装到五端（备份 orig-3/）。"""
import json
import shutil
from pathlib import Path

BK = Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-s6\orig-3")
PAIRS = [
    (Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-s6\SKILL-wf.md"), "wf"),
    (Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-s6\SKILL-wfa.md"), "wfa"),
]
BASES = [
    Path(r"E:\ai\codex\bridge\skills"),
    Path(r"E:\ai\dsh\bridge\skills"),
    Path(r"E:\ai\.zcode\skills"),
    Path(r"E:\ai\qoder\plugins\ai-workflow-hub\skills"),
    Path(r"E:\ai\doubao\skills"),
]
rows = []
for base in BASES:
    for src, name in PAIRS:
        target = base / name / "SKILL.md"
        rel = BK / target.relative_to(Path(r"E:\ai"))
        existed = target.is_file()
        if existed:
            rel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(target, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
        rows.append({"end": base.parent.name if "plugins" not in str(base) else "qoder",
                     "entry": name, "replaced": existed})
print(json.dumps(rows, ensure_ascii=False, indent=1))
