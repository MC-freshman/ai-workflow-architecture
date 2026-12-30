"""4.0.0 P0 七项差距复判（只读）。

用法：
  python gap_check.py --all
  python gap_check.py --gap P0-1 --gap P0-3
  python gap_check.py --all --dry-run

只读：不写任何文件、不改共享仓与平台配置。返回 JSON：
  {gap, status: pass|open|not-applicable, evidence[], remediation}

退出码 0 仅当全部被请求的 gap 为 pass 或 not-applicable。
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

BASE = Path(r"<workspace-root>")
TOOL = BASE / "tool"
AGENT = BASE / "agent"
SOFTWARE = BASE / "software"

ENDS = {
    "codex": "runner-config.json",
    "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json",
    "zcode": "zcode-config.json",
    "doubao": "doubao-config.json",
    "qoder": "qoder-config.json",
}

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
DOCS = [
    BASE / "AGENTS.md",
    BASE / "HANDOFF.md",
    BASE / "AI_ARCHITECTURE_SYSTEM_PROMPT.md",
]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def sha256(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ver_of(value):
    """把 runner/contracts/scannerRelease 字段（字符串路径或对象）归一成版本名。"""
    if isinstance(value, dict):
        if isinstance(value.get("version"), str):
            return value["version"]
        value = value.get("release") or value.get("path")
    if isinstance(value, str):
        return Path(value.rstrip("\\/")).name
    return None


def load_end_config(end):
    cfg_path = BASE / end / "bridge" / ENDS[end]
    if not cfg_path.is_file():
        return None, str(cfg_path)
    try:
        return read_json(cfg_path), str(cfg_path)
    except Exception as exc:  # noqa: BLE001
        return None, "%s (%s)" % (cfg_path, exc)


def wf_runner_version():
    try:
        return read_json(TOOL / "wf-runner" / "current.json")["version"]
    except Exception:  # noqa: BLE001
        return None


def kernel_version():
    try:
        return read_json(TOOL / "wf-kernel" / "current.json")["version"]
    except Exception:  # noqa: BLE001
        return None


def gap_doc_lag():
    ev, ok = [], True
    runner = wf_runner_version()
    for doc in DOCS:
        row = {"path": str(doc), "exists": doc.is_file(),
               "has400": False, "hasRunner": False, "runnerVersion": runner}
        if doc.is_file():
            text = read_text(doc)
            row["has400"] = "4.0.0" in text
            row["hasRunner"] = bool(runner) and runner in text
        row["ok"] = row["exists"] and row["has400"] and row["hasRunner"]
        ok = ok and row["ok"]
        ev.append(row)
    baseline = BASE / "versions" / "架构4.0.0.md"
    brow = {"path": str(baseline), "exists": baseline.is_file()}
    if baseline.is_file():
        text = read_text(baseline)
        brow["saysImplementationNotStarted"] = "实施未开始" in text
        brow["ok"] = not brow["saysImplementationNotStarted"]
    else:
        brow["saysImplementationNotStarted"] = None
        brow["ok"] = False
    ok = ok and brow["ok"]
    ev.append(brow)
    return ("pass" if ok else "open"), ev, (
        "治理文本需同时写出 4.0.0 与当前 wf-runner 版本；架构4.0.0.md 不得再写“实施未开始”"
    )


def gap_selection_chain():
    ev, ok = [], True
    try:
        kv = kernel_version()
        row = {"path": str(TOOL / "wf-kernel" / "current.json"), "version": kv,
               "parseable": bool(kv), "semver": bool(kv and SEMVER.match(kv))}
        row["ok"] = row["parseable"] and row["semver"]
        ok = ok and row["ok"]
        ev.append(row)
    except Exception as exc:  # noqa: BLE001
        ev.append({"path": str(TOOL / "wf-kernel" / "current.json"), "error": str(exc), "ok": False})
        ok = False

    for end in ENDS:
        cfg, cfg_path = load_end_config(end)
        row = {"end": end, "config": cfg_path, "parseable": cfg is not None, "paths": {}, "ok": False}
        if cfg:
            for key in ("runner", "contracts", "scannerRelease"):
                value = cfg.get(key)
                exists = bool(isinstance(value, str) and Path(value).exists())
                row["paths"][key] = {"value": value, "exists": exists}
            row["ok"] = all(item["exists"] for item in row["paths"].values())
        ok = ok and row["ok"]
        ev.append(row)
    return ("pass" if ok else "open"), ev, (
        "wf-kernel current 可解析且为 semver；六端 config 可解析，runner/contracts/scannerRelease 路径均存在"
    )


def _bridge_path_for(end, cfg):
    target = cfg.get("bridge") if isinstance(cfg, dict) else None
    if isinstance(target, str) and Path(target).is_file():
        return Path(target)
    fallback = BASE / end / "bridge" / "bridge.json"
    return fallback if fallback.is_file() else None


def gap_duplicate_surface():
    ev, ok = [], True
    for end in ENDS:
        cfg, cfg_path = load_end_config(end)
        row = {"end": end, "config": cfg_path, "judged": [], "drift": [], "ok": False, "note": None}
        bridge_path = _bridge_path_for(end, cfg) if cfg else None
        row["bridge"] = str(bridge_path) if bridge_path else None
        if not cfg:
            row["note"] = "config 不可解析，无法判定"
            ok = False
            ev.append(row)
            continue
        if not bridge_path:
            row["note"] = "bridge.json 不存在，仅有平台 config（单来源），本项按不可判定记录"
            ok = False
            ev.append(row)
            continue
        try:
            bridge = read_json(bridge_path)
        except Exception as exc:  # noqa: BLE001
            row["note"] = "bridge 不可解析: %s" % exc
            ok = False
            ev.append(row)
            continue

        cfg_runner = ver_of(cfg.get("runner"))
        b_runner = bridge.get("runner")
        b_runner_version = ver_of(b_runner)
        b_runner_release = None
        if isinstance(b_runner, dict) and b_runner.get("release"):
            b_runner_release = ver_of(b_runner.get("release"))
        if b_runner_version is not None:
            same = b_runner_version == cfg_runner
            row["judged"].append({"field": "runner.version", "bridge": b_runner_version,
                                  "config": cfg_runner, "agree": same})
            if not same:
                row["drift"].append("runner.version %s != config %s" % (b_runner_version, cfg_runner))
        if b_runner_release is not None:
            same = b_runner_release == cfg_runner
            row["judged"].append({"field": "runner.release", "bridge": b_runner_release,
                                  "config": cfg_runner, "agree": same})
            if not same:
                row["drift"].append("runner.release %s != config %s" % (b_runner_release, cfg_runner))

        b_scanner = None
        defaults = bridge.get("defaults") if isinstance(bridge.get("defaults"), dict) else {}
        wv = defaults.get("workflowVersions") if isinstance(defaults.get("workflowVersions"), dict) else {}
        b_scanner = wv.get("repo-lint")
        cfg_scanner = ver_of(cfg.get("scannerRelease"))
        if isinstance(b_scanner, str) and cfg_scanner:
            same = b_scanner == cfg_scanner
            row["judged"].append({"field": "defaults.repo-lint", "bridge": b_scanner,
                                  "config": cfg_scanner, "agree": same})
            if not same:
                row["drift"].append("defaults.repo-lint %s != scannerRelease %s" % (b_scanner, cfg_scanner))

        b_contracts = ver_of(bridge.get("contracts"))
        cfg_contracts = ver_of(cfg.get("contracts"))
        if b_contracts and cfg_contracts:
            same = b_contracts == cfg_contracts
            row["judged"].append({"field": "contracts", "bridge": b_contracts,
                                  "config": cfg_contracts, "agree": same})
            if not same:
                row["drift"].append("contracts %s != %s" % (b_contracts, cfg_contracts))
        else:
            row["judged"].append({"field": "contracts", "bridge": b_contracts,
                                  "config": cfg_contracts, "agree": None,
                                  "note": "bridge 未声明 contracts，无法判定"})

        # 影子副本：<end>/bridge/bridge.json（当 config 实际指向别处时）也算重复面。
        shadow = BASE / end / "bridge" / "bridge.json"
        if shadow.is_file() and shadow.resolve() != bridge_path.resolve():
            try:
                s_obj = read_json(shadow)
                s_runner = ver_of(s_obj.get("runner"))
                s_release = None
                if isinstance(s_obj.get("runner"), dict) and s_obj["runner"].get("release"):
                    s_release = ver_of(s_obj["runner"]["release"])
                s_defaults = s_obj.get("defaults") if isinstance(s_obj.get("defaults"), dict) else {}
                s_wv = s_defaults.get("workflowVersions") if isinstance(s_defaults.get("workflowVersions"), dict) else {}
                s_scanner = s_wv.get("repo-lint")
                row["shadow"] = {"path": str(shadow), "runnerVersion": s_runner,
                                 "runnerRelease": s_release, "repoLint": s_scanner}
                for label, value, expected in (
                        ("shadow.runner.version", s_runner, cfg_runner),
                        ("shadow.runner.release", s_release, cfg_runner),
                        ("shadow.defaults.repo-lint", s_scanner, cfg_scanner)):
                    if value is not None and expected and value != expected:
                        row["drift"].append("%s %s != config %s" % (label, value, expected))
            except Exception as exc:  # noqa: BLE001
                row["shadow"] = {"path": str(shadow), "error": str(exc)}
                row["drift"].append("shadow bridge 不可解析")

        if not row["judged"]:
            row["note"] = "bridge 与 config 无可比对字段，无法判定"
        row["ok"] = bool(row["judged"]) and not row["drift"]
        ok = ok and row["ok"]
        ev.append(row)
    return ("pass" if ok else "open"), ev, (
        "bridge.json 与平台 config 的 runner/contracts/scanner 声明需一致（当前可判定的漂移点见 evidence）"
    )


def gap_project_state():
    ev, ok = [], True
    share = BASE / "share" / "projects"
    ev.append({"path": str(share), "isDir": share.is_dir(), "ok": share.is_dir()})
    ok = ok and share.is_dir()

    kv = kernel_version()
    krow = {"path": str(TOOL / "wf-kernel" / "current.json"), "version": kv,
            "minVersion": "1.0.3", "ok": False}
    try:
        parts = [int(x) for x in (kv or "").split(".")]
        krow["ok"] = len(parts) == 3 and parts >= [1, 0, 3]
    except Exception:  # noqa: BLE001
        krow["ok"] = False
    ok = ok and krow["ok"]
    ev.append(krow)

    if kv:
        kdir = TOOL / "wf-kernel" / "versions" / kv
        kpy = kdir / "kernel.py"
        ktext = read_text(kpy) if kpy.is_file() else ""
        prow = kdir / "project_state.py"
        ptext = read_text(prow) if prow.is_file() else ""
        row = {"kernel": str(kpy), "projectState": str(prow),
               "hasStateRootInKernelPy": "--state-root" in ktext,
               "ownersInKernelPy": "owners" in ktext,
               "ownersInProjectStatePy": "owners" in ptext}
        row["ok"] = row["hasStateRootInKernelPy"] and (row["ownersInKernelPy"] or row["ownersInProjectStatePy"])
        row["note"] = ("owners 由 kernel.py 导入的 project_state.py 实现"
                       if not row["ownersInKernelPy"] and row["ownersInProjectStatePy"] else None)
        ok = ok and row["ok"]
        ev.append(row)

    state_files = sorted(share.glob("*/state.json")) if share.is_dir() else []
    parsed, bad = [], []
    for path in state_files:
        try:
            obj = read_json(path)
            parsed.append({"path": str(path), "rev": obj.get("rev"),
                           "projectId": obj.get("projectId"),
                           "owners": obj.get("owners")})
        except Exception as exc:  # noqa: BLE001
            bad.append({"path": str(path), "error": str(exc)})
    srow = {"stateFiles": len(state_files), "parsed": len(parsed), "bad": bad[:5],
            "sample": parsed[:3], "ok": len(parsed) >= 1}
    ok = ok and srow["ok"]
    ev.append(srow)
    return ("pass" if ok else "open"), ev, (
        "share/projects 存在、wf-kernel >= 1.0.3、内核支持 --state-root 与 owners、至少一个 state.json 可解析"
    )


def _scan_anchor_consumers():
    suffixes = {".py", ".mjs", ".js", ".cjs", ".json", ".cmd", ".ps1", ".txt", ".md", ".sh"}
    skip_dirs = {"node_modules", ".git", "dist", "build", "coverage", "runtime", "__pycache__"}
    roots = [BASE / "architecture-manager" / part for part in ("src", "scripts", "test")]
    roots += [BASE / end / "bridge" for end in ENDS]
    hits = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for name in filenames:
                path = Path(dirpath) / name
                if path.suffix.lower() not in suffixes:
                    continue
                try:
                    if path.stat().st_size > 2 * 1024 * 1024:
                        continue
                    text = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if "anchor.json" not in text:
                    continue
                line_no = None
                for index, line in enumerate(text.splitlines(), 1):
                    if "anchor.json" in line:
                        line_no = index
                        break
                hits.append({"path": str(path), "line": line_no})
                if len(hits) >= 40:
                    return hits
    return hits


def gap_old_path():
    anchor = BASE / "versions" / "anchor.json"
    hits = _scan_anchor_consumers()
    ev = [{"anchor": str(anchor), "exists": anchor.is_file()},
          {"consumers": hits, "count": len(hits)}]
    if hits:
        return "not-applicable", ev, "退役前提不成立，需独立项目改造消费者"
    return "pass", ev, "无活消费者后可退役 versions/anchor.json"


def gap_repo_lint():
    ev, ok = [], True
    try:
        shared = read_json(TOOL / "repo-lint" / "current.json")["version"]
    except Exception as exc:  # noqa: BLE001
        return "open", [{"error": str(exc)}], "tool/repo-lint/current.json 不可解析"
    ev.append({"shared": shared, "path": str(TOOL / "repo-lint" / "current.json")})
    for end in ENDS:
        cfg, cfg_path = load_end_config(end)
        declared = ver_of(cfg.get("scannerRelease")) if cfg else None
        row = {"end": end, "config": cfg_path, "scannerRelease": declared,
               "shared": shared, "agree": declared == shared}
        ev.append(row)
        if not row["agree"]:
            ok = False
    return ("pass" if ok else "open"), ev, (
        "六端 config 的 scannerRelease 需等于共享 tool/repo-lint current；逐端差异见 evidence"
    )


def gap_root_registry():
    ev, ok = [], True
    for doc in DOCS:
        row = {"path": str(doc), "exists": doc.is_file(), "hasShare": False, "hasTestSet": False}
        if doc.is_file():
            text = read_text(doc)
            row["hasShare"] = "share" in text
            row["hasTestSet"] = "测试集" in text
        row["ok"] = row["exists"] and row["hasShare"] and row["hasTestSet"]
        ok = ok and row["ok"]
        ev.append(row)
    return ("pass" if ok else "open"), ev, (
        "AGENTS.md / AI_ARCHITECTURE_SYSTEM_PROMPT.md / HANDOFF.md 三处均需登记 share 与 测试集"
    )


GAPS = {
    "P0-1": gap_doc_lag,
    "P0-2": gap_selection_chain,
    "P0-3": gap_duplicate_surface,
    "P0-4": gap_project_state,
    "P0-5": gap_old_path,
    "P0-6": gap_repo_lint,
    "P0-7": gap_root_registry,
}


def run_gap(gap):
    status, evidence, remediation = GAPS[gap]()
    return {"gap": gap, "status": status, "evidence": evidence, "remediation": remediation}


def main(argv=None):
    parser = argparse.ArgumentParser(description="4.0.0 P0 gap check (read-only)")
    parser.add_argument("--gap", action="append", default=[], help="P0-1 .. P0-7，可重复")
    parser.add_argument("--all", action="store_true", help="检查全部七项")
    parser.add_argument("--dry-run", action="store_true", help="只读检查（本脚本始终只读）")
    args = parser.parse_args(argv)

    requested = list(GAPS) if args.all else args.gap
    if not requested:
        parser.error("需要 --all 或至少一个 --gap")
    normalized = []
    for item in requested:
        key = item.upper()
        if not key.startswith("P0-"):
            key = "P0-" + key
        if key not in GAPS:
            parser.error("未知 gap: %s" % item)
        if key not in normalized:
            normalized.append(key)

    results = [run_gap(gap) for gap in normalized]
    all_ok = all(r["status"] in ("pass", "not-applicable") for r in results)
    payload = {"dryRun": bool(args.dry_run), "gaps": results, "allPassed": all_ok}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
