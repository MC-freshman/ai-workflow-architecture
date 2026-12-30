"""三模板内核路径改为 current.json 解析；重装五端三入口（备份 orig-4/）。"""
import json
import re
import shutil
from pathlib import Path

enc = "utf-8"
S6 = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6")
OLD = "<workspace-root>\\tool\\wf-kernel\\versions\\1.0.0\\kernel.py"
NEW = "<workspace-root>\\tool\\wf-kernel\\current.json 的 version 解析 versions\\<v>\\kernel.py"
pairs = [(S6 / "SKILL.md", "wfat"), (S6 / "SKILL-wf.md", "wf"), (S6 / "SKILL-wfa.md", "wfa")]
for f, _ in pairs:
    t = f.read_text(encoding=enc)
    t2 = t.replace(OLD, NEW)
    f.write_text(t2, encoding=enc, newline="\n")

BK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\orig-4")
BASES = [
    Path(r"<workspace-root>\codex\bridge\skills"),
    Path(r"<workspace-root>\dsh\bridge\skills"),
    Path(r"<workspace-root>\.zcode\skills"),
    Path(r"<workspace-root>\qoder\plugins\ai-workflow-hub\skills"),
    Path(r"<workspace-root>\doubao\skills"),
]
count = 0
for base in BASES:
    for src, name in pairs:
        target = base / name / "SKILL.md"
        rel = BK / target.relative_to(Path(r"<workspace-root>"))
        if target.is_file():
            rel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(target, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
        count += 1
print(json.dumps({"installed": count, "kernel_ref": "current.json resolved"}, ensure_ascii=False))
