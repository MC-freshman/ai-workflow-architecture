"""候选路径：一次调用跑完两项缺项检查并落一份可校验摘要。"""
import hashlib
import json
import runpy
import sys
from pathlib import Path

SCRIPTS = Path(r"<workspace-root>\tool\repo-lint\versions\0.7.2\scripts")
BYTECODE = SCRIPTS / "bytecode_check.py"
ENTRY = SCRIPTS / "entry_skill_check.py"
ENTRY_ROOTS = [r"<workspace-root>\.zcode\skills", r"<workspace-root>\workbuddy\skills",
               r"<workspace-root>\qoder\plugins\ai-workflow-hub\skills",
               r"<workspace-root>\doubao\skills", r"<workspace-root>\codex\bridge\skills"]
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-audit\candidate-result.json")


def run(script, argv):
    saved = sys.argv
    sys.argv = [str(script), *argv]
    code = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
    finally:
        sys.argv = saved
    return code


def main():
    byte_code = run(BYTECODE, ["--root", r"<workspace-root>"])
    entry_args = []
    for root in ENTRY_ROOTS:
        entry_args += ["--root", root]
    entry_code = run(ENTRY, entry_args)
    body = {"schema": "4.0-audit/check-bundle/v1",
            "bytecodeExit": byte_code, "entryExit": entry_code}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps({"bundle": text, "sha256": hashlib.sha256(text.encode()).hexdigest(),
                      "path": str(OUT)}, ensure_ascii=False))
    return 0 if byte_code == 0 and entry_code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
