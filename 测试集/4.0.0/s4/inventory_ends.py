"""S4 六端配置面盘点：逐端读出配置、入口技能、bridge 一致性，形成可判定的就绪表。

只读；不建 run、不改任何配置。
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"<workspace-root>")
ENDS = ["codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"]
CONFIG_CANDIDATES = {
    "codex": ["bridge/runner-config.json", "bridge/bridge.json"],
    "dsh": ["bridge/runner-config.json", "bridge/bridge.json"],
    "workbuddy": ["bridge/workbuddy-config.json", "bridge/bridge.json", "bridge/bridge/bridge.json"],
    "zcode": ["bridge/zcode-config.json", "bridge/bridge.json"],
    "qoder": ["bridge/qoder-config.json", "bridge/bridge.json"],
    "doubao": ["bridge/doubao-config.json", "bridge/bridge.json"],
}
SKILL_DIRS = {
    "codex": ["bridge/skills", ".codex/skills"],
    "dsh": ["bridge/skills"],
    "workbuddy": ["skills", "bridge/skills"],
    "zcode": [".zcode/skills", "skills"],
    "qoder": ["plugins/ai-workflow-hub/skills", "skills"],
    "doubao": ["skills", "bridge/skills"],
}
ENTRY_SKILLS = ["wf", "wfa", "wfat"]


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        return {"__error": type(exc).__name__ + ": " + str(exc)[:80]}


def pick(config, keys):
    for key in keys:
        if isinstance(config.get(key), dict):
            return config[key]
    return {}


def version_of(value):
    if isinstance(value, dict):
        return value.get("version")
    if isinstance(value, str):
        return Path(value.rstrip("\\/")).name
    return None


def main():
    rows = []
    for end in ENDS:
        base = ROOT / end
        row = {"end": end, "exists": base.is_dir(), "configs": {}, "runner": None,
               "contracts": None, "scanner": None, "entrySkills": {}, "gaps": []}
        if not base.is_dir():
            row["gaps"].append("平台目录不存在")
            rows.append(row)
            continue

        main_config = None
        for rel in CONFIG_CANDIDATES[end]:
            path = base / rel
            if not path.is_file():
                continue
            data = load(path)
            if "__error" in data:
                row["configs"][rel] = data["__error"]
                continue
            has_runner = "runner" in data
            row["configs"][rel] = {"hasRunner": has_runner,
                                   "runnerVersion": version_of(data.get("runner")),
                                   "hasBridge": "bridge" in data or "platform" in data}
            if main_config is None and (has_runner or "platform" in data):
                main_config = data
                row["runner"] = version_of(data.get("runner"))

        if main_config:
            row["contracts"] = version_of(main_config.get("contractsRelease")
                                          or main_config.get("contracts")
                                          or main_config.get("contractsPath"))
            row["scanner"] = version_of(main_config.get("scannerRelease")
                                        or main_config.get("scanner")
                                        or main_config.get("scannerPath"))

        for rel in SKILL_DIRS[end]:
            d = base / rel
            if d.is_dir():
                present = [name for name in ENTRY_SKILLS if (d / ("wfat" if name == "wfat" else name)).exists()
                           or any(p.name.startswith(name) for p in d.glob("*"))]
                row["entrySkills"][rel] = sorted(set(present))

        for name in ENTRY_SKILLS:
            found = any(name in (dirs or []) for dirs in row["entrySkills"].values())
            if not found:
                row["gaps"].append("缺入口 " + name)

        if row["runner"] is None:
            row["gaps"].append("配置未声明 runner")

        rows.append(row)

    summary = {
        "ends": rows,
        "total": len(rows),
        "withConfig": sum(1 for r in rows if r["runner"]),
        "completeEntries": sum(1 for r in rows if not [g for g in r["gaps"] if g.startswith("缺入口")]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
