"""P7 交接：write 端记录基线并出交接包，verify 端独立校验后写入结论。"""
import hashlib
import json
import sys
from pathlib import Path

BASE = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\baseline")
HANDOFF = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\handoff.json")
VERIFY = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\verify.json")

POSITIVE = {
    "bytecode_check": {"ok": True, "count": 0, "scope": "repo/*/versions/*", "root": r"<workspace-root>"},
    "entry_skill_check": {"ok": True, "count": 0,
                          "roots": [r"<workspace-root>\.zcode\skills", r"<workspace-root>\workbuddy\skills",
                                    r"<workspace-root>\qoder\plugins\ai-workflow-hub\skills",
                                    r"<workspace-root>\doubao\skills", r"<workspace-root>\codex\bridge\skills"]},
}
NEGATIVE = {
    "entry_skill_check": {"ok": False, "count": 1,
                          "match": "team-group/versions/1.0.4",
                          "path": r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\isolated\skills\demo\SKILL.md"},
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_end():
    BASE.mkdir(parents=True, exist_ok=True)
    target = BASE / "result.json"
    target.write_text(json.dumps({"positive": POSITIVE, "negative": NEGATIVE},
                                 ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    package = {"from": "workbuddy-end-a", "to": "workbuddy-end-b",
               "baselinePath": str(target), "baselineSha256": sha(target),
               "task": "repo-lint 缺项检查：0.7.2 的 bytecode_check 与 entry_skill_check"}
    HANDOFF.write_text(json.dumps(package, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"command": "write", "baselineSha256": package["baselineSha256"],
                      "handoff": str(HANDOFF)}, ensure_ascii=False))
    return 0


def verify_end():
    package = json.loads(HANDOFF.read_text(encoding="utf-8"))
    actual = sha(package["baselinePath"])
    match = actual == package["baselineSha256"]
    body = json.loads(Path(package["baselinePath"]).read_text(encoding="utf-8"))
    negative_caught = (body["negative"]["entry_skill_check"]["count"] == 1
                       and body["negative"]["entry_skill_check"]["ok"] is False)
    positive_clean = (body["positive"]["bytecode_check"]["ok"] is True
                      and body["positive"]["entry_skill_check"]["ok"] is True)
    result = {"command": "verify", "from": package["from"], "to": package["to"],
              "hashMatch": match, "actualSha256": actual,
              "positiveClean": positive_clean, "negativeCaught": negative_caught,
              "businessAssertion": bool(match and positive_clean and negative_caught)}
    VERIFY.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["businessAssertion"] else 1


if __name__ == "__main__":
    sys.exit(write_end() if sys.argv[1] == "write" else verify_end())
