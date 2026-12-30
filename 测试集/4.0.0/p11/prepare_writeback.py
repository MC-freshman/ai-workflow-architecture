"""P19 写回准备：为三家双来源平台生成 bridge 的候选件（不改生产）。

规则：config 是权威，bridge.json 的 runner 字段是滞后副本。
产物：<platform>/bridge/bridge-candidate.json，只改 runner 一处，其余逐字节保留。
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"<workspace-root>")
WHITELIST = {
    "codex": "runner-config.json",
    "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json",
}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def version_of(value):
    if isinstance(value, dict):
        return value.get("version") or Path(str(value.get("release") or "")).name or None
    if isinstance(value, str):
        return Path(value.rstrip("\\/")).name or None
    return None


def main():
    rows = []
    for platform, cfg_name in WHITELIST.items():
        bridge_dir = ROOT / platform / "bridge"
        bridge_path = bridge_dir / "bridge.json"
        cfg_path = bridge_dir / cfg_name
        if not bridge_path.is_file() or not cfg_path.is_file():
            rows.append({"platform": platform, "state": "missing-input"})
            continue

        bridge = load(bridge_path)
        cfg = load(cfg_path)
        want = version_of(cfg.get("runner"))
        have = version_of(bridge.get("runner"))
        if want is None:
            rows.append({"platform": platform, "state": "config has no runner"})
            continue

        candidate = json.loads(json.dumps(bridge))  # deep copy
        if isinstance(candidate.get("runner"), dict):
            candidate["runner"]["version"] = want
        else:
            candidate["runner"] = want

        out = bridge_dir / "bridge-candidate.json"
        out.write_text(json.dumps(candidate, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8", newline="\n")
        rows.append({"platform": platform, "bridge": str(bridge_path.name),
                     "candidate": out.name, "from": have, "to": want,
                     "changed": have != want,
                     "state": "written"})

    print(json.dumps({"rows": rows,
                      "needWriteBack": [r["platform"] for r in rows if r.get("changed")]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
