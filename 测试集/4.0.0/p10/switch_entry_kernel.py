"""P19：统一入口 SKILL.md 内核路径切到 tool/wf-kernel/versions/1.0.0，重装五端（备份 orig-2/）。"""
import hashlib
import json
import shutil
from pathlib import Path

enc = "utf-8"
STAGE = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\SKILL.md")
text = STAGE.read_text(encoding=enc)
OLD = "<workspace-root>\\测试集\\4.0.0\\kernel\\kernel.py"
NEW = "<workspace-root>\\tool\\wf-kernel\\versions\\1.0.0\\kernel.py"
if OLD not in text:
    raise SystemExit("staging template does not reference the test-set kernel path")
text = text.replace(OLD, NEW)
STAGE.write_text(text, encoding=enc, newline="\n")

BK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\orig-2")
TARGETS = [
    Path(r"<workspace-root>\codex\bridge\skills\wfat\SKILL.md"),
    Path(r"<workspace-root>\dsh\bridge\skills\wfat\SKILL.md"),
    Path(r"<workspace-root>\.zcode\skills\wfat\SKILL.md"),
    Path(r"<workspace-root>\qoder\plugins\ai-workflow-hub\skills\wfat\SKILL.md"),
    Path(r"<workspace-root>\doubao\skills\wfat\SKILL.md"),
]
rows = []
for target in TARGETS:
    rel = BK / target.relative_to(Path(r"<workspace-root>"))
    rel.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(target, rel)
    shutil.copy(STAGE, target)
    rows.append({"target": str(target),
                 "switched": OLD[:24] + "..." + " -> " + NEW[:24] + "..."})
print(json.dumps(rows, ensure_ascii=False, indent=1))
