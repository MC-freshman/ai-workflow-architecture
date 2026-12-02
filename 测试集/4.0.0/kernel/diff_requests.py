"""比对两条路径实际发出的 prepare 请求体（归一化随机字段后逐字段 diff）。"""
import json
import sys
from pathlib import Path

VOLATILE = ("runId", "requestId", "idempotencyKey")


def load(path):
    body = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    for key in VOLATILE:
        if key in body:
            body[key] = "<volatile>"
    return body


def walk(a, b, prefix=""):
    diffs = []
    if type(a) is not type(b):
        return [(prefix, a, b)]
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a:
                diffs.append((prefix + "/" + key, "<absent>", b[key]))
            elif key not in b:
                diffs.append((prefix + "/" + key, a[key], "<absent>"))
            else:
                diffs.extend(walk(a[key], b[key], prefix + "/" + key))
    elif isinstance(a, list):
        if len(a) != len(b):
            diffs.append((prefix + "[]", "len=" + str(len(a)), "len=" + str(len(b))))
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diffs.extend(walk(x, y, prefix + "[" + str(i) + "]"))
    elif a != b:
        diffs.append((prefix, a, b))
    return diffs


def main():
    left, right = load(sys.argv[1]), load(sys.argv[2])
    diffs = walk(left, right)
    print(json.dumps({"left": sys.argv[1], "right": sys.argv[2],
                      "same": not diffs, "diffCount": len(diffs),
                      "diffs": [{"path": p, "left": l, "right": r} for p, l, r in diffs]},
                     ensure_ascii=False, indent=1))
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
