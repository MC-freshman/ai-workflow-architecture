"""O8 检查器：入口技能不得硬编码共享资源版本号（示例：wfat 驱动路径）。

用法：python -B scripts/entry_skill_check.py --root E:\\ai [--root <local-user-path>
退出码 0 = 无硬编码，1 = 有（JSON 列出）。
"""
import argparse
import json
import pathlib
import re
import sys

sys.dont_write_bytecode = True

PATTERN = re.compile(r"team-group[\\/]+versions[\\/]+\d+\.\d+\.\d+")
NAMES = ("SKILL.md",)


def scan(roots):
    hits = []
    for root in roots:
        base = pathlib.Path(root)
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.name not in NAMES:
                continue
            try:
                if not p.is_file():
                    continue
                text = p.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError, RuntimeError):
                continue
            for m in PATTERN.finditer(text):
                hits.append({"path": str(p), "match": m.group(0)})
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", action="append", required=True)
    args = ap.parse_args()
    hits = scan(args.root)
    print(json.dumps({"schema": "ai-entry-skill-check/v1", "roots": args.root,
                      "findings": hits, "count": len(hits), "ok": not hits}, ensure_ascii=False))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
