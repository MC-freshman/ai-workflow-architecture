"""P6 候选：项目状态与检查点（单进程提交事务 + 拒绝路径）。

用法：
  init <pid> <actor>
  checkpoint <pid> <runId> <runLockPath> <actor>
  read <pid> [expectedLockSha]
  commit <pid> <expectedRev> <actor> [unknownSideEffect]
"""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6


class Reject(Exception):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code
        self.message = message


def _resolve_root(start=None):
    """#41 根推导：AI_ROOT 若设用它且必须有效；否则从当前文件向上（本层 + 最多 6 层）找同时含
    tool/、agent/、software/ 的目录作为仓根；找不到抛结构化错误，禁止回退固定盘符根。"""
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            return resolved
        raise Reject("ROOT_UNRESOLVED",
                     "AI_ROOT does not contain tool/, agent/ and software/: " + str(candidate))
    current = Path(start) if start is not None else Path(__file__).resolve().parent
    searched = []
    for _ in range(ROOT_MAX_UP + 1):
        searched.append(current)
        if all((current / marker).is_dir() for marker in ROOT_MARKERS):
            return current
        if current.parent == current:
            break
        current = current.parent
    raise Reject("ROOT_UNRESOLVED",
                 "cannot locate repo root (need tool/, agent/ and software/ within %d levels); "
                 "set AI_ROOT; searched: %s"
                 % (ROOT_MAX_UP, ", ".join(str(path) for path in searched)))


_REPO_ROOT = _resolve_root()
ROOT = _REPO_ROOT / "share" / "projects"
CLIENT_MAP_REL = "config/client-map.json"
_DISPATCH_VALUES = ("runnable", "delegated", "cli", "control-only")
_STATUS_VALUES = ("active", "unverified")
_CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_CLIENT_MAP_CACHE = None
_CLIENT_MAP_ERROR = None


def _validate_client_map(doc):
    if not isinstance(doc, dict):
        return "root must be a JSON object"
    if set(doc) != {"schema", "platforms", "clients"}:
        return "unknown or missing top-level field: " + ",".join(sorted(doc))
    if doc.get("schema") != "ai-client-map/v1":
        return "schema must be ai-client-map/v1"
    platforms = doc.get("platforms")
    if not isinstance(platforms, list) or not platforms:
        return "platforms must be a non-empty array"
    if any(not isinstance(item, str) or not _CLIENT_ID_RE.fullmatch(item) for item in platforms):
        return "platforms contains an invalid id"
    if len(set(platforms)) != len(platforms):
        return "platforms contains a duplicate"
    clients = doc.get("clients")
    if not isinstance(clients, list) or not clients:
        return "clients must be a non-empty array"
    allowed = {"client", "platform", "dispatch", "status", "displayName"}
    seen = set()
    for index, row in enumerate(clients):
        if not isinstance(row, dict):
            return "clients[%d] must be an object" % index
        if set(row) - allowed:
            return "clients[%d] has unknown field: %s" % (
                index, ",".join(sorted(set(row) - allowed)))
        for key in ("client", "platform", "dispatch", "status"):
            if not isinstance(row.get(key), str) or not row[key]:
                return "clients[%d].%s must be a non-empty string" % (index, key)
        if "displayName" in row and (not isinstance(row["displayName"], str) or not row["displayName"]):
            return "clients[%d].displayName must be a non-empty string" % index
        name = row["client"]
        if not _CLIENT_ID_RE.fullmatch(name):
            return "clients[%d].client has an invalid id" % index
        if name in seen:
            return "duplicate client " + name
        seen.add(name)
        if row["platform"] not in platforms:
            return "client %s references unknown platform %s" % (name, row["platform"])
        if row["dispatch"] not in _DISPATCH_VALUES:
            return "client %s has invalid dispatch %s" % (name, row["dispatch"])
        if row["status"] not in _STATUS_VALUES:
            return "client %s has invalid status %s" % (name, row["status"])
        if row["dispatch"] == "runnable" and row["platform"] != name:
            return "runnable client %s must use platform %s" % (name, name)
        if row["dispatch"] == "delegated" and row["platform"] == name:
            return "delegated client %s must use another platform" % name
    return None


def client_map():
    """读取唯一映射源 <仓根>/config/client-map.json；缺失/违规一律 CLIENT_MAP_INVALID。"""
    global _CLIENT_MAP_CACHE, _CLIENT_MAP_ERROR
    if _CLIENT_MAP_CACHE is not None:
        return _CLIENT_MAP_CACHE
    if _CLIENT_MAP_ERROR:
        raise Reject("CLIENT_MAP_INVALID", _CLIENT_MAP_ERROR)
    path = _REPO_ROOT / CLIENT_MAP_REL
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ": missing or unreadable: " + str(exc)
        raise Reject("CLIENT_MAP_INVALID", _CLIENT_MAP_ERROR)
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ": invalid JSON: " + str(exc)
        raise Reject("CLIENT_MAP_INVALID", _CLIENT_MAP_ERROR)
    problem = _validate_client_map(doc)
    if problem:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ": " + problem
        raise Reject("CLIENT_MAP_INVALID", _CLIENT_MAP_ERROR)
    _CLIENT_MAP_CACHE = doc
    return doc


def _legal_ends():
    return frozenset(client_map()["platforms"])


try:
    LEGAL_ENDS = set(_legal_ends())
except Reject:
    LEGAL_ENDS = set()


def _run_anchor_pattern():
    escaped = "|".join(re.escape(item) for item in sorted(_legal_ends()))
    return re.compile(r'(?:^|/)((?:(?:' + escaped +
                      r')/runtime/runs|architecture-manager/runtime/runs)/.+)$')


def set_root(path):
    """P-project-state P2：状态根可配置，默认 <仓根>/share/projects（BP-4 用户指定共享路径）。"""
    global ROOT
    ROOT = Path(path)


def _checkpoint_source(lock):
    """新 checkpoint 只写仓根相对路径；历史绝对路径在读取侧归一。"""
    try:
        return Path(lock).resolve().relative_to(_REPO_ROOT.resolve()).as_posix()
    except (OSError, ValueError) as exc:
        raise Reject("MISSING_INPUT", "checkpoint lock must be inside the workspace") from exc


def _resolve_source(source, actor=None):
    """把 checkpoint.source 归一到当前仓根：相对路径按当前根解析；旧绝对路径存在则按原位置；
    失效且带合法运行目录锚点时映射当前根，目标存在才采用，否则保留原值交由 handoff 报错。"""
    if not isinstance(source, str) or not source:
        raise Reject("MISSING_EXECUTOR", "checkpoint source missing")
    path = Path(source)
    parts = source.replace("\\", "/").split("/")
    ends = _legal_ends()
    if ".." in parts or (actor and any(p in ends and p != actor and
                                       parts[i + 1] == "runtime" for i, p in enumerate(parts[:-1]))):
        raise Reject("MISSING_EXECUTOR", "checkpoint outside the selected platform")
    if not path.is_absolute():
        candidate = (_REPO_ROOT / source).resolve()
        try:
            candidate.relative_to(_REPO_ROOT.resolve())
        except ValueError as exc:
            raise Reject("MISSING_EXECUTOR", "checkpoint outside the workspace") from exc
        if candidate != _REPO_ROOT / path:
            raise Reject("MISSING_EXECUTOR", "checkpoint source must not redirect")
        return candidate
    if path.is_file():
        return path
    match = _run_anchor_pattern().search(source.replace("\\", "/"))
    if match:
        candidate = (_REPO_ROOT / match.group(1)).resolve()
        try:
            candidate.relative_to(_REPO_ROOT.resolve())
        except ValueError:
            return path
        if candidate.is_file():
            return candidate
    return path

PID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _validate_pid(pid):
    """D-188：项目 id 必须是单一路径段，且解析后仍在状态根内。"""
    if not isinstance(pid, str) or pid in (".", "..") or not PID_RE.fullmatch(pid):
        raise Reject("INVALID_PROJECT_ID",
                     "project id is not a safe single path segment: " + repr(pid))
    base = ROOT.resolve()
    target = (ROOT / pid).resolve()
    if target != base and base not in target.parents:
        raise Reject("INVALID_PROJECT_ID", "project path escapes state root: " + repr(pid))
    return pid


def _check_actor(state, actor):
    """P-project-state P2：owner 单端 → 自助名册。

    名册外合法端首次写入自动加入并记 roster 事件；非法端名拒 ROSTER_INVALID。
    旧状态文件无 owners 字段时由 owner 单值派生，向后兼容。
    加入随本次成功写入一并落盘（拒绝路径不落名册变更）。
    """
    if actor not in _legal_ends():
        raise Reject("ROSTER_INVALID", "actor " + str(actor) + " is not a registered end")
    owners = state.get("owners")
    if not isinstance(owners, list) or not owners:
        owners = [state["owner"]] if "owner" in state else []
    if actor not in owners:
        owners.append(actor)
        state.setdefault("roster", []).append({
            "actor": actor,
            "joinedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "rev": state["rev"]})
    state["owners"] = owners


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_write(path, body):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body.encode("utf-8"))
    os.replace(tmp, path)


def state_path(pid):
    _validate_pid(pid)
    return ROOT / pid / "state.json"


def load(pid):
    path = state_path(pid)
    if not path.is_file():
        raise Reject("UNKNOWN_PROJECT", "no state for project " + pid)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Reject("INVALID_STATE", "state for project %s is not valid JSON: %s" % (pid, exc))
    if not isinstance(state, dict):
        raise Reject("INVALID_STATE", "state for project %s is not a JSON object" % pid)
    return state


def save(pid, state):
    atomic_write(state_path(pid), json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))


def init(pid, actor):
    if actor not in _legal_ends():
        raise Reject("ROSTER_INVALID", "actor " + str(actor) + " is not a registered end")
    if state_path(pid).is_file():
        raise Reject("PROJECT_EXISTS", "project " + pid + " already initialised")
    (ROOT / pid).mkdir(parents=True, exist_ok=True)
    state = {"schema": "project-state/v0.1", "projectId": pid, "rev": 0, "owner": actor,
             "owners": [actor], "roster": [],
             "status": "active", "checkpoints": []}
    save(pid, state)
    return state


def collect_artifacts(lock_path, limit=40):
    """从 run 目录收集产物摘要：evidence 下的输出与门禁证据。"""
    run_dir = Path(lock_path).parent
    evidence = run_dir / "evidence"
    items = []
    if evidence.is_dir():
        for path in sorted(evidence.rglob("*.json")):
            rel = path.relative_to(run_dir).as_posix()
            items.append({"path": rel, "sha256": sha256_file(path), "size": path.stat().st_size})
            if len(items) >= limit:
                break
    return items


def _split_ref(ref):
    """run-lock 的 selection / 资源行身份统一为 `kind:id`（#44）。"""
    kind, _, ident = str(ref or "").partition(":")
    return kind, ident


def _run_lock_summary(body, lock_sha):
    """#44 最小锁行：`{kind, id, sha256}`；摘要只留 `ref=kind:id` 与 `sha256`。"""
    resources = []
    for item in body.get("resources") or []:
        kind, ident = item.get("kind"), item.get("id")
        ref = "%s:%s" % (kind, ident) if kind and ident else item.get("key")
        resources.append({"ref": ref,
                          "sha256": item.get("sha256") or item.get("contentManifestSha256")})
    return {"lockSha": lock_sha, "resources": resources}


def _resource_root(kind, ident, base):
    """按 kind/id 在 base（仓根）下重建资源根；环境类行无法重建时返回 None。

    #44 扁平模型：skill=tool/skills/<id>、pack=tool/packs/<id>、
    workflow/tool/runner/contracts=tool/<id>、agent=agent/<id>、software=software/<id>。
    library / interpreter / environment 等环境类行没有 base 相对根，只能记 unverified。
    """
    if not kind or not ident:
        return None
    base = Path(base)
    tool = base / "tool"
    if kind == "skill":
        return tool / "skills" / ident
    if kind == "pack":
        return tool / "packs" / ident
    if kind in ("workflow", "tool", "runner", "contracts"):
        return tool / ident
    if kind == "agent":
        return base / "agent" / ident
    if kind == "software":
        return base / "software" / ident
    return None


def _pending_handoff(state, run_id):
    for item in state.get("handoffs") or []:
        if not isinstance(item, dict) or not item.get("remaining"):
            continue
        if item.get("from") == run_id or item.get("to") == run_id:
            return True
    return False


def checkpoint(pid, run_id, run_lock, actor, base=None):
    state = load(pid)
    _check_actor(state, actor)
    lock = Path(run_lock)
    source = _checkpoint_source(lock)
    _resolve_source(source, actor)
    if not lock.is_file():
        raise Reject("MISSING_INPUT", "run lock not found: " + str(lock))
    lock_sha = sha256_file(lock)
    body = json.loads(lock.read_text(encoding="utf-8"))
    base = Path(base) if base else _REPO_ROOT
    stages, run_status, state_sha = [], None, None
    state_file = lock.parent / "state.json"
    if state_file.is_file():
        run_state = json.loads(state_file.read_text(encoding="utf-8"))
        stages = [c.get("stageId") for c in run_state.get("completed", []) if isinstance(c, dict)]
        run_status = run_state.get("status")
        state_sha = sha256_file(state_file)
    keep = [c for c in state.get("checkpoints") or [] if c.get("taskId") != run_id]
    if run_status in {"succeeded", "failed", "stopped"} and not _pending_handoff(state, run_id):
        state["checkpoints"] = keep
        state["rev"] = int(state.get("rev", 0)) + 1
        save(pid, state)
        return {"taskId": run_id, "dropped": True, "reason": "terminal-no-pending-handoff"}
    cp = {
        "rev": int(state.get("rev", 0)) + 1,
        "taskId": run_id,
        "lockSha256": lock_sha,
        "source": source,
        "stages": stages,
        "runStatus": run_status,
        "stateSha256": state_sha,
        "artifacts": collect_artifacts(lock),
        "runLockSummary": _run_lock_summary(body, lock_sha),
    }
    if keep and keep[-1].get("lockSha256") == lock_sha and keep[-1].get("stateSha256") == state_sha:
        state["checkpoints"] = keep
        save(pid, state)
        return keep[-1]
    state["rev"] = cp["rev"]
    state["checkpoints"] = keep + [cp]
    save(pid, state)
    return cp


def handoff_summary(pid, task=None):
    state = load(pid)
    items = []
    for cp in state.get("checkpoints") or []:
        if task is not None and cp.get("taskId") != task:
            continue
        items.append({"taskId": cp.get("taskId"), "runStatus": cp.get("runStatus"),
                      "runLockSummary": cp.get("runLockSummary")})
    return {"project": pid, "rev": state.get("rev"), "items": items}


def verify_summary(pid, base=None, task=None):
    """按 kind/id 在 base（仓根）下重建资源根，比较其 SHA256SUMS 哈希。

    环境类行（library / interpreter / environment 等）无法在 base 下重建资源根，
    只记 unverified；不允许把它们当成通过。
    """
    data = handoff_summary(pid, task)
    base = Path(base) if base else _REPO_ROOT
    for item in data["items"]:
        summary = item.get("runLockSummary") or {}
        results = []
        for res in summary.get("resources") or []:
            ref = res.get("ref") or res.get("key")
            kind, ident = _split_ref(ref)
            expected = res.get("sha256") or res.get("contentManifestSha256")
            root = _resource_root(kind, ident, base)
            actual, status = None, "unverified"
            if root is not None:
                sums = root / "SHA256SUMS"
                actual = sha256_file(sums) if sums.is_file() else None
                status = "match" if actual is not None and actual == expected else "mismatch"
            results.append({"ref": ref, "kind": kind, "id": ident,
                            "expected": expected, "actual": actual,
                            "match": status == "match", "status": status})
        item["verify"] = {"allMatch": all(r["match"] for r in results),
                          "unverified": any(r["status"] == "unverified" for r in results),
                          "mismatched": any(r["status"] == "mismatch" for r in results),
                          "resources": results}
    return data


def read(pid, expected=None):
    state = load(pid)
    if expected:
        last = (state["checkpoints"] or [{}])[-1]
        if last.get("lockSha256") != expected:
            raise Reject("INTEGRITY_MISMATCH", "checkpoint hash differs from expected")
    return state


def commit(pid, expected_rev, actor, unknown=False):
    _validate_pid(pid)
    lock = ROOT / pid / "commit.lock"
    if not _acquire(lock):
        raise Reject("LOCK_BUSY", "another writer holds the project lock")
    try:
        state = load(pid)
        _check_actor(state, actor)
        if state["rev"] != expected_rev:
            raise Reject("STALE_REVISION", "state rev %d, caller expected %d" % (state["rev"], expected_rev))
        if unknown:
            state["status"] = "unknown-side-effect"
            save(pid, state)
            raise Reject("UNKNOWN_SIDE_EFFECT", "business action not replayed; manual confirmation required")
        state["rev"] += 1
        save(pid, state)
        return {"rev": state["rev"]}
    finally:
        _release(lock)


def _acquire(lock, tries=80, delay=0.02):
    """独占锁：O_CREAT|O_EXCL 建锁文件，失败重试，超时报 LOCK_BUSY。"""
    for _ in range(tries):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return True
        except FileExistsError:
            time.sleep(delay)
    return False


def _release(lock):
    try:
        os.unlink(str(lock))
    except FileNotFoundError:
        pass


def record(pid, actor, payload, expected_rev=None, keep=20):
    """把任意事实（如选版结果）原子写入项目状态，并推进修订。"""
    _validate_pid(pid)
    lock = ROOT / pid / "commit.lock"
    if not _acquire(lock):
        raise Reject("LOCK_BUSY", "another writer holds the project lock")
    try:
        state = load(pid)
        _check_actor(state, actor)
        if expected_rev is not None and state["rev"] != expected_rev:
            raise Reject("STALE_REVISION", "state rev %d, caller expected %d" % (state["rev"], expected_rev))
        state["rev"] += 1
        entry = {"rev": state["rev"], "payload": payload}
        state.setdefault("records", []).append(entry)
        if len(state["records"]) > keep:
            overflow = state["records"][:-keep]
            arch = state.setdefault("recordsArchive", [])
            arch.extend(overflow)
            state["recordsArchiveCount"] = len(arch)
            state["records"] = state["records"][-keep:]
        save(pid, state)
        return entry
    finally:
        _release(lock)


ENVIRONMENT_SCHEMA = "environmentSnapshot/v1"


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _mutate(pid, actor, fn):
    _validate_pid(pid)
    lock = ROOT / pid / "commit.lock"
    if not _acquire(lock):
        raise Reject("LOCK_BUSY", "another writer holds the project lock")
    try:
        state = load(pid)
        _check_actor(state, actor)
        result = fn(state)
        save(pid, state)
        return result
    finally:
        _release(lock)


def environment(pid):
    """T2: the project environment section (environmentSnapshot/v1) or None."""
    return load(pid).get("environment")


def ensure_environment(pid, pins, contract, actor, mode="pinned", model=None):
    """T2: auto-pin the environment on first open; no-op when already present."""
    def apply(state):
        current = state.get("environment")
        if isinstance(current, dict) and current.get("schema") == ENVIRONMENT_SCHEMA:
            return current, False
        env = {
            "schema": ENVIRONMENT_SCHEMA,
            "mode": mode if mode in ("pinned", "follow-current") else "pinned",
            "pins": [{"id": item["id"], "version": item["version"]} for item in pins],
            "profileRef": None,
            "contract": contract,
            "model": model,
            "previous": None,
            "domainProfile": None,
            "updatedAt": _now(),
            "rev": 1,
        }
        state["environment"] = env
        state["rev"] = int(state.get("rev", 0)) + 1
        return env, True
    return _mutate(pid, actor, apply)


def upgrade_environment(pid, pins, contract, actor, model=None):
    """T2: replace the environment; the prior snapshot becomes `previous` (at most 2)."""
    def apply(state):
        old = state.get("environment") if isinstance(state.get("environment"), dict) else None
        env = {
            "schema": ENVIRONMENT_SCHEMA,
            "mode": "pinned",
            "pins": [{"id": item["id"], "version": item["version"]} for item in pins],
            "profileRef": old.get("profileRef") if old else None,
            "contract": contract,
            "model": model if model is not None else (old.get("model") if old else None),
            "previous": old,
            "domainProfile": old.get("domainProfile") if old else None,
            "updatedAt": _now(),
            "rev": (int(old.get("rev", 0)) if old else 0) + 1,
        }
        if isinstance(old, dict):
            old.pop("previous", None)
        state["environment"] = env
        state["rev"] = int(state.get("rev", 0)) + 1
        return env
    return _mutate(pid, actor, apply)


def rollback_environment(pid, actor):
    """T2: swap current and previous (at most 2 total)."""
    def apply(state):
        env = state.get("environment")
        if not isinstance(env, dict) or not isinstance(env.get("previous"), dict):
            raise Reject("NO_ROLLBACK", "no previous environment snapshot")
        prev = env["previous"]
        current = {key: value for key, value in env.items() if key != "previous"}
        prev["previous"] = current
        prev["rev"] = int(env.get("rev", 0)) + 1
        prev["updatedAt"] = _now()
        state["environment"] = prev
        state["rev"] = int(state.get("rev", 0)) + 1
        return prev
    return _mutate(pid, actor, apply)


def set_profile(pid, profile, allowed, actor):
    """T4/P16: write the thin domainProfile inline; pool membership is enforced."""
    def apply(state):
        if not isinstance(profile, dict):
            raise Reject("PROFILE_INVALID", "profile must be an object")
        domain = profile.get("domain")
        if not isinstance(domain, dict) or not domain.get("id"):
            raise Reject("PROFILE_INVALID", "profile.domain.id is required")
        for field in ("teams", "experts"):
            for item in profile.get(field) or []:
                if item not in allowed:
                    raise Reject("SELECTION_OUT_OF_POOL",
                                 field + " contains id outside the menu: " + str(item))
        env = state.get("environment")
        if not isinstance(env, dict):
            raise Reject("NO_ENVIRONMENT", "environment snapshot is not initialised")
        env["domainProfile"] = profile
        env["profileRef"] = "inline"
        env["rev"] = int(env.get("rev", 0)) + 1
        env["updatedAt"] = _now()
        state["rev"] = int(state.get("rev", 0)) + 1
        return env
    return _mutate(pid, actor, apply)


def latest(pid):
    state = load(pid)
    entries = state.get("records") or []
    return (state, entries[-1] if entries else None)


def handoff(pid, from_run, new_run, actor, expected_lock_sha=None):
    """从既有检查点建一条血缘交接记录，算出剩余阶段。"""
    state = load(pid)
    _check_actor(state, actor)
    cps = [c for c in state["checkpoints"] if c.get("taskId") == from_run]
    if not cps:
        raise Reject("NO_CHECKPOINT", "no checkpoint for task " + from_run)
    cp = cps[-1]
    if expected_lock_sha and cp["lockSha256"] != expected_lock_sha:
        raise Reject("VERSION_MISMATCH", "checkpoint lock differs from the version the second end expects")
    lock = _resolve_source(cp.get("source"), actor)
    if not lock.is_file():
        raise Reject("MISSING_EXECUTOR", "checkpoint lock missing; executor unavailable")
    if sha256_file(lock) != cp["lockSha256"]:
        raise Reject("VERSION_MISMATCH", "checkpoint lock differs from the recorded bytes")
    run_dir = lock.parent
    plan_path = run_dir / "plan.json"
    if not plan_path.is_file():
        raise Reject("MISSING_EXECUTOR", "run plan not found; executor unavailable")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    planned = [s.get("id") for s in plan.get("stages", []) if isinstance(s, dict)]
    done = cp.get("stages") or []
    remaining = [sid for sid in planned if sid not in done]
    record = {"from": from_run, "to": new_run, "lockSha256": cp["lockSha256"],
              "fromRev": cp.get("rev"), "done": done, "remaining": remaining,
              "executorPresent": True}
    state["rev"] = state["rev"] + 1
    state.setdefault("handoffs", []).append(record)
    save(pid, state)
    return {"rev": state["rev"], "handoff": record}


def main(argv):
    cmd = argv[1]
    try:
        if cmd == "init":
            out = init(argv[2], argv[3])
        elif cmd == "checkpoint":
            out = checkpoint(argv[2], argv[3], argv[4], argv[5])
        elif cmd == "read":
            out = read(argv[2], argv[3] if len(argv) > 3 else None)
        elif cmd == "commit":
            out = commit(argv[2], int(argv[3]), argv[4], len(argv) > 5 and argv[5] == "unknown")
        elif cmd == "handoff":
            out = handoff(argv[2], argv[3], argv[4], argv[5], argv[6] if len(argv) > 6 else None)
        else:
            raise Reject("INVALID_REQUEST", "unknown command " + cmd)
        print(json.dumps({"ok": True, "cmd": cmd, "result": out}, ensure_ascii=False, sort_keys=True))
        return 0
    except Reject as exc:
        print(json.dumps({"ok": False, "cmd": cmd, "code": exc.code, "message": exc.message},
                         ensure_ascii=False, sort_keys=True))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
