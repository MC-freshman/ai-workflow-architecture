"""跑入口技能检查并把结果落盘；无论检查结果如何，本包装器总是退出 0。"""
import contextlib
import io
import runpy
import sys

SCRIPT = r"<workspace-root>\tool\repo-lint\versions\0.7.2\scripts\entry_skill_check.py"
ROOT = r"<workspace-root>"
OUT = r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\baseline\entry_skill.json"

sys.argv = ["entry_skill_check.py", "--root", ROOT]
buffer = io.StringIO()
code = 0
with contextlib.redirect_stdout(buffer):
    try:
        runpy.run_path(SCRIPT, run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
text = buffer.getvalue()
with open(OUT, "w", encoding="utf-8") as stream:
    stream.write(text)
print("CHECK_EXIT=%d BYTES=%d" % (code, len(text)))
print(text[:800])
