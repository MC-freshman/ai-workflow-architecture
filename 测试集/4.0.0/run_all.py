r"""4.0.0 统一测试入口：L0 只读基线 / L1 内核协议 / L2 项目状态 / L3 团队图。

用法：
  python run_all.py --layer L0 --dry-run
  python run_all.py --layer L1 --apply --out <workspace-root>\workbuddy\runtime\tmp\4.0.0-tests-<ts>

默认 dry-run（只打印，不写盘）；--apply 才写证据。
证据落点：<out>/<layer>/<caseId>.json 以及 <out>/summary-<layer>.json。
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(r"<workspace-root>")
TOOL = BASE / "tool"
AGENT = BASE / "agent"
SOFTWARE = BASE / "software"
SHARE = BASE / "share"

ENDS = {
    "codex": "runner-config.json",
    "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json",
    "zcode": "zcode-config.json",
    "doubao": "doubao-config.json",
    "qoder": "qoder-config.json",
}

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


# ---------------------------------------------------------------- helpers

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def script_sha():
    return sha256(Path(__file__))


def inputs_of(paths):
    rows = []
    for item in paths:
        path = Path(item)
        rows.append({"path": str(path), "exists": path.is_file(), "sha256": sha256(path) if path.is_file() else None})
    return rows


def ver_of(value):
    if isinstance(value, dict):
        if isinstance(value.get("version"), str):
            return value["version"]
        value = value.get("release") or value.get("path")
    if isinstance(value, str):
        return Path(value.rstrip("\\/")).name
    return None


def kernel_path():
    version = read_json(TOOL / "wf-kernel" / "current.json")["version"]
    return TOOL / "wf-kernel" / "versions" / version / "kernel.py", version


def end_config(end):
    return BASE / end / "bridge" / ENDS[end]


def _case(case_id, layer, fn):
    try:
        status, evidence, findings = fn()
    except Exception as exc:  # noqa: BLE001
        status, evidence, findings = "fail", {"exception": repr(exc)}, traceback.format_exc()[-800:]
    return {"id": case_id, "layer": layer, "status": status,
            "evidence": evidence, "findings": findings}


# ---------------------------------------------------------------- L0

def l0_pointers():
    pointers = [
        TOOL / "wf-runner" / "current.json",
        TOOL / "wf-kernel" / "current.json",
        TOOL / "repo-lint" / "current.json",
        TOOL / "runtime-contracts" / "current.json",
        AGENT / "agent-team" / "current.json",
        SOFTWARE / "_connector" / "current.json",
    ]
    rows, ok = [], True
    for path in pointers:
        row = {"path": str(path), "exists": path.is_file(), "sha256": sha256(path),
               "parseable": False, "version": None, "semver": False}
        if path.is_file():
            try:
                obj = read_json(path)
                row["parseable"] = True
                row["version"] = obj.get("version")
                row["semver"] = bool(row["version"] and SEMVER.match(row["version"]))
            except Exception as exc:  # noqa: BLE001
                row["error"] = str(exc)
        row["ok"] = row["parseable"] and row["semver"]
        ok = ok and row["ok"]
        rows.append(row)
    return ("pass" if ok else "fail"), {"pointers": rows}, (
        "三仓 current 指针均可解析且版本为 semver" if ok else "存在不可解析或非 semver 的 current 指针"
    )


def l0_configs():
    rows, ok = [], True
    for end in ENDS:
        path = end_config(end)
        row = {"end": end, "config": str(path), "exists": path.is_file(),
               "sha256": sha256(path), "parseable": False, "paths": {}}
        if path.is_file():
            try:
                cfg = read_json(path)
                row["parseable"] = True
                for key in ("runner", "contracts", "scannerRelease"):
                    value = cfg.get(key)
                    exists = bool(isinstance(value, str) and Path(value).exists())
                    row["paths"][key] = {"value": value, "exists": exists}
            except Exception as exc:  # noqa: BLE001
                row["error"] = str(exc)
        row["ok"] = row["exists"] and row["parseable"] and row["paths"] and all(
            item["exists"] for item in row["paths"].values())
        ok = ok and row["ok"]
        rows.append(row)
    return ("pass" if ok else "fail"), {"ends": rows}, (
        "六端 config 均存在且 runner/contracts/scannerRelease 路径存在" if ok else "存在缺失或路径不存在的 config"
    )


def l0_share():
    projects = SHARE / "projects"
    memory = SHARE / "memory"
    states = sorted(projects.glob("*/state.json")) if projects.is_dir() else []
    ok = projects.is_dir() and memory.is_dir()
    return ("pass" if ok else "fail"), {
        "projects": {"path": str(projects), "isDir": projects.is_dir(),
                     "projectDirs": len([p for p in projects.iterdir() if p.is_dir()]) if projects.is_dir() else 0,
                     "stateFiles": len(states)},
        "memory": {"path": str(memory), "isDir": memory.is_dir()},
    }, ("share/projects 与 share/memory 均存在" if ok else "共享目录缺失")


def l0_bridges():
    rows, ok = [], True
    for end in ENDS:
        cfg = end_config(end)
        target = None
        if cfg.is_file():
            try:
                value = read_json(cfg).get("bridge")
                target = Path(value) if isinstance(value, str) else None
            except Exception:  # noqa: BLE001
                target = None
        if target is None:
            target = BASE / end / "bridge.json"
        row = {"end": end, "bridge": str(target), "exists": target.is_file(),
               "sha256": sha256(target), "parseable": False}
        if target.is_file():
            try:
                obj = read_json(target)
                row["parseable"] = True
                row["platform"] = obj.get("platform")
                row["runnerVersion"] = ver_of(obj.get("runner"))
            except Exception as exc:  # noqa: BLE001
                row["error"] = str(exc)
        row["ok"] = row["exists"] and row["parseable"]
        ok = ok and row["ok"]
        rows.append(row)
    return ("pass" if ok else "fail"), {"bridges": rows}, (
        "六端 bridge.json 可解析" if ok else "存在缺失或不可解析的 bridge.json"
    )


# ---------------------------------------------------------------- L1

def _run_kernel(args):
    kpath, _ = kernel_path()
    if not kpath.is_file():
        return None, None, "kernel.py 不存在: " + str(kpath)
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run([sys.executable, "-B", str(kpath)] + args,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    return proc, kpath, None


def l1_select_positive():
    proc, kpath, err = _run_kernel(["select", "--end", "doubao"])
    if err:
        return "blocked", {"error": err}, err
    try:
        obj = json.loads(proc.stdout)
    except Exception:  # noqa: BLE001
        return "fail", {"returncode": proc.returncode, "stdout": proc.stdout[-500:],
                        "stderr": proc.stderr[-500:]}, "select 输出不是 JSON"
    ok = (proc.returncode == 0 and obj.get("workflow") and obj.get("version")
          and obj.get("closureSha256"))
    return ("pass" if ok else "fail"), {
        "returncode": proc.returncode, "result": obj,
        "stderr": proc.stderr[-300:], "kernel": str(kpath), "kernelSha256": sha256(kpath),
    }, ("select --end doubao 返回 workflow/version/closureSha256" if ok else "select 输出缺字段或退出码非 0")


def l1_select_negative():
    proc, kpath, err = _run_kernel(["select", "--end", "doubao", "--ident", "no-such-workflow-xyz"])
    if err:
        return "blocked", {"error": err}, err
    ok = proc.returncode != 0
    return ("pass" if ok else "fail"), {
        "returncode": proc.returncode, "stderr": proc.stderr[-400:],
        "stdout": proc.stdout[-200:], "kernelSha256": sha256(kpath),
    }, ("未知 ident 被拒绝（非 0 退出）" if ok else "未知 ident 未被拒绝")


def l1_status_readonly():
    proc, kpath, err = _run_kernel(["status", "--project", "p-smoke-trae", "--end", "doubao"])
    if err:
        return "blocked", {"error": err}, err
    try:
        obj = json.loads(proc.stdout)
    except Exception:  # noqa: BLE001
        return "fail", {"returncode": proc.returncode, "stdout": proc.stdout[-500:],
                        "stderr": proc.stderr[-400:]}, "status 输出不是 JSON"
    ok = proc.returncode == 0 and obj.get("project") == "p-smoke-trae" and "recovery" in obj
    return ("pass" if ok else "fail"), {
        "returncode": proc.returncode, "result": obj, "kernelSha256": sha256(kpath),
    }, ("status 只读返回 JSON" if ok else "status 输出不符合预期")


# ---------------------------------------------------------------- L2

_PS = {}


def load_project_state():
    if "ps" in _PS:
        return _PS["ps"], _PS["path"], _PS["version"]
    kpath, version = kernel_path()
    module_dir = kpath.parent
    if not (module_dir / "project_state.py").is_file():
        raise RuntimeError("project_state.py 不存在: " + str(module_dir))
    sys.path.insert(0, str(module_dir))
    import project_state as ps  # noqa: E402
    _PS.update({"ps": ps, "path": module_dir / "project_state.py", "version": version})
    return ps, _PS["path"], version


def _l2_root(out, name):
    return out / "L2" / "_state" / name


def l2_init_record_read(out, stamp):
    ps, ps_path, version = load_project_state()
    root = _l2_root(out, "ok")
    ps.set_root(str(root))
    pid = "p-unittest-ok-" + stamp
    ps.init(pid, "doubao")
    entry = ps.record(pid, "doubao", {"probe": "init-record-read", "kernel": version})
    state = ps.read(pid)
    ok = (entry["rev"] == 1 and state["rev"] == 1
          and state["records"][-1]["payload"]["probe"] == "init-record-read"
          and state.get("owners") == ["doubao"])
    state_path = root / pid / "state.json"
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "statePath": str(state_path),
        "stateSha256": sha256(state_path),
        "rev": state["rev"], "owners": state.get("owners"),
        "records": len(state.get("records") or []), "projectStateSha256": sha256(ps_path),
    }, ("init→record→read 修订与 owner 正确" if ok else "状态内容与预期不符")


def l2_stale_revision(out, stamp):
    ps, ps_path, _ = load_project_state()
    root = _l2_root(out, "stale")
    ps.set_root(str(root))
    pid = "p-unittest-stale-" + stamp
    ps.init(pid, "doubao")
    code, message = None, None
    try:
        ps.commit(pid, 99, "doubao")
    except ps.Reject as exc:
        code, message = exc.code, exc.message
    ok = code == "STALE_REVISION"
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "expectedRev": 99, "actualRev": 0,
        "rejectCode": code, "message": message, "projectStateSha256": sha256(ps_path),
    }, ("过期修订被拒（STALE_REVISION）" if ok else "未得到 STALE_REVISION")


def l2_roster_invalid(out, stamp):
    ps, ps_path, _ = load_project_state()
    root = _l2_root(out, "roster")
    ps.set_root(str(root))
    pid = "p-unittest-roster-" + stamp
    code, message = None, None
    try:
        ps.init(pid, "not-a-real-end")
    except ps.Reject as exc:
        code, message = exc.code, exc.message
    ok = code == "ROSTER_INVALID"
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "actor": "not-a-real-end",
        "rejectCode": code, "message": message, "projectStateSha256": sha256(ps_path),
    }, ("非法端名被拒（ROSTER_INVALID）" if ok else "未得到 ROSTER_INVALID")


# ---------------------------------------------------------------- L3

def _team_maps():
    tg_version = read_json(TOOL / "team-group" / "current.json")["version"]
    maps_dir = TOOL / "team-group" / "versions" / tg_version / "workflows"
    return tg_version, sorted(maps_dir.glob("*.map.json"))


def _peer_lock():
    version = read_json(AGENT / "agent-team" / "current.json")["version"]
    path = AGENT / "agent-team" / "versions" / version / "peer-lock.json"
    return version, read_json(path), path


def l3_map_versions():
    tg_version, maps = _team_maps()
    rows, ok = [], True
    for map_path in maps:
        stage_map = read_json(map_path)
        team_id = stage_map.get("workflowId")
        current_path = TOOL / str(team_id) / "current.json"
        team_version = read_json(current_path)["version"] if current_path.is_file() else None
        row = {"map": map_path.name, "mapSha256": sha256(map_path),
               "workflowId": team_id,
               "mapWorkflowVersion": stage_map.get("workflowVersion"),
               "teamCurrentVersion": team_version,
               "teamCurrentSha256": sha256(current_path) if current_path.is_file() else None,
               "teamVersionField": stage_map.get("teamVersion")}
        row["ok"] = (team_version is not None
                     and stage_map.get("workflowVersion") == team_version
                     and stage_map.get("teamVersion") == team_version)
        ok = ok and row["ok"]
        rows.append(row)
    return ("pass" if ok else "fail"), {
        "teamGroupVersion": tg_version, "maps": rows,
    }, ("全部 map 的 workflowId/workflowVersion 与 team current 一致" if ok else "存在 map 与 team current 版本不一致")


def l3_agents_covered():
    tg_version, maps = _team_maps()
    agent_version, lock, lock_path = _peer_lock()
    peers = set((lock.get("peers") or {}).keys())
    rows, missing_all = [], []
    for map_path in maps:
        stage_map = read_json(map_path)
        agents = sorted(set((stage_map.get("agents") or {}).values()))
        missing = [a for a in agents if a not in peers]
        missing_all.extend(missing)
        rows.append({"map": map_path.name, "agents": agents, "missing": missing, "ok": not missing})
    ok = not missing_all
    return ("pass" if ok else "fail"), {
        "agentTeamVersion": agent_version, "peerLock": str(lock_path),
        "peerCount": len(peers), "peerLockSha256": sha256(lock_path), "maps": rows,
    }, ("全部 map agents 均出现在 peer-lock" if ok else "存在 map agent 未被 peer-lock 覆盖")


def l3_planned_stages():
    tg_version, maps = _team_maps()
    rows, ok = [], True
    for map_path in maps:
        stage_map = read_json(map_path)
        team_id = stage_map.get("workflowId")
        current_path = TOOL / str(team_id) / "current.json"
        team_version = read_json(current_path)["version"] if current_path.is_file() else None
        wf_path = TOOL / str(team_id) / "versions" / str(team_version) / "workflow.json"
        stages = []
        if wf_path.is_file():
            workflow = read_json(wf_path)
            stages = [s.get("id") for s in (workflow.get("stages") or []) if isinstance(s, dict)]
        order = stage_map.get("order") or []
        row = {"map": map_path.name, "mapSha256": sha256(map_path),
               "workflow": str(wf_path), "workflowSha256": sha256(wf_path), "stages": stages,
               "mapOrder": order, "hasIntake": "INTAKE" in stages,
               "hasClosure": "CLOSURE" in stages,
               "orderBoundaryOk": bool(order) and order[0] == "INTAKE" and order[-1] == "CLOSURE"}
        row["ok"] = row["hasIntake"] and row["hasClosure"] and row["orderBoundaryOk"]
        ok = ok and row["ok"]
        rows.append(row)
    return ("pass" if ok else "fail"), {"teamGroupVersion": tg_version, "teams": rows}, (
        "每个 team 的 plannedStages 含 INTAKE/CLOSURE，map order 首尾一致" if ok else "存在缺失 INTAKE/CLOSURE 或边界不符"
    )


# ---------------------------------------------------------------- ADV (bug hunting)

def _adv_base(out, name):
    path = out / "ADV" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _name_of(value):
    return Path(str(value).rstrip("\\/")).name if value else None


def adv_kernel_ends_drift(out, stamp):
    """ADV-01：kernel.py 的 ENDS 硬编码版本是否与六端 config 实钉一致。"""
    kpath, version = kernel_path()
    spec = importlib.util.spec_from_file_location("kernel_probe_adv", kpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ends = getattr(mod, "ENDS", {})
    rows, ok = [], True
    for end in ENDS:
        cfg = read_json(end_config(end))
        k = ends.get(end) or {}
        row = {
            "end": end,
            "kernel": {"runner": _name_of(k.get("runner")),
                       "contracts": _name_of(k.get("contracts")),
                       "scanner": _name_of(k.get("scanner"))},
            "config": {"runner": _name_of(cfg.get("runner")),
                       "contracts": _name_of(cfg.get("contracts")),
                       "scanner": _name_of(cfg.get("scannerRelease"))},
        }
        row["agree"] = row["kernel"] == row["config"]
        ok = ok and row["agree"]
        rows.append(row)
    return ("pass" if ok else "fail"), {
        "kernel": str(kpath), "kernelVersion": version, "kernelSha256": sha256(kpath),
        "ends": rows,
    }, ("kernel ENDS 与六端 config 一致" if ok else "kernel ENDS 与平台 config 存在漂移（预检会用旧 scanner/runner）")


def adv_project_id_traversal(out, stamp):
    """ADV-02：project_state 是否拒绝带路径分隔符/上跳的项目 id。"""
    ps, ps_path, _ = load_project_state()
    base = _adv_base(out, "traversal_" + stamp)
    root = base / "root"
    ps.set_root(str(root))
    pid = "../escape-" + stamp
    escaped = base / ("escape-" + stamp) / "state.json"
    created, code = False, None
    try:
        ps.init(pid, "doubao")
        created = escaped.is_file()
    except ps.Reject as exc:
        code = exc.code
    finally:
        shutil.rmtree(base, ignore_errors=True)
    ok = not created
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "projectId": pid, "escapedPath": str(escaped),
        "escapedCreated": created, "rejectCode": code,
        "projectStateSha256": sha256(ps_path),
    }, ("路径穿越项目 id 被拒/未落盘" if ok else "路径穿越项目 id 在状态根之外创建了 state.json")


def _write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def adv_memory_path_traversal(out, stamp):
    """ADV-03：memory-check 是否会把 index 里的 ../ 路径读到库外。"""
    base = _adv_base(out, "memory_traversal_" + stamp)
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    outside = base / "outside-secret.txt"
    outside.write_text("outside-but-readable", encoding="utf-8")
    digest = hashlib.sha256(outside.read_bytes()).hexdigest()
    _write_json(root / "index.json", {"schema": "ai-memory-index/v1",
                                      "pages": [{"path": "../outside-secret.txt", "sha256": digest}]})
    proc, kpath, err = _run_kernel(["memory-check", "--memory-root", str(root)])
    status, obj = None, None
    if proc is not None:
        try:
            obj = json.loads(proc.stdout)
            status = obj.get("status")
        except Exception:  # noqa: BLE001
            status = None
    ok = status is not None and status != "OK"
    shutil.rmtree(base, ignore_errors=True)
    return ("pass" if ok else "fail"), {
        "memoryRoot": str(root), "outside": str(outside), "outsideSha256": digest,
        "returncode": None if proc is None else proc.returncode,
        "status": status, "result": obj, "error": err,
        "kernelSha256": sha256(kpath) if kpath else None,
    }, ("越界 index 路径被拒" if ok else "memory-check 读取了库外文件并可能返回 OK")


def adv_memory_extra_page(out, stamp):
    """ADV-04：memory-check 是否发现未登记进 index 的额外页面。"""
    base = _adv_base(out, "memory_extra_" + stamp)
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    page = root / "global.md"
    page.write_text("# global\n", encoding="utf-8")
    digest = hashlib.sha256(page.read_bytes()).hexdigest()
    _write_json(root / "index.json", {"schema": "ai-memory-index/v1",
                                      "pages": [{"path": "global.md", "sha256": digest}]})
    extra = root / "notes" / "orphan.md"
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("not in index\n", encoding="utf-8")
    proc, kpath, err = _run_kernel(["memory-check", "--memory-root", str(root)])
    status, obj = None, None
    if proc is not None:
        try:
            obj = json.loads(proc.stdout)
            status = obj.get("status")
        except Exception:  # noqa: BLE001
            status = None
    ok = status is not None and status != "OK"
    shutil.rmtree(base, ignore_errors=True)
    return ("pass" if ok else "fail"), {
        "memoryRoot": str(root), "orphan": str(extra), "orphanSha256": sha256(extra),
        "returncode": None if proc is None else proc.returncode,
        "status": status, "result": obj, "error": err,
        "kernelSha256": sha256(kpath) if kpath else None,
    }, ("未登记页面被检出" if ok else "memory-check 未检出未登记进 index 的额外页面")


def adv_memory_malformed_index(out, stamp):
    """ADV-05：index.json 结构错误时 memory-check 是否干净失败而非抛栈。"""
    base = _adv_base(out, "memory_malformed_" + stamp)
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    _write_json(root / "index.json", {"schema": "ai-memory-index/v1",
                                      "pages": {"global.md": "not-a-list"}})
    proc, kpath, err = _run_kernel(["memory-check", "--memory-root", str(root)])
    crashed = proc is not None and "Traceback" in (proc.stderr or "")
    parsed = False
    if proc is not None:
        try:
            json.loads(proc.stdout)
            parsed = True
        except Exception:  # noqa: BLE001
            parsed = False
    ok = proc is not None and not crashed and parsed and proc.returncode != 0
    shutil.rmtree(base, ignore_errors=True)
    return ("pass" if ok else "fail"), {
        "memoryRoot": str(root), "returncode": None if proc is None else proc.returncode,
        "stdout": None if proc is None else proc.stdout[-500:],
        "stderr": None if proc is None else proc.stderr[-500:],
        "traceback": crashed, "jsonParsed": parsed, "error": err,
        "kernelSha256": sha256(kpath) if kpath else None,
    }, ("结构错误的 index 被干净拒绝" if ok else "memory-check 在结构错误 index 上抛栈或输出不可解析")


def adv_kernel_status_bad_state(out, stamp):
    """ADV-06：项目 state.json 损坏时 kernel status 是否干净失败。"""
    root = _adv_base(out, "bad_state_" + stamp) / "root"
    pid = "p-adv-bad-" + stamp
    _write_json(root / "index.json", {"schema": "ai-memory-index/v1", "pages": []})
    state = root / pid / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("{not-json", encoding="utf-8")
    proc, kpath, err = _run_kernel(["status", "--project", pid, "--end", "doubao",
                                    "--state-root", str(root)])
    crashed = proc is not None and "Traceback" in (proc.stderr or "")
    parsed = False
    if proc is not None:
        try:
            json.loads(proc.stdout)
            parsed = True
        except Exception:  # noqa: BLE001
            parsed = False
    ok = proc is not None and not crashed and parsed and proc.returncode != 0
    shutil.rmtree(root.parent, ignore_errors=True)
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "projectId": pid, "stateSha256": sha256(state) if state.is_file() else None,
        "returncode": None if proc is None else proc.returncode,
        "stdout": None if proc is None else proc.stdout[-500:],
        "stderr": None if proc is None else proc.stderr[-500:],
        "traceback": crashed, "jsonParsed": parsed, "error": err,
        "kernelSha256": sha256(kpath) if kpath else None,
    }, ("损坏 state 被干净拒绝" if ok else "kernel status 在损坏 state 上抛栈或输出不可解析")


def adv_lock_busy(out, stamp):
    """ADV-07：commit.lock 被占用时 record 是否报 LOCK_BUSY。"""
    ps, ps_path, _ = load_project_state()
    base = _adv_base(out, "lock_busy_" + stamp)
    root = base / "root"
    ps.set_root(str(root))
    pid = "p-adv-lock-" + stamp
    ps.init(pid, "doubao")
    lock = root / pid / "commit.lock"
    lock.write_text("held-by-test", encoding="utf-8")
    code = None
    try:
        ps.record(pid, "doubao", {"probe": "lock-busy"})
    except ps.Reject as exc:
        code = exc.code
    finally:
        lock.unlink(missing_ok=True)
        shutil.rmtree(base, ignore_errors=True)
    ok = code == "LOCK_BUSY"
    return ("pass" if ok else "fail"), {
        "stateRoot": str(root), "rejectCode": code, "projectStateSha256": sha256(ps_path),
    }, ("锁被占用时报 LOCK_BUSY" if ok else "锁被占用时未报 LOCK_BUSY")


def adv_team_group_protocol(out, stamp):
    """ADV-08：team-group 1.2.0 的 peer 映射与 parentOutput 提取仍在。"""
    version = read_json(TOOL / "team-group" / "current.json")["version"]
    driver_path = TOOL / "team-group" / "versions" / version / "wfat_driver.py"
    spec = importlib.util.spec_from_file_location("wfat_driver_adv", driver_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cls = mod.Driver
    mapped = cls._agent_for_worker({"agents": {"architect": "software-architect"}}, "architect")
    extracted = cls._extract_parent_output({"findings": [{"parentOutput": {"components": []}}]})
    missing = cls._extract_parent_output({"findings": [{"other": 1}]})
    ok = (mapped == "software-architect" and extracted == {"components": []} and missing is None)
    return ("pass" if ok else "fail"), {
        "teamGroupVersion": version, "driver": str(driver_path), "driverSha256": sha256(driver_path),
        "mapped": mapped, "extracted": extracted, "missing": missing,
    }, ("team-group peer 映射与 parentOutput 提取正常" if ok else "team-group 协议回归")


# ---------------------------------------------------------------- driver

L0_CASES = [
    ("L0-01", l0_pointers),
    ("L0-02", l0_configs),
    ("L0-03", l0_share),
    ("L0-04", l0_bridges),
]
L1_CASES = [
    ("L1-01", l1_select_positive),
    ("L1-02", l1_select_negative),
    ("L1-03", l1_status_readonly),
]
L2_CASES = [
    ("L2-01", l2_init_record_read),
    ("L2-02", l2_stale_revision),
    ("L2-03", l2_roster_invalid),
]
L3_CASES = [
    ("L3-01", l3_map_versions),
    ("L3-02", l3_agents_covered),
    ("L3-03", l3_planned_stages),
]
ADV_CASES = [
    ("ADV-01", adv_kernel_ends_drift),
    ("ADV-02", adv_project_id_traversal),
    ("ADV-03", adv_memory_path_traversal),
    ("ADV-04", adv_memory_extra_page),
    ("ADV-05", adv_memory_malformed_index),
    ("ADV-06", adv_kernel_status_bad_state),
    ("ADV-07", adv_lock_busy),
    ("ADV-08", adv_team_group_protocol),
]

TABLES = {"L0": L0_CASES, "L1": L1_CASES, "L2": L2_CASES, "L3": L3_CASES, "ADV": ADV_CASES}


def plan_rows(layer):
    table = TABLES[layer]
    return [{"id": cid, "layer": layer, "status": "not-run", "evidence": None,
             "findings": "dry-run：未执行"} for cid, _ in table]


def execute(layer, out, stamp):
    table = TABLES[layer]
    results = []
    for case_id, fn in table:
        if layer in ("L2", "ADV"):
            result = _case(case_id, layer, lambda fn=fn: fn(out, stamp))
        else:
            result = _case(case_id, layer, fn)
        results.append(result)
    return results


def write_evidence(out, layer, results):
    layer_dir = out / layer
    layer_dir.mkdir(parents=True, exist_ok=True)
    for row in results:
        payload = dict(row)
        payload["scriptSha256"] = script_sha()
        (layer_dir / (row["id"] + ".json")).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="4.0.0 unified test runner (L0-L3 + ADV)")
    parser.add_argument("--layer", required=True, choices=["L0", "L1", "L2", "L3", "ADV"])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="只打印，不写盘（默认）")
    group.add_argument("--apply", action="store_true", help="执行并写入证据")
    parser.add_argument("--out", default=None, help="证据目录；默认 runtime/tmp/4.0.0-tests-<UTC>")
    args = parser.parse_args(argv)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out) if args.out else (BASE / "workbuddy" / "runtime" / "tmp" / ("4.0.0-tests-" + stamp))

    if not args.apply:
        payload = {"layer": args.layer, "apply": False, "dryRun": True, "out": str(out),
                   "cases": plan_rows(args.layer)}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    out.mkdir(parents=True, exist_ok=True)
    results = execute(args.layer, out, stamp)
    write_evidence(out, args.layer, results)

    counts = {"pass": 0, "fail": 0, "blocked": 0, "not-run": 0}
    for row in results:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    summary = {"layer": args.layer, "apply": True, "dryRun": False, "out": str(out),
               "counts": counts, "cases": results}
    (out / ("summary-" + args.layer + ".json")).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if counts.get("fail") else 0


if __name__ == "__main__":
    sys.exit(main())
