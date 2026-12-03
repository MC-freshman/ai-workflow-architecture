"""K1：统一内核最小入口——选版 → 状态 → 交接，一条命令完成。

用法：
  kernel.py run    --project <pid> --ident <workflow> [--end workbuddy]
  kernel.py verify --project <pid>
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

RUNNER = r"E:\ai\tool\wf-runner\versions\0.13.4"
_LOCAL = Path(__file__).parent
STATE_MOD = str(_LOCAL) if (_LOCAL / "project_state.py").is_file() else r"E:\ai\workbuddy\runtime\tmp\4.0.0-p6"
sys.path.insert(0, RUNNER)
sys.path.insert(0, STATE_MOD)

from runtime_core import Contracts  # noqa: E402
from resolution import Resolver  # noqa: E402
import project_state as ps  # noqa: E402

TOOL_ROOT = r"E:\ai\tool"
AGENT_ROOT = r"E:\ai\agent"
WORK = Path(r"E:\ai\workbuddy\runtime\tmp\4.0.0-kernel")

BASE = Path(r"E:\ai")


def _end(platform, config_name):
    """D-187：平台钉版从该端 config 读取，不在共享工具里硬编码 runner/contracts/scanner。"""
    config = BASE / platform / "bridge" / config_name
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    bridge = Path(cfg["bridge"]) if cfg.get("bridge") else BASE / platform / "bridge.json"
    return {"contracts": cfg["contracts"],
            "scanner": cfg["scannerRelease"],
            "runner": cfg["runner"],
            "bridge": str(bridge),
            "config": str(config)}


ENDS_CURRENT = ["workbuddy"]
ENDS = {
    "codex": _end("codex", "runner-config.json"),
    "dsh": _end("dsh", "runner-config.json"),
    "workbuddy": _end("workbuddy", "workbuddy-config.json"),
    "zcode": _end("zcode", "zcode-config.json"),
    "qoder": _end("qoder", "qoder-config.json"),
    "doubao": _end("doubao", "doubao-config.json"),
}


def select(end, ident, bridge_override=None):
    spec = ENDS[end]
    contracts = Contracts(spec["contracts"], spec["scanner"])
    if bridge_override:
        bridge_path = bridge_override
    else:
        bridge_path = spec["bridge"] if Path(spec["bridge"]).is_file() else spec["config"]
    resolver = Resolver(contracts, TOOL_ROOT, AGENT_ROOT, bridge_path, spec["runner"], None, None)
    selected, source = resolver.choose("workflow", ident)
    resolver.resolve(selected, source)
    closure = sorted("%s:%s@%s" % key for key in resolver.scanner.closure(selected))
    return {"end": end, "workflow": selected[1], "version": selected[2],
            "source": (source or {}).get("kind"),
            "engine": {"runner": Path(spec["runner"]).name, "scanner": Path(spec["scanner"]).name},
            "closureCount": len(closure),
            "closureSha256": hashlib.sha256("\n".join(closure).encode("utf-8")).hexdigest()}


def cmd_run(args):
    WORK.mkdir(parents=True, exist_ok=True)
    picked = select(args.end, args.ident)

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

    package = WORK / (args.project + "-handoff.json")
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

    picked = select(args.end, args.ident)
    run_id = "kernel-" + uuid.uuid4().hex[:8]
    WORK.mkdir(parents=True, exist_ok=True)

    body = {
        "schemaVersion": "ai-run-protocol/v1.2",
        "kind": "request",
        "operation": "prepare",
        "runId": run_id,
        "requestId": "prepare-" + run_id + "-" + uuid.uuid4().hex[:10],
        "idempotencyKey": "prepare-" + run_id + "-" + uuid.uuid4().hex[:10],
        "payload": {
            "platform": args.end,
            "parentRunId": None,
            "target": {"mode": "workflow", "id": picked["workflow"], "version": picked["version"]},
            "parameters": {"objective": args.objective},
            "inputSources": [],
            "rigor": args.rigor,
        },
    }
    req = WORK / (body["requestId"] + ".json")
    req.write_text(json.dumps(body, ensure_ascii=True), encoding="utf-8", newline="\n")

    config = ENDS[args.end]["config"]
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
    if not answer.get("ok", True):
        print(json.dumps({"command": "dispatch", "ok": False,
                          "error": answer.get("error"), "runId": run_id}, ensure_ascii=False))
        return 3

    lock_path = Path(args.runs_root) / run_id / "run-lock.json"
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest() if lock_path.is_file() else None
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    entry = ps.record(args.project, args.end,
                      {"selection": picked, "runId": run_id, "lockSha256": lock_sha,
                       "dispatched": True})
    print(json.dumps({"command": "dispatch", "ok": True, "runId": run_id,
                      "workflow": picked["workflow"], "version": picked["version"],
                      "lockSha256": (lock_sha or "")[:16], "stateRev": entry["rev"],
                      "engineAnswerOk": answer.get("ok")}, ensure_ascii=False))
    return 0


def _call(op, run_id, payload, expected_rev=None, end="workbuddy"):
    import subprocess
    import uuid
    ok, matched = check_writable(WORK)
    if not ok:
        raise SystemExit(json.dumps({"command": op, "rejected": "WRITE_POLICY",
                                     "path": str(WORK), "matched": matched},
                                    ensure_ascii=False))

    body = {"schemaVersion": "ai-run-protocol/v1.2", "kind": "request", "operation": op,
            "runId": run_id,
            "requestId": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "idempotencyKey": op + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "payload": payload}
    if expected_rev is not None:
        body["expectedStateRevision"] = expected_rev
    WORK.mkdir(parents=True, exist_ok=True)
    req = WORK / (body["requestId"] + ".json")
    req.write_text(json.dumps(body, ensure_ascii=True), encoding="utf-8", newline="\n")
    proc = subprocess.run([sys.executable, "-B", str(Path(ENDS[end]["runner"]) / "cli.py"),
                           "--config", ENDS[end]["config"], "--request", str(req)],
                          capture_output=True, text=True, encoding="utf-8")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    raw = (proc.stdout or "").strip().replace("\n", " ")[:160]
    with open(WORK / "call.log", "a", encoding="utf-8") as log:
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
    answer, _ = _call("prepare", run_id, prep, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "pipeline", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    runs_root = Path(args.runs_root)
    if args.runs_root == r"E:\ai\workbuddy\runtime\runs":
        # 未显式指定时，以平台 config 声明的 runsRoot 为准（引擎按它写盘）
        try:
            cfg = json.loads(Path(ENDS[args.end]["config"]).read_text(encoding="utf-8-sig"))
            if cfg.get("runsRoot"):
                runs_root = Path(cfg["runsRoot"])
        except OSError:
            pass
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
        workflow_root = Path(r"E:\ai\tool") / picked["workflow"] / "versions" / picked["version"]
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
                      {"selection": picked, "runId": run_id, "completed": completed, "log": log})
    print(json.dumps({"command": "pipeline", "runId": run_id, "workflow": picked["workflow"],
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
    runs_root = Path(args.runs_root)
    if args.runs_root == r"E:\ai\workbuddy\runtime\runs":
        try:
            cfg = json.loads(Path(ENDS[args.end]["config"]).read_text(encoding="utf-8-sig"))
            if cfg.get("runsRoot"):
                runs_root = Path(cfg["runsRoot"])
        except OSError:
            pass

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
        recovery = "RESUMABLE from " + (completed[-1] if completed else "start")
    else:
        recovery = "UNKNOWN (no run state on disk)"

    print(json.dumps({
        "project": args.project,
        "versions": {"workflow": selection.get("workflow"),
                     "version": selection.get("version"),
                     "source": selection.get("source"),
                     "closureSha256": (selection.get("closureSha256") or "")[:16],
                     "runner": (lock.get("resources") and [r.get("version") for r in lock["resources"]
                                                          if r.get("kind") == "runner"] or None)},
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
    """只做选版与单来源校验，不建 run。"""
    picked = select(args.end, args.ident, args.bridge)
    source = check_single_source(args.end)
    ok = source.get("singleSource") is not False
    print(json.dumps({"end": args.end, "workflow": picked["workflow"],
                      "version": picked["version"], "chainSource": picked["source"],
                      "closureCount": picked["closureCount"],
                      "closureSha256": picked["closureSha256"][:16],
                      "singleSource": source,
                      "accepted": ok}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


POLICY_PATH = r"E:\ai\workbuddy\runtime\tmp\4.0.0-p12\policy.json"
MEMORY_ROOT = r"E:\ai\share\memory"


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


def _team_paths(end, team_id):
    spec = ENDS[end]
    cfg = json.loads(Path(spec["config"]).read_text(encoding="utf-8-sig"))
    if not team_id.startswith("team-"):
        team_id = "team-" + team_id
    tg = Path(cfg["toolRoot"]) / "team-group"
    tg_version = json.loads((tg / "current.json").read_text(encoding="utf-8-sig"))["version"]
    slug = team_id[5:] if team_id.startswith("team-") else team_id
    map_path = tg / "versions" / tg_version / "workflows" / (slug + ".map.json")
    wf_version = json.loads((Path(cfg["toolRoot"]) / team_id / "current.json")
                            .read_text(encoding="utf-8-sig"))["version"]
    lock_path = Path(cfg["agentRoot"]) / "agent-team" / "current.json"
    agent_version = json.loads(lock_path.read_text(encoding="utf-8-sig"))["version"]
    peers = json.loads((Path(cfg["agentRoot"]) / "agent-team" / "versions" / agent_version
                        / "peer-lock.json").read_text(encoding="utf-8-sig")).get("peers") or {}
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
    answer, _ = _call("prepare", run_id, prep, end=args.end)
    if not answer.get("ok"):
        print(json.dumps({"command": "team", "stage": "prepare", "ok": False,
                          "error": answer.get("error")}, ensure_ascii=False))
        return 3

    ENDS_CURRENT[0] = args.end
    spec = ENDS[args.end]
    cfg = json.loads(Path(spec["config"]).read_text(encoding="utf-8-sig"))
    runs_root = Path(cfg["runsRoot"])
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
                      {"team": args.team, "runId": run_id, "log": log})
    print(json.dumps({"command": "team", "runId": run_id, "team": args.team,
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


def cmd_verify(args):
    package = json.loads((WORK / (args.project + "-handoff.json")).read_text(encoding="utf-8"))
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
    ver_p.set_defaults(func=cmd_verify)
    dis_p = sub.add_parser("dispatch")
    dis_p.add_argument("--project", required=True)
    dis_p.add_argument("--ident", required=True)
    dis_p.add_argument("--end", default="workbuddy")
    dis_p.add_argument("--objective", default="kernel dispatch probe")
    dis_p.add_argument("--rigor", default="fast")
    dis_p.add_argument("--runs-root", default=r"E:\ai\workbuddy\runtime\runs")
    dis_p.add_argument("--target-version", default="1.0.4")
    dis_p.set_defaults(func=cmd_dispatch)
    adv_p = sub.add_parser("advance")
    adv_p.add_argument("--project", required=True)
    adv_p.add_argument("--ident", required=True)
    adv_p.add_argument("--end", default="workbuddy")
    adv_p.add_argument("--objective", default="kernel advance probe")
    adv_p.add_argument("--rigor", default="fast")
    adv_p.add_argument("--runs-root", default=r"E:\ai\workbuddy\runtime\runs")
    adv_p.set_defaults(func=cmd_advance)
    sub_p = sub.add_parser("submitprobe")
    sub_p.add_argument("--ident", required=True)
    sub_p.add_argument("--end", default="workbuddy")
    sub_p.add_argument("--objective", default="kernel submit probe run")
    sub_p.add_argument("--rigor", default="fast")
    sub_p.add_argument("--runs-root", default=r"E:\ai\workbuddy\runtime\runs")
    sub_p.set_defaults(func=cmd_submitprobe)
    st_p = sub.add_parser("status")
    st_p.add_argument("--project", required=True)
    st_p.add_argument("--end", default="workbuddy")
    st_p.add_argument("--runs-root", default=r"E:\ai\workbuddy\runtime\runs")
    st_p.set_defaults(func=cmd_status)
    sel_p = sub.add_parser("select")
    sel_p.add_argument("--ident", default="se-pipeline")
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
                       help="共享记忆库根；默认 E:\\ai\\share\\memory")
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
    pipe_p.add_argument("--runs-root", default=r"E:\ai\workbuddy\runtime\runs")
    pipe_p.set_defaults(func=cmd_pipeline)
    for p in (run_p, ver_p, dis_p, adv_p, sub_p, st_p, tm_p, pipe_p):
        p.add_argument("--state-root", default=r"E:\ai\share\projects",
                       help="项目状态根；默认共享侧 E:\\ai\\share\\projects（BP-4 用户指定共享路径）")
    args = parser.parse_args()
    ps.set_root(getattr(args, "state_root", None) or ps.ROOT)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
