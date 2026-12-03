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

ROOT = Path(r"E:\ai\share\projects")


def set_root(path):
    """P-project-state P2：状态根可配置，默认共享侧 share/projects（BP-4 用户指定共享路径）。"""
    global ROOT
    ROOT = Path(path)


class Reject(Exception):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code
        self.message = message


LEGAL_ENDS = {"codex", "dsh", "workbuddy", "zcode", "qoder", "doubao",
              "qoder-cn", "trae", "codebuddy"}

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
    if actor not in LEGAL_ENDS:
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
    tmp.write_text(body, encoding="utf-8", newline="\n")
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
    if actor not in LEGAL_ENDS:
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


def checkpoint(pid, run_id, run_lock, actor):
    state = load(pid)
    _check_actor(state, actor)
    lock = Path(run_lock)
    if not lock.is_file():
        raise Reject("MISSING_INPUT", "run lock not found: " + str(lock))
    lock_sha = sha256_file(lock)
    body = json.loads(lock.read_text(encoding="utf-8"))
    stages, run_status, state_sha = [], None, None
    state_file = lock.parent / "state.json"
    if state_file.is_file():
        run_state = json.loads(state_file.read_text(encoding="utf-8"))
        stages = [c.get("stageId") for c in run_state.get("completed", []) if isinstance(c, dict)]
        run_status = run_state.get("status")
        state_sha = sha256_file(state_file)
    cp = {
        "rev": state["rev"] + 1,
        "taskId": run_id,
        "lockSha256": lock_sha,
        "source": str(lock),
        "stages": stages,
        "runStatus": run_status,
        "stateSha256": state_sha,
        "artifacts": collect_artifacts(lock),
    }
    if state["checkpoints"]:
        last = state["checkpoints"][-1]
        if (last.get("lockSha256") == lock_sha and last.get("taskId") == run_id
                and last.get("stateSha256") == state_sha):
            return last  # 幂等：同一任务、同一锁、同一状态不新增版本
    state["rev"] = cp["rev"]
    state["checkpoints"].append(cp)
    save(pid, state)
    return cp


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
    run_dir = Path(cp["source"]).parent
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
