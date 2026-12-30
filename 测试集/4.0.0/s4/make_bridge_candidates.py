"""为缺 bridge.json 的三端生成候选 bridge（T1，命名含 candidate，不覆盖生产）。

引擎的信任门槛（resolution.py:27）要求：
  platform 非空 且 shared.readOnly 为真
本脚本只在 bridge 目录下写 <端>-bridge-candidate.json，不动任何现役文件。
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"<workspace-root>")
TARGETS = {
    "zcode": ("zcode-config.json", "0.13.1", "0.7.0"),
    "qoder": ("qoder-config.json", "0.13.1", "0.7.0"),
    "doubao": ("doubao-config.json", "0.13.1", "0.7.0"),
}


def main():
    rows = []
    for end, (cfg_name, runner, scanner) in TARGETS.items():
        cfg_path = ROOT / end / "bridge" / cfg_name
        if not cfg_path.is_file():
            rows.append({"end": end, "ok": False, "reason": "config missing"})
            continue
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        candidate = {
            "schema": "ai-platform-descriptor/v2",
            "platform": end,
            "shared": {"readOnly": True},
            "runner": cfg.get("runner") or {"version": runner},
            "contractsRelease": cfg.get("contractsRelease") or "1.6.0",
            "scannerRelease": cfg.get("scannerRelease") or scanner,
            "sourceOfTruth": {
                "note": "候选件：由平台 config 派生，仅用于补齐引擎要求的 bridge.json 信任字段",
                "derivedFrom": cfg_name,
                "authority": "config",
            },
        }
        out = ROOT / end / "bridge" / (end + "-bridge-candidate.json")
        out.write_text(json.dumps(candidate, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8", newline="\n")
        rows.append({"end": end, "ok": True, "written": out.name,
                     "platform": end, "readOnly": True})
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
