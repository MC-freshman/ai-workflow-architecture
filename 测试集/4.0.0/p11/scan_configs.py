"""P11 盘点：六端重复选版字段与漂移。只读。"""
import json
import sys
from pathlib import Path

ROOT = Path(r"<workspace-root>")
PLATFORMS = ["codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"]
CONFIG_WHITELIST = {
    "codex": "runner-config.json",
    "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json",
    "zcode": "zcode-config.json",
    "qoder": "qoder-config.json",
    "doubao": "doubao-config.json",
}


def first_key(body, keys):
    for key in keys:
        if isinstance(body, dict) and body.get(key):
            return body[key]
    return None


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None


def version_of(value):
    if isinstance(value, dict):
        return value.get("version") or Path(str(value.get("release") or "")).name or None
    if isinstance(value, str):
        return Path(value.rstrip("\\/")).name or None
    return None


def main():
    rows = []
    for platform in PLATFORMS:
        bridge_dir = ROOT / platform / "bridge"
        bridge = load(bridge_dir / "bridge.json") or {}
        bridge_runner = version_of(bridge.get("runner"))

        cfg_name = CONFIG_WHITELIST.get(platform)
        cfg = load(bridge_dir / cfg_name) if cfg_name else None
        if cfg is None:
            rows.append({"platform": platform, "error": "whitelisted config missing: " + str(cfg_name)})
            continue

        cfg_runner = version_of(cfg.get("runner"))
        contracts = first_key(cfg, ["contractsRelease", "contracts", "contractsPath"])
        scanner = version_of(first_key(cfg, ["scannerRelease", "scanner", "scannerPath"]))
        drift = bool(bridge_runner and cfg_runner and bridge_runner != cfg_runner)
        rows.append({"platform": platform, "configFile": cfg_name,
                     "bridgeRunner": bridge_runner, "configRunner": cfg_runner,
                     "contracts": Path(contracts).name if isinstance(contracts, str) else contracts,
                     "scanner": scanner, "drift": drift})

    drifts = [r["platform"] for r in rows if r["drift"]]
    derived = {}
    for row in rows:
        if row.get("error"):
            continue
        derived[row["platform"]] = {
            "authority": "config",
            "expectedBridgeRunner": row["configRunner"],
            "actualBridgeRunner": row["bridgeRunner"],
            "action": "none" if row["bridgeRunner"] in (None, row["configRunner"]) else "set",
        }
    report = {"rows": rows, "driftCount": len(drifts), "driftPlatforms": drifts,
              "derived": derived}
    print(json.dumps(report, ensure_ascii=False, indent=1))

    emit = None
    if "--emit-derived" in sys.argv:
        emit = sys.argv[sys.argv.index("--emit-derived") + 1]
        with open(emit, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(derived, ensure_ascii=False, indent=1, sort_keys=True))
        print("DERIVED_WRITTEN=" + emit)

    if "--strict" in sys.argv and drifts:
        print("STRICT_FAIL drift in " + ",".join(drifts))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
