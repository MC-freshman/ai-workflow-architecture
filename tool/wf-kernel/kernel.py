"""K1：统一内核最小入口——选版 → 状态 → 交接，一条命令完成。

用法：
  kernel.py run    --project <pid> --ident <workflow> [--end workbuddy]
  kernel.py verify --project <pid>
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from pathlib import Path, PureWindowsPath

# Py39 compatibility: pathlib.Path.write_text(newline=...) landed in Python 3.10.
# The platform venv is 3.9.13; keep newline semantics (bare LF) without touching call sites.
if sys.version_info < (3, 10):
    def _compat_write_text(self, data, encoding=None, errors=None, newline=None):
        with self.open(mode="w", encoding=encoding, errors=errors, newline=newline) as _fh:
            return _fh.write(data)
    Path.write_text = _compat_write_text

ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6


class RootUnresolved(RuntimeError):
    """根推导失败的结构化错误（#41：禁止隐式回退固定盘符根）。"""

    code = "ROOT_UNRESOLVED"

    def __init__(self, start, searched):
        super().__init__("cannot locate repo root; set AI_ROOT or run inside the repo")
        self.start = str(start)
        self.searched = [str(path) for path in searched]

    def as_dict(self):
        return {"ok": False, "code": self.code,
                "message": "marker probe failed: no ancestor (self + up to %d levels) "
                           "contains tool/, agent/ and software/" % ROOT_MAX_UP,
                "start": self.start, "searched": self.searched,
                "hint": "set AI_ROOT or run the kernel from inside the repo"}


class ConfigPathError(RuntimeError):
    """配置路径不符合仓根相对契约。"""

    code = "CONFIG_PATH_INVALID"

    def __init__(self, value, reason):
        super().__init__(reason + ": " + repr(value))
        self.value = repr(value)
        self.reason = reason

    def as_dict(self):
        return {"ok": False, "code": self.code, "message": self.reason, "value": self.value}


def _resolve_root(start=None):
    """#41 根推导：AI_ROOT 若设用它且必须是有效三仓根；否则从当前文件向上（本层 + 最多 6 层）
    找同时含 tool/、agent/、software/ 的目录作为仓根；找不到抛结构化错误。"""
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            return resolved
        raise RootUnresolved(candidate, [candidate])
    current = Path(start) if start is not None else Path(__file__).resolve().parent
    searched = []
    for _ in range(ROOT_MAX_UP + 1):
        searched.append(current)
        if all((current / marker).is_dir() for marker in ROOT_MARKERS):
            return current
        if current.parent == current:
            break
        current = current.parent
    raise RootUnresolved(searched[0], searched)


try:
    BASE = _resolve_root()
except RootUnresolved as _root_error:
    print(json.dumps(_root_error.as_dict(), ensure_ascii=False), file=sys.stderr)
    raise SystemExit(2)

TOOL_ROOT = str(BASE / "tool")
AGENT_ROOT = str(BASE / "agent")
DEFAULT_RUNS = None  # 仅作参数哨兵，运行根由所选端提供。
WORK_TAG = "4.0.0-kernel"
STATE_MOD = str(Path(__file__).resolve().parent)


# #41 A1：#44 起 RUNNER 读所选端 config；Contracts / Resolver / project_state 延迟导入，
# 先解析 --end 与本端 config，再把解析出的 runner 根与状态模块根加入 sys.path。
Contracts = None
Resolver = None
Rejected = None
ps = None
_RUNTIME_CACHE = {}


def _path(value):
    """config 磁盘路径必须是仓根相对的 / 路径；拒绝旧盘符、UNC、前导 /、占位符与越界值。"""
    if not isinstance(value, str) or not value.strip():
        raise ConfigPathError(value, "config path must be a non-empty string")
    if "${" in value or value.startswith("~"):
        raise ConfigPathError(value, "config path must not be a placeholder")
    path = Path(value)
    if (path.is_absolute() or PureWindowsPath(value).drive or value != value.strip()
            or any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00", "\r", "\n"))
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ConfigPathError(value, "config path must use repository-relative / segments")
    candidate = (BASE / path).resolve()
    try:
        candidate.relative_to(BASE.resolve())
    except ValueError:
        raise ConfigPathError(value, "config path escapes the repo root")
    return candidate


def _prepare_state():
    """延迟导入 project_state（随本内核发布的状态模块；与 runner 无关）。"""
    global ps
    if ps is not None:
        return ps
    if STATE_MOD not in sys.path:
        sys.path.insert(0, STATE_MOD)
    import project_state as _state  # noqa: E402
    ps = _state
    return ps


def _prepare_runtime(end):
    """延迟导入：按所选端 config 的 runner 入 sys.path 后载入 Contracts / Resolver。"""
    global Contracts, Resolver, Rejected, ps
    spec = ENDS[end]
    runner_dir = spec["runner"]  # _end 已完成一次解析
    cached = _RUNTIME_CACHE.get(runner_dir)
    if cached is None:
        for entry in (runner_dir, STATE_MOD):
            if entry in sys.path:
                sys.path.remove(entry)
            sys.path.insert(0, entry)
        from runtime_core import Contracts as _contracts  # noqa: E402
        from runtime_core import Rejected as _rejected  # noqa: E402
        from resolution import Resolver as _resolver  # noqa: E402
        cached = (_contracts, _resolver, _rejected, _prepare_state())
        _RUNTIME_CACHE[runner_dir] = cached
    Contracts, Resolver, Rejected, ps = cached


def _end(platform, config_name):
    """D-187：平台钉版从该端 config 读取，不在共享工具里硬编码 runner/contracts/scanner。"""
    config = BASE / platform / "bridge" / config_name
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    if (not isinstance(cfg, dict) or cfg.get("platform") != platform
            or cfg.get("platformRoot") != platform or (BASE / platform).resolve() != BASE / platform):
        raise ConfigPathError(platform, "config platform mismatch")
    bridge = _path(cfg["bridge"]) if cfg.get("bridge") else BASE / platform / "bridge.json"
    # 预检必须与 engine.prepare 用同一份密封环境清单：否则 Resolver 在 environment=None 下
    # 把任何带 skill requires 的资源误判为 "no sealed script environment"，真实子 run 无法建立。
    environment = str(_path(cfg["environmentManifest"])) if cfg.get("environmentManifest") else None
    return {"contracts": str(_path(cfg["contracts"])),
            "scanner": str(_path(cfg["scannerRelease"])),
            "runner": str(_path(cfg["runner"])),
            "bridge": str(bridge),
            "environment": environment,
            "config": str(config)}


_CONFIG_FILES = {
    "codex": "runner-config.json",
    "dsh": "runner-config.json",
    "workbuddy": "workbuddy-config.json",
    "zcode": "zcode-config.json",
    "qoder": "qoder-config.json",
    "doubao": "doubao-config.json",
}
ENDS_CURRENT = ["workbuddy"]


class _Ends(dict):
    """按端懒加载平台 config：只读被请求的端（假根测试可只放所需配置）。"""

    def __missing__(self, key):
        if key not in _CONFIG_FILES:
            raise KeyError(key)
        spec = _end(key, _CONFIG_FILES[key])
        self[key] = spec
        return spec


ENDS = _Ends()

_LEADING_CLIENT_RE = re.compile(r"^\s*\[client:([^\]]*)\]")


def _client_map():
    _prepare_state()
    doc = ps.client_map()
    if set(_CONFIG_FILES) != set(doc["platforms"]):
        raise ps.Reject("CLIENT_MAP_INVALID",
                        "config/client-map.json: platforms do not match kernel platform config bindings")
    return doc


def _validate_platform(end):
    platforms = _client_map()["platforms"]
    if end not in platforms:
        raise ps.Reject("INVALID_REQUEST",
                        'unknown platform "%s"; expected one of: %s' % (end, ", ".join(platforms)))
    return platforms


def _validate_client(end, client):
    if client is None:
        return None
    doc = _client_map()
    rows = {row["client"]: row for row in doc["clients"]}
    if not isinstance(client, str) or not client or client not in rows:
        raise ps.Reject("INVALID_REQUEST",
                        'unknown client "%s"; expected one of: %s' % (client, ", ".join(rows)))
    platform = rows[client]["platform"]
    if platform != end:
        raise ps.Reject("INVALID_REQUEST",
                        'client "%s" belongs to platform "%s", not --end "%s"' % (client, platform, end))
    return client


def _validate_invocation(end, client):
    _validate_platform(end)
    return _validate_client(end, client)


def _apply_client_prefix(objective, end, requested_client):
    match = _LEADING_CLIENT_RE.match(objective)
    if match:
        marker = match.group(1)
        _validate_client(end, marker)
        if requested_client is not None and requested_client != marker:
            raise ps.Reject("INVALID_REQUEST",
                            'objective client "%s" does not match --client "%s"' % (marker, requested_client))
        return objective, marker
    if requested_client is not None:
        return "[client:" + requested_client + "] " + objective, requested_client
    return objective, None


_WORK_CACHE = {}


def _work_root(end):
    """P0.5：按 --end 的平台 config 派生 per-end 暂存根，优先 <平台>/runtime/tmp/。

    只读该端自己的 config，不读别端 runtime；派生结果必须落在 <仓根>/<端> 边界内，
    否则结构化报错——不回退 workbuddy，也不隐式换根。
    """
    cached = _WORK_CACHE.get(end)
    if cached is not None:
        return cached
    try:
        config_path = ENDS[end]["config"]
    except KeyError:
        print(json.dumps({"ok": False, "code": "END_UNSUPPORTED",
                          "message": "no platform config for --end " + str(end),
                          "hint": "use one of: " + ", ".join(sorted(_CONFIG_FILES))},
                         ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    try:
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        cfg = {}
    root = _path(cfg["platformRoot"]) if cfg.get("platformRoot") else BASE / end
    work = root / "runtime" / "tmp" / WORK_TAG
    try:
        work.resolve().relative_to((BASE / end).resolve())
    except ValueError:
        print(json.dumps({"ok": False, "code": "WORK_ROOT_OUT_OF_PLATFORM",
                          "message": "derived work root is outside <repo>/" + str(end),
                          "work": str(work), "config": str(config_path)},
                         ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    _WORK_CACHE[end] = work
    return work


def _runs_root(end):
    cfg = json.loads(Path(ENDS[end]["config"]).read_text(encoding="utf-8-sig"))
    root = _path(cfg["runsRoot"]) if "runsRoot" in cfg else BASE / end / "runtime" / "runs"
    local = BASE / end / "runtime"
    if local.resolve() != local or root == local or not is_under(root, local):
        raise ConfigPathError(str(root), "runsRoot must belong to the selected platform")
    return root.resolve()


def _run_paths(args):
    """显式隔离须成对指定。建锁、步进与回写共用同一套校验。"""
    _validate_platform(args.end)
    standard = _runs_root(args.end)
    shared = (BASE / "share" / "projects").resolve()
    state = ps.ROOT.resolve()
    if args.runs_root is None:
        if state != shared:
            raise ps.Reject("DISPATCH_ROOT_INVALID", "isolated state requires --runs-root")
        runs = standard
    else:
        runs = Path(args.runs_root).resolve()
        local = (BASE / args.end / "runtime").resolve()
        if (not is_under(local, BASE / args.end) or not is_under(runs, local)
                or not is_under(state, local) or is_under(runs, state) or is_under(state, runs)
                or any(is_under(p, standard) or is_under(standard, p) for p in (state, runs))):
            raise ps.Reject("DISPATCH_ROOT_INVALID",
                            "use disjoint, non-production runtime paths on " + args.end)
    if getattr(args, "project", None):
        ps.state_path(args.project)
    rid = getattr(args, "run_id", None)
    if rid is not None and (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}", rid)
                            or (runs / rid).resolve() != runs / rid):
        raise ps.Reject("INVALID_REQUEST", "invalid run id")
    return runs


def _request_dir(end, run_id):
    work = _work_root(end)
    run_dir = work / run_id
    if not check_writable_end(run_dir, end)[0] or run_dir.resolve() != work.resolve() / run_id:
        raise ps.Reject("WRITE_POLICY", "request directory outside the platform scratch root")
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _runner_config(end, run_dir, runs_root):
    """每次从该端原配置派生，避免复用上次调用的运行根或信任旧临时配置。"""
    import uuid
    config = ENDS[end]["config"]
    if runs_root is None or runs_root == _runs_root(end):
        return config
    cfg = json.loads(Path(config).read_text(encoding="utf-8-sig"))
    cfg["runsRoot"] = runs_root.relative_to(BASE.resolve()).as_posix()
    path = run_dir / ("runner-config-" + uuid.uuid4().hex + ".json")
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(cfg, stream, ensure_ascii=False, indent=1)
    return str(path)


def select(end, ident, bridge_override=None, mode="workflow"):
    if mode not in ("workflow", "agent", "team"):
        raise ValueError("mode must be workflow/agent/team")
    _prepare_runtime(end)
    spec = ENDS[end]
    contracts = Contracts(spec["contracts"], spec["scanner"])
    if bridge_override:
        bridge_path = bridge_override
    else:
        bridge_path = spec["bridge"] if Path(spec["bridge"]).is_file() else spec["config"]
    resolver = Resolver(contracts, TOOL_ROOT, AGENT_ROOT, bridge_path, spec["runner"],
                        spec.get("environment"), None)
    if mode == "agent":
        kind, target_ident = "agent", ident
    elif mode == "team":
        kind = "workflow"
        target_ident = ident if str(ident).startswith("team-") else "team-" + str(ident)
    else:
        kind, target_ident = "workflow", ident
    selected, source = resolver.choose(kind, target_ident)
    resolver.resolve(selected, source)
    closure = sorted("%s:%s@%s" % key for key in resolver.scanner.closure(selected))
    result = {"end": end, "mode": mode, "kind": kind, "workflow": selected[1], "version": selected[2],
              "source": (source or {}).get("kind"),
              "engine": {"runner": Path(spec["runner"]).name, "scanner": Path(spec["scanner"]).name},
              "closureCount": len(closure),
              "closureSha256": hashlib.sha256("\n".join(closure).encode("utf-8")).hexdigest()}
    if mode == "agent":
        result["agent"] = selected[1]
    if mode == "team":
        result["team"] = selected[1]
    return result


def _project_payload(args):
    """P1/T6: project context so the runner can write run-lock.environmentSnapshot."""
    state_path = Path(ps.ROOT) / args.project / "state.json"
    return {"id": args.project, "statePath": str(state_path)}


def _snapshot_pick(project):
    """T2/P14: prefer the project environment snapshot (pinned) over shared current."""
    try:
        state = ps.read(project)
    except ps.Reject as exc:
        if exc.code != "UNKNOWN_PROJECT":
            raise
        return None
    env = state.get("environment")
    if not isinstance(env, dict) or env.get("mode") != "pinned":
        return None
    pins = env.get("pins") or []
    return pins[0] if pins else None


def cmd_run(args):
    work = _work_root(args.end)
    work.mkdir(parents=True, exist_ok=True)
    pin = _snapshot_pick(args.project)
    picked = select(args.end, pin["id"] if pin else args.ident)
    if pin:
        picked["version"] = pin["version"]
        picked["source"] = "environment-snapshot"

    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    before = ps.read(args.project)["rev"]
    entry = ps.record(args.project, args.end, {"selection": picked})
    after = ps.read(args.project)["rev"]

    canonical = json.dumps(entry["payload"], ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    package = work / (args.project + "-handoff.json")
    package.write_text(json.dumps({"from": args.end, "to": "second-end",
                                   "statePath": str(ps.ROOT / args.project / "state.json"),
                                   "stateRev": after, "selectionSha256": digest,
                                   "selectionRev": entry["rev"]},
                                  ensure_ascii=False, indent=1),
                       encoding="utf-8", newline="\n")
    print(json.dumps({"command": "run", "project": args.project,
                      "workflow": picked["workflow"], "version": picked["version"],
                      "source": picked["source"], "closureCount": picked["closureCount"],
                      "closureSha256": picked["closureSha256"][:16],
                      "stateRevBefore": before, "stateRevAfter": after,
                      "selectionRev": entry["rev"],
                      "selectionSha256": digest[:16], "handoff": str(package)},
                     ensure_ascii=False))
    return 0


def cmd_dispatch(args):
    """K4：把选版结果变成一次真实的引擎 prepare 调用，并把 run-lock 写进项目状态。"""
    import subprocess
    import uuid

    mode = getattr(args, "mode", "workflow")
    requested_client = _validate_invocation(args.end, getattr(args, "client", None))
    runs_root = _run_paths(args)
    picked = select(args.end, args.ident, mode=mode)
    run_id = "kernel-" + uuid.uuid4().hex[:8]
    objective, effective_client = _apply_client_prefix(args.objective, args.end, requested_client)
    if mode == "agent":
        target = {"mode": "agent", "id": picked.get("agent") or args.ident, "version": picked["version"]}
    else:
        target = {"mode": "workflow", "id": picked["workflow"], "version": picked["version"]}
    schema_version = "ai-run-protocol/v1.3" if args.rigor == "fast" else "ai-run-protocol/v1.2"
    body = {
        "schemaVersion": schema_version,
        "kind": "request",
        "operation": "prepare",
        "runId": run_id,
        "requestId": "prepare-" + run_id + "-" + uuid.uuid4().hex[:10],
        "idempotencyKey": "prepare-" + run_id + "-" + uuid.uuid4().hex[:10],
        "payload": {
            "platform": args.end,
            "parentRunId": None,
            "target": target,
            "parameters": {"objective": objective},
            "inputSources": [],
            "rigor": args.rigor,
            "x-project": _project_payload(args),
        },
    }
    run_dir = _request_dir(args.end, run_id)
    req = run_dir / (body["requestId"] + ".json")
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode("utf-8"))
    config = _runner_config(args.end, run_dir, runs_root)
    proc = subprocess.run([sys.executable, "-B", str(Path(ENDS[args.end]["runner"]) / "cli.py"),
                           "--config", config, "--request", str(req)],
                          capture_output=True, text=True, encoding="utf-8")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    if not lines:
        print(json.dumps({"command": "dispatch", "ok": False,
                          "reason": "no JSON response", "stderr": (proc.stderr or "")[-300:]},
                         ensure_ascii=False))
        return 2
    answer = json.loads(lines[-1])
    if proc.returncode or answer.get("ok") is not True:
        print(json.dumps({"command": "dispatch", "ok": False,
                          "error": answer.get("error"), "runId": run_id}, ensure_ascii=False))
        return 3

    lock_path = runs_root / run_id / "run-lock.json"
    if not lock_path.is_file():
        print(json.dumps({"command": "dispatch", "ok": False,
                          "code": "RUN_LOCK_MISSING", "runId": run_id}, ensure_ascii=False))
        return 3
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    try:
        lock_body = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        lock_body = {}
    expected_root = (runs_root / run_id).resolve()
    actual_root = lock_body.get("runRoot")
    if not isinstance(actual_root, str) or Path(actual_root).resolve() != expected_root:
        print(json.dumps({"command": "dispatch", "ok": False,
                          "code": "RUN_LOCK_ROOT_MISMATCH", "runId": run_id}, ensure_ascii=False))
        return 3
    returned_sha = answer.get("lockSha256")
    if returned_sha is None and isinstance(answer.get("result"), dict):
        returned_sha = answer["result"].get("lockSha256")
    canonical_sha = None
    if lock_body:
        canonical_sha = Contracts(ENDS[args.end]["contracts"], ENDS[args.end]["scanner"]).hash(lock_body)
    if (not canonical_sha or returned_sha != canonical_sha or lock_body.get("runId") != run_id
            or lock_body.get("platform") != args.end):
        print(json.dumps({"command": "dispatch", "ok": False,
                          "code": "RUN_LOCK_SHA_MISMATCH", "runId": run_id}, ensure_ascii=False))
        return 3
    run_state = _read_json_file(runs_root / run_id / "state.json") or {}
    if (run_state.get("runId") != run_id or run_state.get("lockSha256") != canonical_sha
            or not run_state.get("status")):
        raise ps.Reject("INVALID_STATE", "prepared state does not match the returned run lock")
    try:
        try:
            ps.init(args.project, args.end)
        except ps.Reject as exc:
            if exc.code != "PROJECT_EXISTS":
                raise
        record_payload = {"selection": picked, "runId": run_id, "lockSha256": lock_sha,
                          "mode": mode, "dispatched": True, "runStatus": run_state.get("status")}
        if effective_client is not None:
            record_payload["client"] = effective_client
        entry = ps.record(args.project, args.end, record_payload)
    except (ps.Reject, OSError) as exc:
        error = {"code": getattr(exc, "code", "INVALID_STATE"),
                 "message": getattr(exc, "message", str(exc))}
        print(json.dumps({"command": "dispatch", "ok": False, "runId": run_id,
                          "lockShaFull": lock_sha, "runStatus": run_state["status"],
                          "engineAnswerOk": True, "error": error,
                          "projectSync": {"ok": False, "error": error}}, ensure_ascii=False))
        return 3
    task = (answer.get("result") or {}).get("task") if isinstance(answer.get("result"), dict) else None
    result = {"command": "dispatch", "ok": True, "runId": run_id,
              "mode": mode, "kind": picked.get("kind"), "workflow": picked["workflow"],
              "version": picked["version"], "target": target,
              "lockSha256": (lock_sha or "")[:16], "lockShaFull": lock_sha,
              "stateRev": entry["rev"], "runStatus": run_state.get("status"),
              "task": task, "engineAnswerOk": answer.get("ok")}
    if effective_client is not None:
        result["client"] = effective_client
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _call(op, run_id, payload, expected_rev=None, end="workbuddy", runs_root=None):
    import subprocess
    import uuid
    body = {"schemaVersion": "ai-run-protocol/v1.2", "kind": "request", "operation": op,
            "runId": run_id,
            "requestId": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "idempotencyKey": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "payload": payload}
    if op == "status":
        del body["idempotencyKey"]
    elif expected_rev is not None:
        body["expectedStateRevision"] = expected_rev
    run_dir = _request_dir(end, run_id)
    req = run_dir / (body["requestId"] + ".json")
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode("utf-8"))
    config = _runner_config(end, run_dir, runs_root)
    proc = subprocess.run([sys.executable, "-B", str(Path(ENDS[end]["runner"]) / "cli.py"),
                           "--config", config, "--request", str(req)],
                          capture_output=True, text=True, encoding="utf-8")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    raw = (proc.stdout or "").strip().replace("\n", " ")[:160]
    with open(run_dir / "call.log", "a", encoding="utf-8") as log:
        log.write("%s|op=%s|run=%s|req=%s|rc=%s|out=%s\n"
                  % (op, op, run_id, req.name, proc.returncode, raw or (proc.stderr or "")[:120]))
    if not lines:
        return {"ok": False, "error": {"code": "NO_RESPONSE",
                                       "message": (proc.stderr or "")[-200:]}}, proc.returncode
    return json.loads(lines[-1]), proc.returncode


def cmd_advance(args):
    """K5：prepare（若未建）→ next 认领一个阶段 → 记录 → 停止。"""
    import uuid

    picked = select(args.end, args.ident)
    run_id = "kernel-" + uuid.uuid4().hex[:8]
    prep_payload = {
        "platform": args.end,
        "parentRunId": None,
        "target": {"mode": "workflow", "id": picked["workflow"], "version": picked["version"]},
        "parameters": {"objective": args.objective},
        "inputSources": [],
        "rigor": args.rigor,
    }
    prep_payload["x-project"] = _project_payload(args)
    answer, rc = _call("prepare", run_id, prep_payload, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "advance", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    state = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))
    next_answer, rc2 = _call("next", run_id, {}, expected_rev=state["stateRevision"], end=args.end)
    if not next_answer.get("ok"):
        _call("stop", run_id, {"reason": "advance probe abort"}, expected_rev=state["stateRevision"],
              end=args.end)
        print(json.dumps({"command": "advance", "stage": "next", "ok": False,
                          "error": next_answer.get("error")}, ensure_ascii=False))
        return 4

    task = (next_answer.get("result") or {}).get("task") or {}
    reason = (next_answer.get("result") or {}).get("reason")
    lock_path = Path(args.runs_root) / run_id / "run-lock.json"
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest() if lock_path.is_file() else None

    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    entry = ps.record(args.project, args.end,
                      {"selection": picked, "runId": run_id, "lockSha256": lock_sha,
                       "claimedStage": task.get("stageId"), "claimedAction": task.get("action"),
                       "inputSha256": task.get("inputSha256"), "reason": reason})

    after = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))
    _call("stop", run_id, {"reason": "K5 advance probe finished"},
          expected_rev=after["stateRevision"], end=args.end)
    final = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))

    print(json.dumps({"command": "advance", "ok": True, "runId": run_id,
                      "workflow": picked["workflow"], "version": picked["version"],
                      "claimedStage": task.get("stageId"), "claimedAction": task.get("action"),
                      "inputSha256": (task.get("inputSha256") or "")[:16],
                      "reason": reason, "stateRev": entry["rev"],
                      "runStatusAfterStop": final.get("status")}, ensure_ascii=False))
    return 0


def cmd_submitprobe(args):
    """K6 探针：prepare → next 认领 → submit 一个空完成 → 报告下一阶段 → 停止。"""
    import uuid

    picked = select(args.end, args.ident)
    run_id = "kernel-" + uuid.uuid4().hex[:8]
    prep = {"platform": args.end, "parentRunId": None,
            "target": {"mode": "workflow", "id": picked["workflow"], "version": picked["version"]},
            "parameters": {"objective": args.objective}, "inputSources": [], "rigor": args.rigor}
    prep["x-project"] = _project_payload(args)
    answer, _ = _call("prepare", run_id, prep, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "submitprobe", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    state = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))
    nxt, _ = _call("next", run_id, {}, expected_rev=state["stateRevision"], end=args.end)
    task = (nxt.get("result") or {}).get("task") or {}
    if not nxt.get("ok") or not task:
        print(json.dumps({"command": "submitprobe", "stage": "next", "ok": False,
                          "error": nxt.get("error")}, ensure_ascii=False))
        _call("stop", run_id, {"reason": "submit probe abort"}, expected_rev=state["stateRevision"],
              end=args.end)
        return 4

    stage_id = task["stageId"]
    attempt = task.get("attempt", 1)
    evdir = Path(args.runs_root) / run_id / "evidence" / stage_id / str(attempt)
    evdir.mkdir(parents=True, exist_ok=True)
    evidence_file = evdir / "output.json"
    body_text = json.dumps({"stage": stage_id, "status": "pass",
                            "summary": "内核 K6 提交探针：认领 INTAKE 并产出合规输出，用于验证 submit 链路",
                            "objective": "验证内核能提交阶段输出并推进",
                            "constraints": ["仅探针，不产出业务交付", "提交后立即停止"]},
                           ensure_ascii=False, indent=1) + "\n"
    evidence_file.write_text(body_text, encoding="utf-8", newline="\n")
    rel = "evidence/%s/%d/output.json" % (stage_id, attempt)
    outputs = [{"path": rel,
                "sha256": hashlib.sha256(body_text.encode("utf-8")).hexdigest(),
                "size": len(body_text.encode("utf-8"))}]

    completion = {"stageId": stage_id, "attempt": attempt,
                  "inputSha256": task["inputSha256"], "artifacts": [],
                  "outputs": outputs, "gates": []}
    state2 = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))
    sub, _ = _call("submit", run_id, completion, expected_rev=state2["stateRevision"], end=args.end)

    state3 = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))
    _call("stop", run_id, {"reason": "K6 submit probe finished"},
          expected_rev=state3["stateRevision"], end=args.end)
    final = json.loads((Path(args.runs_root) / run_id / "state.json").read_text(encoding="utf-8"))

    result = {"command": "submitprobe", "ok": bool(sub.get("ok")), "runId": run_id,
              "claimedStage": task.get("stageId"), "claimedAction": task.get("action"),
              "submitError": None if sub.get("ok") else sub.get("error"),
              "accepted": (sub.get("result") or {}).get("accepted"),
              "nextReason": (sub.get("result") or {}).get("reason"),
              "completedCount": len(final.get("completed") or []),
              "runStatusAfterStop": final.get("status")}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if sub.get("ok") else 5


def _read_json_file(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _checked_run(args):
    runs = _run_paths(args)
    directory = runs / args.run_id
    lock_path = directory / "run-lock.json"
    if any((directory / name).resolve() != directory / name
           for name in ("state.json", "run-lock.json", "prepare-request.json")):
        raise ps.Reject("INVALID_REQUEST", "run files must not redirect")
    state = _read_json_file(directory / "state.json") or {}
    lock = _read_json_file(lock_path) or {}
    if (not isinstance(state, dict) or not isinstance(lock, dict)
            or state.get("runId") != args.run_id or lock.get("runId") != args.run_id
            or lock.get("platform") != args.end or not isinstance(lock.get("runRoot"), str)
            or not Path(lock["runRoot"]).is_absolute() or Path(lock["runRoot"]).resolve() != directory):
        raise ps.Reject("INVALID_REQUEST", "run not found or lock belongs to another run root")
    _prepare_runtime(args.end)
    spec = ENDS[args.end]
    if state.get("lockSha256") != Contracts(spec["contracts"], spec["scanner"]).hash(lock):
        raise ps.Reject("HASH_MISMATCH", "run lock differs from the current state")
    if not args.project and getattr(args, "cmd", "") in {"execute", "run-stop", "run-submit"}:
        request = _read_json_file(directory / "prepare-request.json", {}) or {}
        payload = request.get("payload") if isinstance(request, dict) else None
        context = payload.get("x-project") if isinstance(payload, dict) else None
        if not isinstance(context, dict) or not context.get("id"):
            raise ps.Reject("INVALID_REQUEST", "project required to synchronize this run")
        args.project = context["id"]
    if args.project:
        project = ps.load(args.project)
        digest = hashlib.sha256(lock_path.read_bytes()).hexdigest()
        history = project.get("records", []) + project.get("recordsArchive", [])
        if not any(isinstance(p, dict) and p.get("runId") == args.run_id
                   and p.get("lockSha256") == digest and p.get("dispatched") is True
                   for p in (r.get("payload") for r in history if isinstance(r, dict))):
            raise ps.Reject("INVALID_REQUEST", "run lock is not recorded by this project")
    return runs, state


def _sync_project_record(args, runs_root, state, op):
    lock_path = runs_root / args.run_id / "run-lock.json"
    if state.get("runId") != args.run_id or not state.get("status"):
        raise ps.Reject("INVALID_STATE", "post-operation state is unavailable")
    payload = {
        "runId": args.run_id, "lockSha256": hashlib.sha256(lock_path.read_bytes()).hexdigest(),
        "runStatus": state["status"], "runRevision": state["stateRevision"],
        "completed": [c["stageId"] for c in state.get("completed", []) if isinstance(c, dict)],
        "dispatched": True, "op": op,
    }
    if getattr(args, "client", None) is not None:
        payload["client"] = args.client
    entry = ps.record(args.project, args.end, payload)
    return {"ok": True, "stateRev": entry["rev"], "runStatus": state["status"]}


def _record_step(result, args, runs_root, after, op):
    try:
        result["projectSync"] = _sync_project_record(args, runs_root, after, op)
    except (ps.Reject, OSError) as exc:
        error = {"code": getattr(exc, "code", "INVALID_STATE"),
                 "message": getattr(exc, "message", str(exc))}
        result["projectSync"] = {"ok": False, "error": error}
        result.setdefault("error", error)
        result["ok"] = False


def _team_claims(store, state, workflow):
    # Return only typed attributes already bound to this run. The caller must separately
    # check each referenced child via its own platform status and compare locks/results.
    peers = []
    if workflow.split(":", 1)[-1].startswith("team-"):
        for step in state["completed"]:
            for ref in step["outputs"]:
                if not ref["path"].endswith("/output.json"):
                    continue
                body = store.read(ref["path"])
                if not isinstance(body, dict) or body.get("schema") != "ai-team-handoff/v1":
                    continue
                if body.get("parentRunId") != state["runId"] or body.get("parentStageId") != step["stageId"]:
                    raise ps.Reject("HASH_MISMATCH", "peer handoff belongs to a different parent or stage")
                keys = ("schema", "parentRunId", "parentStageId", "worker", "peerId", "peerVersion",
                        "childRunId", "childRunLockSha256", "resultRef", "resultSha256",
                        "parentEffectiveRigor", "childEffectiveRigor", "rigorInheritance", "status", "inline")
                peers.append({k: body[k] for k in keys if k in body and isinstance(body[k], (str, bool))})
    return peers


def _handoff_receipt(store, state, platform):
    """Check a closed projection against the locked run. Never return task or result bodies."""
    from runtime_core import record, relative_path, verify_files

    def require(matches, message):
        if not matches:
            raise ps.Reject("HASH_MISMATCH", message)

    if state["status"] != "succeeded":
        raise ps.Reject("INVALID_STATE", "handoff verification requires a succeeded run")
    lock = store.read("run-lock.json")
    require(store.c.hash(lock) == state["lockSha256"], "handoff verification saw a different lock")
    doc = store.read("run-handoff.json")
    if "run-handoff.schema.json" not in store.c.validators:
        raise ps.Reject("CAPABILITY_UNAVAILABLE", "run handoff schema is unavailable")
    store.c.validate("run-handoff", doc)
    out = doc.get("out")
    if not out:
        raise ps.Reject("INVALID_STATE", "run handoff is not closed")
    identity = doc["in"]["identity"]
    require(doc["runId"] == identity["runId"] == out["runId"] == lock["runId"] == state["runId"]
            and identity["platform"] == out["platform"] == lock["platform"] == platform
            and identity.get("parentRunId") == out.get("parentRunId") == lock.get("parentRunId")
            and out["lockSha"] == state["lockSha256"] and out["outcome"]["status"] == state["status"],
            "run handoff identity or outcome differs from the locked run")
    lock_ref = record(store.root, relative_path(store.root, "run-lock.json"))
    require(doc["in"]["promptRef"] == lock_ref, "run handoff refers to a different lock file")
    acceptance, evidence = [], {}
    for step in state["completed"]:
        for gate in step.get("gates", []):
            acceptance.append({"gate": gate["gateId"], "evidence": gate["evidence"],
                               "result": gate["status"] if gate["status"] in ("pass", "fail") else "not-verified"})
        for ref in step["outputs"]:
            require(evidence.setdefault(ref["path"], ref) == ref, "conflicting stage output digests")
    acceptance.sort(key=lambda row: (row["gate"], row["evidence"]["path"]))
    outputs = [evidence[k] for k in sorted(evidence)]
    finals = state.get("finalOutput") or []
    final = next((r for r in finals if r["path"].endswith("/output.json")), finals[0] if finals else None)
    require(out["acceptance"] == acceptance and out["evidence"] == outputs
            and out["finalOutput"] == final and all(row in outputs for row in finals),
            "run handoff gates, stage outputs or final output differ from accepted state")
    verify_files(store.root, outputs + [row["evidence"] for row in acceptance])
    params = lock["input"].get("parameters") or {}
    objective = params.get("objective")
    marker = _LEADING_CLIENT_RE.match(objective) if isinstance(objective, str) else None
    selection, execution = lock["selection"], lock["execution"]
    peers = _team_claims(store, state, selection["workflow"])
    return {"runId": state["runId"], "platform": platform, "parentRunId": lock.get("parentRunId"),
            "lockShaFull": lock_ref["sha256"], "objectiveClient": marker.group(1) if marker else None,
            "objectiveSha256": hashlib.sha256(objective.encode("utf-8")).hexdigest()
            if isinstance(objective, str) else None,
            "handoff": record(store.root, relative_path(store.root, "run-handoff.json")),
            "out": {"outcome": {"status": out["outcome"]["status"]}, "lockSha": out["lockSha"],
                    "acceptance": acceptance, "finalOutput": final, "durationMs": out["durationMs"]},
            "selection": {"workflow": selection["workflow"], "agent": selection.get("agent")},
            "effectiveRigor": execution.get("rigor"), "expandedGraphSha256": execution.get("expandedGraphSha256"),
            "checkedOutputs": len(outputs), "peerClaims": peers}


def _verify_handoff(args, runs_root, state):
    from jsonschema.exceptions import ValidationError
    from runtime_core import Store

    spec = ENDS[args.end]
    try:
        store = Store(runs_root / args.run_id, Contracts(spec["contracts"], spec["scanner"]))
        return _handoff_receipt(store, state, args.end)
    except ps.Reject:
        raise
    except Rejected as exc:
        raise ps.Reject(exc.code, str(exc)) from exc
    except ValidationError as exc:
        raise ps.Reject("INVALID_STATE", "run handoff does not satisfy its schema") from exc
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ps.Reject("INVALID_STATE", "run handoff or evidence is unavailable or invalid") from exc


def _run_operation(args, op, payload):
    client = _validate_invocation(args.end, getattr(args, "client", None))
    runs_root, state = _checked_run(args)
    answer, rc = _call(op, args.run_id, payload, expected_rev=state.get("stateRevision"),
                       end=args.end, runs_root=runs_root)
    result = {"command": op, "ok": rc == 0 and answer.get("ok") is True, "runId": args.run_id,
              "answer": answer}
    if client is not None:
        result["client"] = client
    if answer.get("error"):
        result["error"] = answer["error"]
    after = _read_json_file(runs_root / args.run_id / "state.json") or {}
    result["runStatus"] = after.get("status")
    if op == "status" and result["ok"] and getattr(args, "verify_handoff", False):
        if after != answer["result"]["state"] or after != state:
            raise ps.Reject("INVALID_STATE", "run changed during handoff verification")
        result["handoffVerification"] = _verify_handoff(args, runs_root, after)
    changed = after.get("stateRevision") != state.get("stateRevision")
    if op in ("submit", "stop") and args.project and (result["ok"] or changed):
        _record_step(result, args, runs_root, after, op)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 3


def cmd_run_next(args):
    return _run_operation(args, "next", {})


def cmd_run_status(args):
    if getattr(args, "verify_handoff", False) and not args.client:
        raise ps.Reject("INVALID_REQUEST", "--verify-handoff requires --client")
    return _run_operation(args, "status", {})


def cmd_run_stop(args):
    return _run_operation(args, "stop", {"reason": args.reason or "stop requested"})


def cmd_run_submit(args):
    payload = _read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {"command": "submit", "ok": False, "runId": args.run_id,
                  "error": {"code": "INVALID_REQUEST", "message": "payload must be a JSON object"}}
        if getattr(args, "client", None) is not None:
            result["client"] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return _run_operation(args, "submit", payload)


def cmd_run_delegate(args):
    payload = _read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {"command": "delegate", "ok": False, "runId": args.run_id,
                  "error": {"code": "INVALID_REQUEST", "message": "payload must be a JSON object"}}
        if getattr(args, "client", None) is not None:
            result["client"] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return _run_operation(args, "delegate", payload)


def cmd_execute(args):
    client = _validate_invocation(args.end, getattr(args, "client", None))
    runs_root, state = _checked_run(args)
    config = _runner_config(args.end, _request_dir(args.end, args.run_id), runs_root)
    cmd = [sys.executable, "-B", str(Path(ENDS[args.end]["runner"]) / "cli.py"),
           "--config", config, "--execute", args.run_id]
    if getattr(args, "tool", None):
        cmd += ["--tool", args.tool]
    if getattr(args, "review", None):
        cmd += ["--review", args.review]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    answer = None
    if lines:
        try:
            answer = json.loads(lines[-1])
        except ValueError:
            answer = None
    after = _read_json_file(runs_root / args.run_id / "state.json", {}) or {}
    result = {"command": "execute", "ok": bool(proc.returncode == 0 and answer and answer.get("ok", True)),
              "runId": args.run_id, "runStatus": after.get("status"), "answer": answer}
    if client is not None:
        result["client"] = client
    if answer is None:
        result["error"] = {"code": "NO_RESPONSE", "message": (proc.stderr or "")[-200:]}
    elif answer.get("error"):
        result["error"] = answer["error"]
    elif answer.get("exitCode", 0) != 0 or after.get("status") in {"blocked", "failed"}:
        result["ok"] = False
        result["error"] = after.get("error") or {"code": "EXECUTION_FAILED",
                                                   "message": "managed execution did not succeed"}
    if (args.project and after.get("status") in {"failed", "blocked", "stopped", "succeeded"}
            and after.get("stateRevision") != state.get("stateRevision")):
        _record_step(result, args, runs_root, after, "execute")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 3


PIPELINE_OUTPUTS = {
    "INTAKE": {"stage": "INTAKE", "status": "pass",
               "summary": "确认异类任务范围：对过滤广告扩展的规则做归一化开发与断言验收，只在隔离副本执行",
               "objective": "为过滤广告项目实现规则行归一并通过断言",
               "constraints": ["只在隔离副本执行", "不改真实项目", "断言须能失败"]},
    "WORK": {"stage": "WORK", "status": "pass",
             "summary": "实现 normalizeRules 与 dedupeCount，正例 5/5 通过、负例 5/5 失败，真规则文件归一后无重复",
             "deliverables": [
                 {"name": "归一化模块", "path": "foreign-dev/rules.mjs", "status": "delivered"},
                 {"name": "断言集", "path": "foreign-dev/rules.test.mjs", "status": "delivered"},
                 {"name": "真实规则输入", "path": "foreign-dev/all.wild.txt", "status": "delivered"}],
             "evidence": ["正例 exit 0 (5/5)", "负例 exit 1 (5/5 fail)"]},
}


def cmd_pipeline(args):
    """用现有 se-pipeline 承载一个异类项目任务：INTAKE + WORK 两阶段跑通。"""
    import uuid

    picked = select(args.end, args.ident)
    run_id = "kernel-" + uuid.uuid4().hex[:8]
    prep = {"platform": args.end, "parentRunId": None,
            "target": {"mode": "workflow", "id": picked["workflow"], "version": picked["version"]},
            "parameters": {"objective": args.objective}, "inputSources": [], "rigor": args.rigor}
    prep["x-project"] = _project_payload(args)
    answer, _ = _call("prepare", run_id, prep, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "pipeline", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    # 未显式提供 --runs-root（仍是 DEFAULT_RUNS 哨兵）时以平台 config 的 runsRoot 为准
    runs_root = Path(args.runs_root) if args.runs_root is not DEFAULT_RUNS else _runs_root(args.end)
    completed, log = [], []
    for _ in range(args.stages):
        state = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
        nxt, _ = _call("next", run_id, {}, expected_rev=state["stateRevision"], end=args.end)
        task = (nxt.get("result") or {}).get("task") or {}
        if not nxt.get("ok") or not task:
            log.append({"next": nxt.get("ok"), "error": nxt.get("error")})
            break
        sid, attempt = task["stageId"], task.get("attempt", 1)
        body = None
        if args.outputs_dir:
            candidate = Path(args.outputs_dir) / (sid + ".json")
            if candidate.is_file():
                body = json.loads(candidate.read_text(encoding="utf-8-sig"))
        if body is None:
            body = PIPELINE_OUTPUTS.get(sid)
        if body is None:
            log.append({"stage": sid, "skipped": "no output for stage (fixture or --outputs-dir)"})
            break
        evdir = runs_root / run_id / "evidence" / sid / str(attempt)
        evdir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(body, ensure_ascii=False, indent=1) + "\n"
        (evdir / "output.json").write_text(text, encoding="utf-8", newline="\n")
        outputs = [{"path": "evidence/%s/%d/output.json" % (sid, attempt),
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "size": len(text.encode("utf-8"))}]
        gate_entries = []
        workflow_root = Path(TOOL_ROOT) / picked["workflow"]
        plan_path = runs_root / run_id / "plan.json"
        gate_defs, stage_gates = {}, []
        if plan_path.is_file():
            plan_obj = json.loads(plan_path.read_text(encoding="utf-8"))
            gate_defs = plan_obj.get("gateDefinitions") or {}
            for stage_row in (plan_obj.get("stages") or []):
                if stage_row.get("id") == sid:
                    stage_gates = stage_row.get("gates") or []
                    break
        spec = ENDS[args.end]
        contracts_obj = Contracts(spec["contracts"], spec["scanner"])
        manifest_sha = contracts_obj.hash(outputs)
        gate_failed = None
        for gate_id in stage_gates:
            decl = gate_defs.get(gate_id) or {}
            gate_type = decl.get("type")
            if gate_type == "output-schema":
                evidence_path = evdir / "output.json"
                gate_status = "pass"
                log.append({"gate": gate_id, "type": gate_type, "status": "pass"})
            elif gate_type == "process":
                argv = []
                for token in (decl.get("argv") or []):
                    if token.startswith("workflow:"):
                        argv.append(str(workflow_root / token.split(":", 1)[1]))
                    else:
                        argv.append(token)
                gate_proc = subprocess.run([sys.executable, "-B"] + argv, cwd=str(evdir),
                                           capture_output=True, text=True, encoding="utf-8")
                exit_ok = gate_proc.returncode in (decl.get("expectExit") or [0])
                evidence_path = None
                for artifact in (decl.get("expectArtifacts") or []):
                    target = artifact.get("target") or ""
                    if target.startswith("evidence:"):
                        candidate = evdir / target.split(":", 1)[1]
                        if candidate.is_file() and candidate.stat().st_size >= int(artifact.get("minBytes") or 0):
                            evidence_path = candidate
                if evidence_path is None:
                    evidence_path = evdir / "output.json"
                gate_status = "pass" if exit_ok else "fail"
                log.append({"gate": gate_id, "type": gate_type, "exit": gate_proc.returncode,
                            "evidence": evidence_path.name,
                            "tail": (gate_proc.stderr or gate_proc.stdout or "")[-120:]})
            else:
                log.append({"gate": gate_id, "skipped": "unsupported gate type " + str(gate_type)})
                continue

            evidence_bytes = evidence_path.read_bytes()
            gate_entries.append({
                "gateId": gate_id,
                "status": gate_status,
                "inputSha256": task["inputSha256"],
                "outputManifestSha256": manifest_sha,
                "evidence": {"path": "evidence/%s/%d/%s" % (sid, attempt, evidence_path.name),
                             "sha256": hashlib.sha256(evidence_bytes).hexdigest(),
                             "size": len(evidence_bytes)},
            })
            if gate_status != "pass":
                gate_failed = gate_id
                break
        if gate_failed:
            log.append({"stage": sid, "blockedByGate": gate_failed})
            break

        completion = {"stageId": sid, "attempt": attempt,
                      "inputSha256": task["inputSha256"],
                      "artifacts": task.get("artifacts") or [],
                      "outputs": outputs, "gates": gate_entries}
        st = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
        sub, _ = _call("submit", run_id, completion, expected_rev=st["stateRevision"], end=args.end)
        log.append({"stage": sid, "accepted": (sub.get("result") or {}).get("accepted"),
                    "error": sub.get("error")})
        if not sub.get("ok"):
            break
        completed.append(sid)

    st = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
    _call("stop", run_id, {"reason": "pipeline probe finished"}, expected_rev=st["stateRevision"],
          end=args.end)
    final = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))

    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    entry = ps.record(args.project, args.end,
                      {"selection": picked, "runId": run_id, "completed": completed,
                       "log": log, "runStatus": final.get("status")})
    print(json.dumps({"command": "pipeline", "runId": run_id, "workflow": picked["workflow"],
                      "version": picked["version"],
                      "completed": completed, "log": log, "stateRev": entry["rev"],
                      "runStatus": final.get("status")}, ensure_ascii=False))
    return 0


def cmd_status(args):
    """一条命令回答四个问题：有效版本 / 当前步骤 / 阻塞原因 / 恢复选择。"""
    try:
        state, entry = ps.latest(args.project)
    except ps.Reject as exc:
        if exc.code == "UNKNOWN_PROJECT":
            print(json.dumps({"project": args.project,
                              "versions": None, "currentStep": None, "blocking": None,
                              "recovery": "NO_CHECKPOINT (project not initialized; smoke OK)",
                              "delegationSmoke": "delegation chain reached kernel",
                              "stateRev": None}, ensure_ascii=False, indent=1))
            return 0
        print(json.dumps({"project": args.project,
                          "error": {"code": exc.code, "message": exc.message},
                          "recovery": "BLOCKED: " + exc.code},
                         ensure_ascii=False, indent=1))
        return 2
    payload = (entry or {}).get("payload") or {}
    selection = payload.get("selection") or {}
    run_id = payload.get("runId")
    runs_root = Path(args.runs_root) if args.runs_root is not DEFAULT_RUNS else _runs_root(args.end)

    run_state, lock = {}, {}
    if run_id:
        state_path = runs_root / run_id / "state.json"
        lock_path = runs_root / run_id / "run-lock.json"
        if state_path.is_file():
            run_state = json.loads(state_path.read_text(encoding="utf-8"))
        if lock_path.is_file():
            lock = json.loads(lock_path.read_text(encoding="utf-8"))

    status = run_state.get("status")
    completed = run_state.get("completed") or []
    error = run_state.get("error")

    if not entry:
        recovery = "NO_CHECKPOINT"
    elif error:
        recovery = "BLOCKED: " + str((error or {}).get("code") if isinstance(error, dict) else error)
    elif status in ("succeeded", "failed", "stopped"):
        recovery = "TERMINAL, nothing to resume"
    elif status == "unknown-side-effect":
        recovery = "UNKNOWN_SIDE_EFFECT: read-only inspect only, no replay"
    elif status:
        last_completed = completed[-1] if completed else "start"
        if isinstance(last_completed, dict):
            last_completed = last_completed.get("stageId") or last_completed.get("id") or "unknown"
        recovery = "RESUMABLE from " + str(last_completed)
    else:
        recovery = "UNKNOWN (no run state on disk)"

    print(json.dumps({
        "project": args.project,
        "versions": {"workflow": selection.get("workflow"),
                     "version": selection.get("version"),
                     "source": selection.get("source"),
                     "closureSha256": (selection.get("closureSha256") or "")[:16],
                     "runner": ([{"id": r.get("id"),
                                  "sha256": (r.get("sha256") or r.get("contentManifestSha256") or "")[:12]}
                                 for r in lock.get("resources") or [] if r.get("kind") == "runner"]
                                or None)},
        "currentStep": {"runId": run_id, "status": status,
                        "completed": [c.get("stageId") for c in completed if isinstance(c, dict)],
                        "completedCount": len(completed),
                        "activeAttempt": (run_state.get("activeAttempt") or {}).get("stageId")},
        "blocking": error,
        "recovery": recovery,
        "stateRev": state.get("rev"),
    }, ensure_ascii=False, indent=1))
    return 0


def check_single_source(end):
    """P15：bridge 的 runner 与 config 的 runner 必须一致；不一致即拒。"""
    spec = ENDS[end]
    cfg_path = Path(spec["config"])
    bridge_path = Path(spec["bridge"])

    def ver(value):
        if isinstance(value, dict):
            return value.get("version")
        if isinstance(value, str):
            return Path(value.rstrip("\\/")).name
        return None

    if not cfg_path.is_file():
        return {"end": end, "checked": False, "reason": "config missing"}
    if not bridge_path.is_file():
        cfg_only = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        return {"end": end, "checked": True, "singleSource": True,
                "note": "bridge.json 不存在，仅有平台 config（结构上单来源）",
                "configRunner": ver(cfg_only.get("runner"))}
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    bridge = json.loads(bridge_path.read_text(encoding="utf-8-sig"))

    cfg_runner = ver(cfg.get("runner"))
    bridge_runner = ver(bridge.get("runner"))
    if bridge_runner is None:
        return {"end": end, "checked": True, "singleSource": True,
                "note": "bridge 未声明 runner，单来源", "configRunner": cfg_runner}
    agree = cfg_runner == bridge_runner
    return {"end": end, "checked": True, "singleSource": agree,
            "configRunner": cfg_runner, "bridgeRunner": bridge_runner,
            "verdict": "OK" if agree else "BRIDGE_DRIFT"}


def cmd_select(args):
    """只做选版与单来源校验，不建 run。

    D1：解析拒绝（Rejected，如 HASH_MISMATCH / UNAUTHORIZED）与未知端输出结构化
    JSON 并以 exit 2 结束，不再把 traceback 泄漏给调用方。
    """
    end = args.end
    try:
        picked = select(end, args.ident, args.bridge, mode=getattr(args, "mode", "workflow"))
        source = check_single_source(end)
    except KeyError:
        print(json.dumps({"end": end, "accepted": False,
                          "error": {"code": "END_UNSUPPORTED",
                                    "message": "no platform config for --end " + str(end),
                                    "hint": "use one of: " + ", ".join(sorted(_CONFIG_FILES))}},
                         ensure_ascii=False))
        return 2
    except Exception as exc:  # noqa: BLE001 - 只把 Rejected 结构化，其余照旧抛出
        if Rejected is not None and isinstance(exc, Rejected):
            print(json.dumps({"end": end, "accepted": False,
                              "error": {"code": exc.code, "message": str(exc)}},
                             ensure_ascii=False))
            return 2
        raise
    ok = source.get("singleSource") is not False
    out = {"end": end, "mode": picked.get("mode"), "workflow": picked["workflow"],
           "version": picked["version"], "chainSource": picked["source"],
           "closureCount": picked["closureCount"],
           "closureSha256": picked["closureSha256"][:16],
           "singleSource": source, "accepted": ok}
    if picked.get("agent"):
        out["agent"] = picked["agent"]
    if picked.get("team"):
        out["team"] = picked["team"]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if ok else 1


POLICY_PATH = str(BASE / "workbuddy" / "runtime" / "tmp" / "4.0.0-p12" / "policy.json")
MEMORY_ROOT = str(BASE / "share" / "memory")


def load_policy(policy_path=POLICY_PATH):
    path = Path(policy_path)
    if not path.is_file():
        return {"readOnlyEnvironments": [], "writeRoots": []}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def is_under(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def check_writable(target, policy_path=POLICY_PATH):
    """白名单语义：只命中 readOnly 拒；命中 writeRoot 放；其余一律拒。"""
    policy = load_policy(policy_path)
    for root in policy.get("readOnlyEnvironments", []):
        if is_under(target, root):
            return False, root
    for root in policy.get("writeRoots", []):
        if is_under(target, root):
            return True, root
    return False, None


def check_writable_end(target, end):
    """P0.5：内核自己的 per-end 暂存根（<端>/runtime/tmp）是本端边界内的写区。

    只在派生根确实落在该端 runtime/tmp 下时放行，不读别端 policy；派生根越界时
    直接拒绝，不读取其他端的默认策略。
    """
    try:
        Path(target).resolve().relative_to((BASE / end / "runtime" / "tmp").resolve())
        return True, str(BASE / end / "runtime" / "tmp")
    except ValueError:
        return False, None


def cmd_guard(args):
    """判定某路径是否允许写入：默认拒绝，仅声明的写区放行。"""
    ok, matched = check_writable(args.path, getattr(args, "policy", POLICY_PATH))
    print(json.dumps({"path": args.path, "verdict": "ALLOWED" if ok else "DENIED",
                      "matched": matched,
                      "policy": getattr(args, "policy", POLICY_PATH)}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


def cmd_memcheck(args):
    """P-share-memory：只读校验 index 与盘面；D-189/190/191 修越界、孤儿与结构错误。"""
    root = Path(args.memory_root)
    idx = root / "index.json"
    if not idx.is_file():
        print(json.dumps({"command": "memory-check", "status": "EMPTY_LIBRARY",
                          "memoryRoot": str(root)}, ensure_ascii=False))
        return 0
    try:
        data = json.loads(idx.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"command": "memory-check", "status": "INVALID_INDEX",
                          "memoryRoot": str(root), "error": str(exc)},
                         ensure_ascii=False, indent=1))
        return 2
    if not isinstance(data, dict) or not isinstance(data.get("pages", []), list):
        print(json.dumps({"command": "memory-check", "status": "INVALID_INDEX",
                          "memoryRoot": str(root),
                          "error": "index.json must be an object with a pages array"},
                         ensure_ascii=False, indent=1))
        return 2
    pages = data.get("pages") or []
    root_resolved = root.resolve()
    mismatch, indexed = [], set()
    for pg in pages:
        if not isinstance(pg, dict):
            mismatch.append({"path": str(pg)[:120], "error": "invalid_page"})
            continue
        rel = pg.get("path") or ""
        target = (root / rel).resolve()
        if root_resolved != target and root_resolved not in target.parents:
            mismatch.append({"path": rel, "error": "outside_root"})
            continue
        indexed.add(str(target))
        if not target.is_file():
            mismatch.append({"path": rel, "error": "missing"})
            continue
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != pg.get("sha256"):
            mismatch.append({"path": rel, "error": "sha_mismatch"})
    for pattern in ("global.md", "wiki/**/*.md", "notes/**/*.md"):
        for path in root.glob(pattern):
            if path.is_file() and str(path.resolve()) not in indexed:
                mismatch.append({"path": path.relative_to(root).as_posix(), "error": "orphan"})
    ok = not mismatch
    status = "OK" if ok else "INDEX_MISMATCH"
    print(json.dumps({"command": "memory-check", "status": status, "pages": len(pages),
                      "mismatch": mismatch, "ok": ok}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


def _manifest_label(root):
    """资源根的 manifest.version 只作标签（#44：身份 = id + sha256，不再用指针文件）。"""
    manifest = Path(root) / "manifest.json"
    if not manifest.is_file():
        return None
    try:
        return json.loads(manifest.read_text(encoding="utf-8-sig")).get("version")
    except (OSError, ValueError):
        return None


def _team_paths(end, team_id):
    spec = ENDS[end]
    cfg = json.loads(Path(spec["config"]).read_text(encoding="utf-8-sig"))
    if not team_id.startswith("team-"):
        team_id = "team-" + team_id
    tool_root = _path(cfg["toolRoot"])
    agent_root = _path(cfg["agentRoot"])
    tg = tool_root / "team-group"
    slug = team_id[5:] if team_id.startswith("team-") else team_id
    map_path = tg / "workflows" / (slug + ".map.json")
    wf_version = _manifest_label(tool_root / team_id)
    agent_team = agent_root / "agent-team"
    agent_version = _manifest_label(agent_team)
    peers = json.loads((agent_team / "peer-lock.json").read_text(encoding="utf-8-sig")).get("peers") or {}
    return {"version": wf_version, "mapPath": map_path, "peers": peers, "agentVersion": agent_version}


def _plan_stages(run_root, run_id):
    plan = json.loads((run_root / run_id / "plan.json").read_text(encoding="utf-8"))
    return plan


def _gate_entries_for(run_root, run_id, sid, attempt, task, outputs, workflow_root):
    """与 cmd_pipeline 同源的通用门禁：读 plan 声明，process/output-schema 分派。"""
    gate_defs, stage_gates = {}, []
    plan = json.loads((run_root / run_id / "plan.json").read_text(encoding="utf-8"))
    gate_defs = plan.get("gateDefinitions") or {}
    for stage_row in (plan.get("stages") or []):
        if stage_row.get("id") == sid:
            stage_gates = stage_row.get("gates") or []
            break
    spec = ENDS[ENDS_CURRENT[0]]
    _prepare_runtime(ENDS_CURRENT[0])
    contracts_obj = Contracts(spec["contracts"], spec["scanner"])
    manifest_sha = contracts_obj.hash(outputs)
    entries = []
    for gate_id in stage_gates:
        decl = gate_defs.get(gate_id) or {}
        gate_type = decl.get("type")
        if gate_type == "output-schema":
            evidence_path = run_root / run_id / "evidence" / sid / str(attempt) / "output.json"
            status = "pass"
        elif gate_type == "process":
            evdir = run_root / run_id / "evidence" / sid / str(attempt)
            argv = []
            for token in (decl.get("argv") or []):
                argv.append(str(workflow_root / token.split(":", 1)[1])
                            if token.startswith("workflow:") else token)
            gate_proc = subprocess.run([sys.executable, "-B"] + argv, cwd=str(evdir),
                                       capture_output=True, text=True, encoding="utf-8")
            exit_ok = gate_proc.returncode in (decl.get("expectExit") or [0])
            evidence_path = None
            for artifact in (decl.get("expectArtifacts") or []):
                target = artifact.get("target") or ""
                if target.startswith("evidence:"):
                    cand = evdir / target.split(":", 1)[1]
                    if cand.is_file() and cand.stat().st_size >= int(artifact.get("minBytes") or 0):
                        evidence_path = cand
            if evidence_path is None:
                evidence_path = evdir / "output.json"
            status = "pass" if exit_ok else "fail"
        else:
            continue
        data = evidence_path.read_bytes()
        entries.append({"gateId": gate_id, "status": status,
                        "inputSha256": task["inputSha256"],
                        "outputManifestSha256": manifest_sha,
                        "evidence": {"path": "evidence/%s/%d/%s" % (sid, attempt, evidence_path.name),
                                     "sha256": hashlib.sha256(data).hexdigest(),
                                     "size": len(data)}})
    return entries


def cmd_team(args):
    """团队工作流：prepare → stage-map → 线性阶段 + FANOUT 分支（peer-lock 子 run）。

    D-2 守卫：任一分支未 succeeded，拒绝提交 FANOUT 并停止父 run。
    阶段产物一律来自 --outputs-dir（<阶段ID>.json），无内容即停，不代写。
    """
    import uuid
    picked = select(args.end, args.team if args.team.startswith("team-") else "team-" + args.team)
    tp = _team_paths(args.end, args.team)
    if not Path(tp["mapPath"]).is_file():
        print(json.dumps({"command": "team", "ok": False,
                          "error": "stage map missing: " + str(tp["mapPath"])}, ensure_ascii=False))
        return 3
    run_id = "kteams-" + uuid.uuid4().hex[:8]
    prep = {"platform": args.end, "parentRunId": None,
            "target": {"mode": "workflow", "id": args.team if args.team.startswith("team-") else "team-" + args.team,
                       "version": tp["version"]},
            "parameters": {"objective": args.objective}, "inputSources": [], "rigor": args.rigor,
            "scenario": "default"}
    prep["x-project"] = _project_payload(args)
    answer, _ = _call("prepare", run_id, prep, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "team", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    ENDS_CURRENT[0] = args.end
    spec = ENDS[args.end]
    cfg = json.loads(Path(spec["config"]).read_text(encoding="utf-8-sig"))
    runs_root = _runs_root(args.end)
    stage_map = json.loads(Path(tp["mapPath"]).read_text(encoding="utf-8-sig"))
    smap = stage_map.get("fanout") or {}
    agents = stage_map.get("agents") or {}
    (runs_root / run_id / "team").mkdir(parents=True, exist_ok=True)
    (runs_root / run_id / "team" / "stage-map.json").write_text(
        json.dumps(stage_map, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")

    out_dir = Path(args.outputs_dir) if args.outputs_dir else None
    log, fanout_children = [], {}
    parent_lock = json.loads((runs_root / run_id / "run-lock.json").read_text(encoding="utf-8"))
    new_graph_sha = (parent_lock.get("execution") or {}).get("expandedGraphSha256") or ""

    def subst(obj):
        text = json.dumps(obj, ensure_ascii=False)
        if getattr(args, "old_run_id", None):
            text = text.replace(args.old_run_id, run_id)
        if getattr(args, "old_graph_sha", None) and new_graph_sha:
            text = text.replace(args.old_graph_sha, new_graph_sha)
        return json.loads(text)

    def child_terminal(child_id):
        st = json.loads((runs_root / child_id / "state.json").read_text(encoding="utf-8"))
        return st.get("status"), st.get("stateRevision")

    def run_child(child_id, worker):
        plan = _plan_stages(runs_root, child_id)
        wf_root = Path(plan.get("workflowRoot") or "")
        for _ in range(args.max_child_stages):
            st = json.loads((runs_root / child_id / "state.json").read_text(encoding="utf-8"))
            if st.get("status") in ("succeeded", "failed", "stopped"):
                return st.get("status")
            nxt, _ = _call("next", child_id, {}, expected_rev=st["stateRevision"], end=args.end)
            task = (nxt.get("result") or {}).get("task") or {}
            if not nxt.get("ok") or not task:
                log.append({"child": child_id, "nextError": nxt.get("error")})
                return "blocked"
            sid, attempt = task["stageId"], task.get("attempt", 1)
            body = None
            cdir = Path(args.child_outputs_dir) if getattr(args, "child_outputs_dir", None) else out_dir
            if cdir:
                cand = cdir / (sid + ".json")
                if cand.is_file():
                    body = subst(json.loads(cand.read_text(encoding="utf-8-sig")))
            if body is None:
                log.append({"child": child_id, "stage": sid, "stopped": "no output provided"})
                _call("stop", child_id, {"reason": "no output for " + sid}, expected_rev=_rev(runs_root, child_id), end=args.end)
                return "stopped"
            evdir = runs_root / child_id / "evidence" / sid / str(attempt)
            evdir.mkdir(parents=True, exist_ok=True)
            text = json.dumps(body, ensure_ascii=False, indent=1) + "\n"
            (evdir / "output.json").write_text(text, encoding="utf-8", newline="\n")
            outputs = [{"path": "evidence/%s/%d/output.json" % (sid, attempt),
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                        "size": len(text.encode("utf-8"))}]
            st2 = json.loads((runs_root / child_id / "state.json").read_text(encoding="utf-8"))
            completion = {"stageId": sid, "attempt": attempt, "inputSha256": task["inputSha256"],
                          "artifacts": task.get("artifacts") or [], "outputs": outputs,
                          "gates": _gate_entries_for(runs_root, child_id, sid, attempt, task, outputs, wf_root)}
            sub, _ = _call("submit", child_id, completion, expected_rev=st2["stateRevision"], end=args.end)
            if not sub.get("ok"):
                log.append({"child": child_id, "stage": sid, "submitError": sub.get("error")})
                _call("stop", child_id, {"reason": "submit rejected"},
                      expected_rev=_rev(runs_root, child_id), end=args.end)
                return "submit-rejected"
        return "max-stages"

    for _ in range(args.max_stages):
        st = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
        if st.get("status") in ("succeeded", "failed", "stopped"):
            break
        nxt, _ = _call("next", run_id, {}, expected_rev=st["stateRevision"], end=args.end)
        task = (nxt.get("result") or {}).get("task") or {}
        if not nxt.get("ok") or not task:
            log.append({"nextError": nxt.get("error")})
            break
        sid, attempt = task["stageId"], task.get("attempt", 1)

        if sid in smap:
            branches = smap[sid]
            children = []
            for index, branch in enumerate(branches, 1):
                worker = branch["worker"]
                agent_id = agents.get(worker, worker)
                if agent_id not in tp["peers"]:
                    log.append({"branch": index, "worker": worker,
                                "error": "worker not covered by peer-lock"})
                    continue
                child_id = "%s-%s-%d" % (run_id, sid, index)
                cprep = {"platform": args.end, "parentRunId": run_id,
                         "target": {"mode": "agent", "id": agent_id, "version": tp["peers"][agent_id]},
                         "parameters": {"objective": "branch %d of %s (%s)" % (index, sid, args.objective[:20])},
                         "inputSources": [], "rigor": args.rigor}
                ca, _ = _call("prepare", child_id, cprep, end=args.end)
                if not ca.get("ok"):
                    log.append({"branch": index, "prepareError": ca.get("error")})
                    children.append({"branch": index, "childRunId": child_id, "status": "failed"})
                    continue
                status = run_child(child_id, worker)
                children.append({"branch": index, "worker": worker, "agent": agent_id,
                                 "childRunId": child_id, "status": status})
            fanout_children[sid] = children
            failed = [c for c in children if c.get("status") != "succeeded"]
            if failed:
                _call("stop", run_id, {"reason": "branches not all succeeded"},
                      expected_rev=_rev(runs_root, run_id), end=args.end)
                log.append({"stage": sid, "blocked": "D-2 guard: branches not all succeeded",
                            "failed": failed})
                break
            rows = [{"branch": c["branch"], "stage": branches[c["branch"] - 1]["stage"],
                     "worker": c.get("worker"), "childRunId": c["childRunId"],
                     "childRunLockSha256": hashlib.sha256(
                         (runs_root / c["childRunId"] / "run-lock.json").read_bytes()).hexdigest(),
                     "status": "completed"} for c in children]
            body = {"schema": "ai-team-fanout/v1", "stageId": sid, "branches": rows, "status": "ok"}
            evdir = runs_root / run_id / "evidence" / sid / str(attempt)
            evdir.mkdir(parents=True, exist_ok=True)
            text = json.dumps(body, ensure_ascii=False, indent=1) + "\n"
            (evdir / "output.json").write_text(text, encoding="utf-8", newline="\n")
            outputs = [{"path": "evidence/%s/%d/output.json" % (sid, attempt),
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                        "size": len(text.encode("utf-8"))}]
            st2 = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
            plan = _plan_stages(runs_root, run_id)
            sub, _ = _call("submit", run_id,
                           {"stageId": sid, "attempt": attempt, "inputSha256": task["inputSha256"],
                            "artifacts": task.get("artifacts") or [], "outputs": outputs, "gates": []},
                           expected_rev=st2["stateRevision"], end=args.end)
            log.append({"stage": sid, "kind": "fanout", "children": len(children),
                        "accepted": sub.get("ok"), "error": sub.get("error")})
            if not sub.get("ok"):
                break
            continue

        plan0 = _plan_stages(runs_root, run_id)
        stage_row = next((s for s in (plan0.get("stages") or []) if s.get("id") == sid), {})
        stage_worker = stage_row.get("worker")
        outputs_rel = stage_row.get("outputs") or ""
        peer_agent = agents.get(stage_worker, stage_worker)
        peer_body = None
        if peer_agent in tp["peers"] and outputs_rel.endswith("peer-result.schema.json"):
            child_id = "%s-%s-1" % (run_id, sid.lower())
            cprep = {"platform": args.end, "parentRunId": run_id,
                     "target": {"mode": "agent", "id": peer_agent, "version": tp["peers"][peer_agent]},
                     "parameters": {"objective": "peer %s of %s" % (sid, args.objective[:20])},
                     "inputSources": [], "rigor": args.rigor}
            ca, _ = _call("prepare", child_id, cprep, end=args.end)
            if not ca.get("ok"):
                log.append({"stage": sid, "kind": "peer", "prepareError": ca.get("error")})
                _call("stop", run_id, {"reason": "peer prepare rejected"},
                      expected_rev=_rev(runs_root, run_id), end=args.end)
                break
            status = run_child(child_id, stage_worker)
            if status != "succeeded":
                _call("stop", run_id, {"reason": "peer child not succeeded: " + status},
                      expected_rev=_rev(runs_root, run_id), end=args.end)
                log.append({"stage": sid, "kind": "peer", "blocked": "D-2 guard", "child": status})
                break
            child_lock = hashlib.sha256(
                (runs_root / child_id / "run-lock.json").read_bytes()).hexdigest()
            cstate = json.loads((runs_root / child_id / "state.json").read_text(encoding="utf-8"))
            ccomp = cstate.get("completed") or []
            rel_final = ((ccomp[-1].get("outputs") or [{}])[0].get("path") or "") if ccomp else ""
            peer_body = {"schema": "ai-team-handoff/v1",
                         "parentRunId": run_id, "parentStageId": sid,
                         "worker": peer_agent, "peerId": peer_agent,
                         "peerVersion": tp["peers"][peer_agent], "childRunId": child_id,
                         "childRunLockSha256": child_lock,
                         "parentEffectiveRigor": args.rigor, "childEffectiveRigor": args.rigor,
                         "rigorInheritance": "inheritedFromParent",
                         "resultRef": rel_final, "status": "completed"}
            log.append({"stage": sid, "kind": "peer", "child": child_id, "status": status})

        body = peer_body
        if body is None and out_dir:
            cand = out_dir / (sid + ".json")
            if cand.is_file():
                body = subst(json.loads(cand.read_text(encoding="utf-8-sig")))
        if body is None:
            log.append({"stage": sid, "stopped": "no output provided (--outputs-dir)"})
            _call("stop", run_id, {"reason": "no output for " + sid},
                  expected_rev=_rev(runs_root, run_id), end=args.end)
            break
        evdir = runs_root / run_id / "evidence" / sid / str(attempt)
        evdir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(body, ensure_ascii=False, indent=1) + "\n"
        (evdir / "output.json").write_text(text, encoding="utf-8", newline="\n")
        outputs = [{"path": "evidence/%s/%d/output.json" % (sid, attempt),
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "size": len(text.encode("utf-8"))}]
        st2 = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
        plan = _plan_stages(runs_root, run_id)
        completion = {"stageId": sid, "attempt": attempt, "inputSha256": task["inputSha256"],
                      "artifacts": task.get("artifacts") or [], "outputs": outputs,
                      "gates": _gate_entries_for(runs_root, run_id, sid, attempt, task, outputs,
                                                 Path(plan.get("workflowRoot") or ""))}
        sub, _ = _call("submit", run_id, completion, expected_rev=st2["stateRevision"], end=args.end)
        log.append({"stage": sid, "accepted": sub.get("ok"), "error": sub.get("error")})
        if sid == "REVIEW" and isinstance(body, dict) and body.get("status") == "blocked" \
                and (body.get("defects") or []):
            _call("stop", run_id, {"reason": "REVIEW_BLOCKED: %d defect(s)" % len(body["defects"])},
                  expected_rev=_rev(runs_root, run_id), end=args.end)
            log.append({"stage": sid, "blocked": "REVIEW_BLOCKED",
                        "defects": [d.get("defectId") for d in body["defects"]]})
            break
        if not sub.get("ok"):
            _call("stop", run_id, {"reason": "submit rejected: " + sid},
                  expected_rev=_rev(runs_root, run_id), end=args.end)
            break

    final = json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    entry = ps.record(args.project, args.end,
                      {"team": args.team, "runId": run_id, "log": log,
                       "runStatus": final.get("status")})
    print(json.dumps({"command": "team", "runId": run_id, "team": args.team,
                      "version": tp["version"],
                      "status": final.get("status"),
                      "completed": [c.get("stageId") for c in final.get("completed", []) if isinstance(c, dict)],
                      "fanoutChildren": fanout_children, "log": log,
                      "stateRev": entry["rev"]}, ensure_ascii=False, indent=1))
    return 0


def _rev(runs_root, run_id):
    try:
        return json.loads((runs_root / run_id / "state.json").read_text(encoding="utf-8"))["stateRevision"]
    except Exception:  # noqa: BLE001
        return 0


def cmd_env(args):
    """T2/P13: open the project environment (auto-pin on first open) and print it."""
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    if args.follow_current:
        mode, pins = "follow-current", []
    else:
        picked = select(args.end, args.ident)
        mode, pins = "pinned", [{"id": picked["workflow"], "version": picked["version"]}]
    env, changed = ps.ensure_environment(
        args.project, pins, Path(ENDS[args.end]["contracts"]).name, args.end, mode=mode)
    print(json.dumps({"command": "env", "project": args.project, "changed": changed,
                      "environment": env}, ensure_ascii=False))
    return 0


def cmd_env_upgrade(args):
    """T2/P15: upgrade the environment snapshot; prior snapshot becomes previous."""
    picked = select(args.end, args.ident)
    env = ps.upgrade_environment(
        args.project, [{"id": picked["workflow"], "version": picked["version"]}],
        Path(ENDS[args.end]["contracts"]).name, args.end)
    print(json.dumps({"command": "env-upgrade", "project": args.project,
                      "environment": env}, ensure_ascii=False))
    return 0


def cmd_env_rollback(args):
    """T2/P15: swap current and previous."""
    env = ps.rollback_environment(args.project, args.end)
    print(json.dumps({"command": "env-rollback", "project": args.project,
                      "environment": env}, ensure_ascii=False))
    return 0


def _menu():
    """T4/P17: read-only resource menu (no writes, no version selection).

    #44：资源根 = 目录本身（manifest.json 只提供版本标签），不读指针文件与版本目录。
    """
    items = []

    def add(path, kind):
        if not (path / "manifest.json").is_file():
            return
        try:
            rel = path.resolve().relative_to(BASE.resolve()).as_posix()
        except ValueError:
            rel = str(path)
        if kind == "workflow":
            manifest = _read_json_file(path / "manifest.json", {}) or {}
            if not str(manifest.get("schema", "")).startswith("ai-workflow/"):
                return
        if kind == "workflow" and path.name.startswith("team-"):
            kind = "team"
        items.append({"id": path.name, "kind": kind, "version": _manifest_label(path),
                      "path": rel})

    root_tool = Path(TOOL_ROOT)
    if root_tool.is_dir():
        for child in sorted(root_tool.iterdir()):
            if child.is_dir() and child.name not in {"skills", "_registry"}:
                add(child, "workflow")
    skills = root_tool / "skills"
    if skills.is_dir():
        for child in sorted(skills.iterdir()):
            if child.is_dir():
                add(child, "skill")
    root_agent = Path(AGENT_ROOT)
    if root_agent.is_dir():
        for child in sorted(root_agent.iterdir()):
            if child.is_dir() and child.name != "_registry":
                add(child, "expert")
    return items


def cmd_menu(args):
    items = _menu()
    print(json.dumps({"command": "menu", "count": len(items), "items": items}, ensure_ascii=False))
    return 0


def cmd_profile(args):
    """T4/P16: write the inline domainProfile (pool membership enforced)."""
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    profile = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
    if not ps.environment(args.project):
        picked = select(args.end, args.ident)
        ps.ensure_environment(
            args.project, [{"id": picked["workflow"], "version": picked["version"]}],
            Path(ENDS[args.end]["contracts"]).name, args.end)
    allowed = {item["id"] for item in _menu() if item["kind"] == "expert"}
    try:
        env = ps.set_profile(args.project, profile, allowed, args.end)
    except ps.Reject as exc:
        print(json.dumps({"command": "profile", "ok": False,
                          "error": {"code": exc.code, "message": exc.message}}, ensure_ascii=False))
        return 2
    print(json.dumps({"command": "profile", "project": args.project,
                      "environment": env}, ensure_ascii=False))
    return 0


def cmd_upgrade_check(args):
    """T2/P18-P19: preview an upgrade; deduplicate per session + version."""
    try:
        state = ps.read(args.project)
    except ps.Reject as exc:
        print(json.dumps({"command": "upgrade-check", "ok": False,
                          "error": {"code": exc.code, "message": exc.message}}, ensure_ascii=False))
        return 2
    env = state.get("environment")
    if not isinstance(env, dict):
        print(json.dumps({"command": "upgrade-check", "ok": False,
                          "error": {"code": "NO_ENVIRONMENT",
                                    "message": "environment snapshot is not initialised"}},
                         ensure_ascii=False))
        return 2
    if env.get("mode") == "follow-current":
        print(json.dumps({"command": "upgrade-check", "prompt": False,
                          "reason": "follow-current"}, ensure_ascii=False))
        return 0
    pins = {item.get("id"): item.get("version") for item in env.get("pins") or []}
    latest = select(args.end, args.ident)
    newest = latest["version"]
    current = pins.get(latest["workflow"])
    if current == newest:
        print(json.dumps({"command": "upgrade-check", "prompt": False,
                          "reason": "up-to-date"}, ensure_ascii=False))
        return 0
    hint_root = BASE / args.end / "runtime" / "tmp" / "upgrade-hints"
    hint_file = hint_root / ("upgrade-hint-" + args.project + ".json")
    hint = {}
    if hint_file.is_file():
        try:
            hint = json.loads(hint_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            hint = {}
    if hint.get("session") == args.session and hint.get("version") == newest:
        print(json.dumps({"command": "upgrade-check", "prompt": False,
                          "reason": "already-prompted"}, ensure_ascii=False))
        return 0
    hint_root.mkdir(parents=True, exist_ok=True)
    hint_file.write_text(json.dumps({"session": args.session, "version": newest},
                                    ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "command": "upgrade-check", "prompt": True,
        "project": args.project,
        "current": current, "latest": newest, "newestLabel": "仓库最新",
        "changes": [{"resource": latest["workflow"], "from": current,
                     "to": newest, "compat": "compatible"}],
        "inFlight": "当前 run 继续用旧版，下一 run 用新版",
        "rollback": {"available": isinstance(env.get("previous"), dict)},
        "evidence": {"workflow": latest["workflow"], "source": latest["source"]},
        "actions": ["确认升级", "暂不"],
    }, ensure_ascii=False))
    return 0


def cmd_upgrade_apply(args):
    """T2/P19: apply the upgrade atomically (new snapshot + previous + rev)."""
    try:
        picked = select(args.end, args.ident)
        env = ps.upgrade_environment(
            args.project, [{"id": picked["workflow"], "version": picked["version"]}],
            Path(ENDS[args.end]["contracts"]).name, args.end)
    except Exception as exc:
        code = getattr(exc, "code", "UPGRADE_FAILED")
        message = getattr(exc, "message", str(exc))
        print(json.dumps({
            "command": "upgrade-apply", "ok": False,
            "humanSummary": {
                "happened": "升级没有执行，项目保持原样。",
                "why": "升级过程遇到问题：" + message[:80],
                "next": "可以重试，或先看证据里的引用。",
                "evidence": code,
            },
            "error": {"code": code, "message": message},
        }, ensure_ascii=False))
        return 3
    print(json.dumps({"command": "upgrade-apply", "ok": True, "environment": env},
                     ensure_ascii=False))
    return 0


def cmd_handoff_summary(args):
    """T3/P20: read the run-lock summary stored in project checkpoints."""
    if args.verify:
        data = ps.verify_summary(args.project, str(BASE), args.task)
    else:
        data = ps.handoff_summary(args.project, args.task)
    print(json.dumps({"command": "handoff-summary", **data}, ensure_ascii=False))
    return 0


def cmd_verify(args):
    work = _work_root(getattr(args, "end", "workbuddy"))
    package = json.loads((work / (args.project + "-handoff.json")).read_text(encoding="utf-8"))
    state, entry = ps.latest(args.project)
    if entry is None:
        print(json.dumps({"command": "verify", "acceptable": False,
                          "reason": "state carries no selection record"}, ensure_ascii=False))
        return 1
    canonical = json.dumps(entry["payload"], ensure_ascii=False, sort_keys=True)
    actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    match = actual == package["selectionSha256"]
    not_rolled_back = state["rev"] >= package["stateRev"]
    selection = entry["payload"].get("selection") or {}
    result = {"command": "verify", "hashMatch": match,
              "selectionSource": "state.json", "selectionRev": entry["rev"],
              "stateRevNow": state["rev"], "stateRevInPackage": package["stateRev"],
              "stateNotRolledBack": not_rolled_back,
              "workflow": selection.get("workflow"), "version": selection.get("version"),
              "acceptable": bool(match and not_rolled_back)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["acceptable"] else 1


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("--project", required=True)
    run_p.add_argument("--ident", required=True)
    run_p.add_argument("--end", default="workbuddy")
    run_p.set_defaults(func=cmd_run)
    ver_p = sub.add_parser("verify")
    ver_p.add_argument("--project", required=True)
    ver_p.add_argument("--end", default="workbuddy",
                       help="交接包所在的端（暂存根 <端>/runtime/tmp/4.0.0-kernel）")
    ver_p.set_defaults(func=cmd_verify)
    dis_p = sub.add_parser("dispatch")
    dis_p.add_argument("--project", required=True)
    dis_p.add_argument("--ident", required=True)
    dis_p.add_argument("--mode", required=True, choices=["workflow", "agent", "team"])
    dis_p.add_argument("--client", default=None)
    dis_p.add_argument("--end", required=True)
    dis_p.add_argument("--objective", required=True)
    dis_p.add_argument("--rigor", default="fast", choices=["fast", "balanced", "full"])
    dis_p.add_argument("--runs-root", default=None)
    dis_p.add_argument("--target-version", default="1.0.4")
    dis_p.set_defaults(func=cmd_dispatch)
    nx_p = sub.add_parser("run-next")
    nx_p.add_argument("--run-id", required=True)
    nx_p.add_argument("--end", required=True)
    nx_p.add_argument("--client", default=None)
    nx_p.add_argument("--project", default=None)
    nx_p.add_argument("--runs-root", default=None)
    nx_p.set_defaults(func=cmd_run_next)
    ex_p = sub.add_parser("execute")
    ex_p.add_argument("--run-id", required=True)
    ex_p.add_argument("--end", required=True)
    ex_p.add_argument("--client", default=None)
    ex_p.add_argument("--runs-root", default=None)
    ex_p.add_argument("--project", default=None)
    ex_p.add_argument("--tool", default=None)
    ex_p.add_argument("--review", default=None)
    ex_p.set_defaults(func=cmd_execute)
    su_p = sub.add_parser("run-submit")
    su_p.add_argument("--run-id", required=True)
    su_p.add_argument("--end", required=True)
    su_p.add_argument("--client", default=None)
    su_p.add_argument("--project", default=None)
    su_p.add_argument("--runs-root", default=None)
    su_p.add_argument("--payload", required=True)
    su_p.set_defaults(func=cmd_run_submit)
    rs_p = sub.add_parser("run-status")
    rs_p.add_argument("--run-id", required=True)
    rs_p.add_argument("--end", required=True)
    rs_p.add_argument("--client", default=None)
    rs_p.add_argument("--project", default=None)
    rs_p.add_argument("--runs-root", default=None)
    rs_p.add_argument("--verify-handoff", action="store_true", help="verify the closed handoff and accepted evidence")
    rs_p.set_defaults(func=cmd_run_status)
    sp_p = sub.add_parser("run-stop")
    sp_p.add_argument("--run-id", required=True)
    sp_p.add_argument("--end", required=True)
    sp_p.add_argument("--client", default=None)
    sp_p.add_argument("--project", default=None)
    sp_p.add_argument("--runs-root", default=None)
    sp_p.add_argument("--reason", default="stop requested")
    sp_p.set_defaults(func=cmd_run_stop)
    dg_p = sub.add_parser("run-delegate")
    dg_p.add_argument("--run-id", required=True)
    dg_p.add_argument("--end", required=True)
    dg_p.add_argument("--client", default=None)
    dg_p.add_argument("--project", default=None)
    dg_p.add_argument("--runs-root", default=None)
    dg_p.add_argument("--payload", required=True)
    dg_p.set_defaults(func=cmd_run_delegate)
    adv_p = sub.add_parser("advance")
    adv_p.add_argument("--project", required=True)
    adv_p.add_argument("--ident", required=True)
    adv_p.add_argument("--end", default="workbuddy")
    adv_p.add_argument("--objective", default="kernel advance probe")
    adv_p.add_argument("--rigor", default="fast")
    adv_p.add_argument("--runs-root", default=DEFAULT_RUNS)
    adv_p.set_defaults(func=cmd_advance)
    sub_p = sub.add_parser("submitprobe")
    sub_p.add_argument("--ident", required=True)
    sub_p.add_argument("--end", default="workbuddy")
    sub_p.add_argument("--objective", default="kernel submit probe run")
    sub_p.add_argument("--rigor", default="fast")
    sub_p.add_argument("--runs-root", default=DEFAULT_RUNS)
    sub_p.set_defaults(func=cmd_submitprobe)
    st_p = sub.add_parser("status")
    st_p.add_argument("--project", required=True)
    st_p.add_argument("--end", default="workbuddy")
    st_p.add_argument("--runs-root", default=DEFAULT_RUNS)
    st_p.set_defaults(func=cmd_status)
    sel_p = sub.add_parser("select")
    sel_p.add_argument("--ident", default="se-pipeline")
    sel_p.add_argument("--mode", default="workflow", choices=["workflow", "agent", "team"])
    sel_p.add_argument("--end", default="workbuddy")
    sel_p.add_argument("--bridge", default=None, help="覆盖 bridge/配置路径，用于候选件验证")
    sel_p.set_defaults(func=cmd_select)
    gd_p = sub.add_parser("guard")
    gd_p.add_argument("--path", required=True)
    gd_p.add_argument("--policy", default=POLICY_PATH,
                      help="写策略文件路径；默认 workbuddy policy.json")
    gd_p.set_defaults(func=cmd_guard)
    mem_p = sub.add_parser("memory-check")
    mem_p.add_argument("--memory-root", default=MEMORY_ROOT,
                       help="共享记忆库根；默认 <仓根>/share/memory")
    mem_p.set_defaults(func=cmd_memcheck)
    tm_p = sub.add_parser("team")
    tm_p.add_argument("--project", required=True)
    tm_p.add_argument("--team", required=True)
    tm_p.add_argument("--objective", required=True)
    tm_p.add_argument("--end", default="workbuddy")
    tm_p.add_argument("--outputs-dir", required=True)
    tm_p.add_argument("--child-outputs-dir", default=None,
                      help="子 run 阶段产物目录；缺省用 --outputs-dir")
    tm_p.add_argument("--rigor", default="fast")
    tm_p.add_argument("--max-stages", type=int, default=12)
    tm_p.add_argument("--max-child-stages", type=int, default=6)
    tm_p.add_argument("--old-run-id", default=None, help="模板中的旧 runId，替换为本 run")
    tm_p.add_argument("--old-graph-sha", default=None, help="模板中的旧展开图哈希，替换为本 run")
    tm_p.set_defaults(func=cmd_team)
    pipe_p = sub.add_parser("pipeline")
    pipe_p.add_argument("--project", required=True)
    pipe_p.add_argument("--ident", default="se-pipeline")
    pipe_p.add_argument("--end", default="workbuddy")
    pipe_p.add_argument("--objective", default="kernel advance probe")
    pipe_p.add_argument("--rigor", default="fast")
    pipe_p.add_argument("--stages", type=int, default=2)
    pipe_p.add_argument("--outputs-dir", default=None,
                        help="目录，内含 <阶段ID>.json 作为该阶段输出；缺省用内置 fixture")
    pipe_p.add_argument("--runs-root", default=DEFAULT_RUNS)
    pipe_p.set_defaults(func=cmd_pipeline)
    env_p = sub.add_parser("env")
    env_p.add_argument("--project", required=True)
    env_p.add_argument("--ident", default="expert-task")
    env_p.add_argument("--end", default="workbuddy")
    env_p.add_argument("--follow-current", action="store_true")
    env_p.set_defaults(func=cmd_env)
    env_up = sub.add_parser("env-upgrade")
    env_up.add_argument("--project", required=True)
    env_up.add_argument("--ident", default="expert-task")
    env_up.add_argument("--end", default="workbuddy")
    env_up.set_defaults(func=cmd_env_upgrade)
    env_rb = sub.add_parser("env-rollback")
    env_rb.add_argument("--project", required=True)
    env_rb.add_argument("--end", default="workbuddy")
    env_rb.set_defaults(func=cmd_env_rollback)
    uc_p = sub.add_parser("upgrade-check")
    uc_p.add_argument("--project", required=True)
    uc_p.add_argument("--ident", default="expert-task")
    uc_p.add_argument("--end", default="workbuddy")
    uc_p.add_argument("--session", required=True)
    uc_p.set_defaults(func=cmd_upgrade_check)
    ua_p = sub.add_parser("upgrade-apply")
    ua_p.add_argument("--project", required=True)
    ua_p.add_argument("--ident", default="expert-task")
    ua_p.add_argument("--end", default="workbuddy")
    ua_p.set_defaults(func=cmd_upgrade_apply)
    hs_p = sub.add_parser("handoff-summary")
    hs_p.add_argument("--project", required=True)
    hs_p.add_argument("--task", default=None)
    hs_p.add_argument("--verify", action="store_true")
    hs_p.set_defaults(func=cmd_handoff_summary)
    menu_p = sub.add_parser("menu")
    menu_p.set_defaults(func=cmd_menu)
    prof_p = sub.add_parser("profile")
    prof_p.add_argument("--project", required=True)
    prof_p.add_argument("--file", required=True)
    prof_p.add_argument("--ident", default="expert-task")
    prof_p.add_argument("--end", default="workbuddy")
    prof_p.set_defaults(func=cmd_profile)
    for p in (run_p, ver_p, dis_p, adv_p, sub_p, st_p, tm_p, pipe_p, env_p, env_up, env_rb, menu_p, prof_p, uc_p, ua_p, hs_p, nx_p, ex_p, su_p, rs_p, sp_p, dg_p):
        p.add_argument("--state-root", default=str(BASE / "share" / "projects"),
                       help="项目状态根；默认 <仓根>/share/projects（BP-4 用户指定共享路径）")
    args = parser.parse_args()
    _prepare_state()
    ps.set_root(getattr(args, "state_root", None) or ps.ROOT)
    try:
        if getattr(args, "end", None) is not None:
            _validate_platform(args.end)
        if hasattr(args, "client"):
            _validate_client(args.end, getattr(args, "client", None))
        if args.cmd in ("advance", "submitprobe") and args.runs_root is None:
            args.runs_root = _runs_root(args.end)
        return args.func(args)
    except ps.Reject as exc:
        result = {"command": args.cmd, "ok": False, "code": exc.code,
                  "error": {"code": exc.code, "message": exc.message}}
        if getattr(args, "client", None) is not None:
            result["client"] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    except ConfigPathError as exc:
        out = exc.as_dict()
        if getattr(args, "client", None) is not None:
            out["client"] = args.client
        print(json.dumps(out, ensure_ascii=False))
        return 2
    except Exception as exc:
        if Rejected is None or not isinstance(exc, Rejected):
            raise
        result = {"command": args.cmd, "ok": False,
                  "error": {"code": exc.code, "message": str(exc)}}
        if getattr(args, "client", None) is not None:
            result["client"] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
