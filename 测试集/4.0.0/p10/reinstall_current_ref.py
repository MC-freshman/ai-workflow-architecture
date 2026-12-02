"""三模板内核路径改为 current.json 解析；重装五端三入口（备份 orig-4/）。"""
import json
import re
import shutil
from pathlib import Path

enc = "utf-8"
S6 = Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-s6")
OLD = "E:\\ai\\tool\\wf-kernel\\versions\\1.0.0\\kernel.py"
NEW = "E:\\ai\\tool\\wf-kernel\\current.json 的 version 解析 versions\\<v>\\kernel.py"
pairs = [(S6 / "SKILL.md", "wfat"), (S6 / "SKILL-wf.md", "wf"), (S6 / "SKILL-wfa.md", "wfa")]
for f, _ in pairs:
    t = f.read_text(encoding=enc)
    t2 = t.replace(OLD, NEW)
    f.write_text(t2, encoding=enc, newline="\n")

BK = Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-s6\orig-4")
BASES = [
    Path(r"E:\ai\codex\bridge\skills"),
    Path(r"E:\ai\dsh\bridge\skills"),
    Path(r"E:\ai\.zcode\skills"),
    Path(r"E:\ai\qoder\plugins\ai-workflow-hub\skills"),
    Path(r"E:\ai\doubao\skills"),
]
count = 0
for base in BASES:
    for src, name in pairs:
        target = base / name / "SKILL.md"
        rel = BK / target.relative_to(Path(r"E:\ai"))
        if target.is_file():
            rel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(target, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
        count += 1
print(json.dumps({"installed": count, "kernel_ref": "current.json resolved"}, ensure_ascii=False))
