"""D-187 最小复现：wf-kernel ENDS 的 scanner 与六端 config 实钉不一致。"""
import importlib.util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, kernel_path, parse_out, TOOL  # noqa: E402

ENDS = {
    "codex": "runner-config.json", "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json", "zcode": "zcode-config.json",
    "doubao": "doubao-config.json", "qoder": "qoder-config.json",
}


def name(value):
    return Path(str(value).rstrip("\\/")).name if value else None


def main(argv):
    out = parse_out(argv)
    kpath, version = kernel_path()
    spec = importlib.util.spec_from_file_location("kernel_repro_187", kpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = []
    for end, config_name in ENDS.items():
        cfg = json.loads((Path(r"<workspace-root>") / end / "bridge" / config_name).read_text(encoding="utf-8-sig"))
        k = (getattr(mod, "ENDS", {}) or {}).get(end) or {}
        rows.append({
            "end": end,
            "kernel": {"runner": name(k.get("runner")), "contracts": name(k.get("contracts")),
                       "scanner": name(k.get("scanner"))},
            "config": {"runner": name(cfg.get("runner")), "contracts": name(cfg.get("contracts")),
                       "scanner": name(cfg.get("scannerRelease"))},
        })
    drift = [r["end"] for r in rows if r["kernel"] != r["config"]]
    return emit("D-187", bool(drift), {
        "kernel": str(kpath), "kernelVersion": version,
        "drift": drift, "ends": rows,
        "expectation": "kernel ENDS 应与平台 config 一致；当前 select 预检用旧 scanner",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
