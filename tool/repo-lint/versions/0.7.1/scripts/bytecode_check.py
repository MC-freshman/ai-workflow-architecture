"""D-180 self-check: interpreter bytecode inside published release directories only.

Usage: python -B scripts/bytecode_check.py --root E:\\ai
Scope: paths under <repo>/<resource>/versions/<semver>/ — the released tree.
Non-release bodies (platform runtime, software bodies, caches) are out of scope by design.
Exit 0 = clean, 1 = findings (JSON on stdout). Nothing is deleted.
"""
import argparse
import json
import pathlib
import sys

sys.dont_write_bytecode = True

REPOS = ("tool", "agent", "software")


def findings(root):
    hits = []
    for repo in REPOS:
        base = pathlib.Path(root) / repo
        if not base.is_dir():
            continue
        for row in base.rglob("*"):
            if not row.is_file():
                continue
            rel = row.relative_to(root).as_posix()
            parts = rel.split("/")
            if "versions" not in parts:
                continue
            if "__pycache__" in parts or rel.lower().endswith((".pyc", ".pyo")):
                hits.append(rel)
    return sorted(hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    hits = findings(args.root)
    print(
        json.dumps(
            {
                "schema": "ai-release-bytecode-check/v1",
                "root": args.root,
                "scope": "repo/*/versions/*",
                "findings": hits,
                "count": len(hits),
                "ok": not hits,
            },
            ensure_ascii=False,
        )
    )
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
