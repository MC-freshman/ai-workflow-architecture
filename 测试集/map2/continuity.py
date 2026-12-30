"""Map 2 P11-b：#18 连续性回归（3 正 4 负）。

正例：P1 兼容升级后继续原项目 / P2 来源不全的老项目 / P3 在途 run 遇兼容升级
负例：N1 下游锁解不开只拒该 run / N2 桥锚点落后读继续写前刷新 /
      N3 锚点超前停下确认 / N4 跨端缺摘要标未验证

夹具：自建 platform/ + repo/（假资源 alpha），真实 wf-runner 0.15.0 引擎；
桥用例走真实 environment-bridge 0.1.0 CLI。
产物全部落 workbuddy/runtime/maintenance/map2-20261212/p11/continuity/。
本脚本只读共享仓，不改任何共享字节、不动真实指针、不执行 git。
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(r"<workspace-root>\workbuddy\runtime\maintenance\map2-20261212\p11\continuity")
FIXTURE = BASE / "fixture"
TOOL = FIXTURE / "repo" / "tool"
AGENT = FIXTURE / "repo" / "agent"
PLATFORM = FIXTURE / "platform"
RUNS = PLATFORM / "runtime" / "runs"
REQUESTS = FIXTURE / "requests"
CONFIG = FIXTURE / "config.json"
BRIDGE = FIXTURE / "bridge.json"
CAPABILITIES = FIXTURE / "capabilities.json"
PROJECTS = FIXTURE / "projects"

RUNNER = Path("<workspace-root>/tool/wf-runner/versions/0.15.0")
CONTRACTS = Path("<workspace-root>/tool/runtime-contracts/versions/1.7.0")
SCANNER = Path("<workspace-root>/tool/repo-lint/versions/0.9.0")
BRIDGE_CLI = Path("<workspace-root>/tool/environment-bridge/versions/0.1.0/bridge.py")

PARAMETER_VALUE = "fixture-task-body-do-not-project"
OUTPUT_VALUE = "fixture-result-body-do-not-project"
GATE_VALUE = "fixture-gate-body-do-not-project"

RESULTS = []


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def seal(release):
    lines = []
    for path in sorted(release.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS" and "__pycache__" not in path.parts:
            lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  "
                         + path.relative_to(release).as_posix())
    (release / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def digest(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def file_record(path):
    return {"path": path.as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": path.stat().st_size}


def add_release(version):
    release = TOOL / "alpha" / "versions" / version
    write(release / "manifest.json", {
        "schema": "ai-workflow/v2.1", "id": "alpha", "displayName": "alpha fixture",
        "version": version, "mode": "prompt-skill", "entry": "workflow.yaml",
        "inputSchema": "schemas/input.json", "outputSchema": "schemas/output.json",
        "permissions": {"filesystem": "read-only", "network": "deny", "process": "deny"},
        "dependencies": {}, "integrity": {"sha256Manifest": "SHA256SUMS"}})
    write(release / "workflow.yaml", {
        "schema": "ai-workflow-definition/v2", "id": "alpha", "version": version,
        "mode": "prompt-skill", "maxParallel": 1,
        "stages": [{"id": "inspect", "action": "prompt", "worker": "none",
                    "promptRef": "workflow.md#stage:inspect",
                    "inputs": "schemas/input.json", "outputs": "schemas/output.json",
                    "gates": ["output-check"]}],
        "gateDefinitions": {"output-check": {"type": "output-schema", "schema": "schemas/output.json"}}})
    write_text(release / "workflow.md",
               "<!-- stage:inspect -->\nPerform the fixture inspection and submit one value.\n"
               "<!-- /stage:inspect -->\n")
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
              "properties": {"value": {"type": "string", "minLength": 1}},
              "required": ["value"], "additionalProperties": False}
    write(release / "schemas" / "input.json", schema)
    write(release / "schemas" / "output.json", schema)
    seal(release)
    return release


def build_fixture():
    write(TOOL / "registry.json", {
        "schema": "ai-tool-registry/v2", "version": 1,
        "workflows": [{"id": "alpha", "current": "alpha/current.json", "enabled": True}],
        "packs": [], "skills": []})
    write(AGENT / "registry.json", {"schema": "ai-agent-registry/v2", "version": 1, "agents": []})
    add_release("1.0.0")
    point_to("1.0.0")
    write(BRIDGE, {"schema": "ai-platform-bridge/v1", "platform": "workbuddy",
                   "shared": {"readOnly": ["<workspace-root>/tool", "<workspace-root>/agent"]}})
    write(CAPABILITIES, {
        "schema": "ai-platform-capabilities/v1",
        "checks": {"promptStage": True, "projectScopedWrites": True},
        "permissionAdapters": [{"filesystem": "read-only", "network": "deny", "process": "deny"}]})
    write(CONFIG, {
        "platform": "workbuddy",
        "contracts": str(CONTRACTS), "scannerRelease": str(SCANNER),
        "toolRoot": str(TOOL), "agentRoot": str(AGENT),
        "bridge": str(BRIDGE), "runner": str(RUNNER),
        "capabilities": str(CAPABILITIES),
        "runsRoot": str(RUNS), "platformRoot": str(PLATFORM),
        "inputRoots": [str(BASE)]})
    write(PROJECTS / "p11-demo" / "state.json", {
        "schema": "project-state/v0", "projectId": "p11-demo", "owner": "workbuddy",
        "rev": 3, "status": "active", "checkpoints": []})


def point_to(version):
    write(TOOL / "alpha" / "current.json", {
        "schema": "ai-workflow-pointer/v1", "id": "alpha", "version": version,
        "hashManifest": "SHA256SUMS"})


def raw_call(request, name):
    path = REQUESTS / (name + ".json")
    write(path, request)
    completed = subprocess.run([sys.executable, "-B", str(RUNNER / "cli.py"), "--config", str(CONFIG),
                                "--request", str(path)], capture_output=True, text=True, timeout=180)
    try:
        return json.loads(completed.stdout), completed.returncode
    except ValueError:
        raise SystemExit("CLI non-JSON for %s: rc=%s stdout=%r stderr=%s"
                         % (name, completed.returncode, completed.stdout[-600:], completed.stderr[-600:]))


def call(request, name):
    answer, _rc = raw_call(request, name)
    if not answer.get("ok"):
        raise SystemExit("request %s rejected: %s" % (name, json.dumps(answer.get("error"), ensure_ascii=False)))
    return answer


def prepare_request(run_id, version, state_path=None):
    payload = {"platform": "workbuddy", "parentRunId": None,
               "target": {"mode": "workflow", "id": "alpha", "version": version},
               "parameters": {"value": PARAMETER_VALUE}, "inputSources": []}
    if state_path:
        payload["x-project"] = {"statePath": str(state_path)}
    return {"schemaVersion": "ai-run-protocol/v1.1", "kind": "request",
            "requestId": run_id + "-prepare", "operation": "prepare", "runId": run_id,
            "idempotencyKey": run_id + "-prepare-key", "payload": payload}


def do_next(run_id, state):
    return call({"schemaVersion": "ai-run-protocol/v1.1", "kind": "request",
                 "requestId": run_id + "-next", "operation": "next", "runId": run_id,
                 "idempotencyKey": run_id + "-next-key",
                 "expectedStateRevision": state["stateRevision"], "payload": {}}, run_id + "-next")


def do_submit(run_id, nexted):
    task = nexted["result"]["task"]
    run_root = RUNS / run_id
    evidence_root = run_root / "evidence" / "inspect" / "1"
    write(evidence_root / "output.json", {"value": OUTPUT_VALUE})
    write(evidence_root / "_gates" / "output-check.json", {"checked": GATE_VALUE})
    output = file_record(evidence_root / "output.json")
    output["path"] = "evidence/inspect/1/output.json"
    gate_evidence = file_record(evidence_root / "_gates" / "output-check.json")
    gate_evidence["path"] = "evidence/inspect/1/_gates/output-check.json"
    return call({"schemaVersion": "ai-run-protocol/v1.1", "kind": "request",
                 "requestId": run_id + "-submit", "operation": "submit", "runId": run_id,
                 "idempotencyKey": run_id + "-submit-key",
                 "expectedStateRevision": nexted["result"]["state"]["stateRevision"],
                 "payload": {"stageId": "inspect", "attempt": 1,
                             "inputSha256": task["inputSha256"], "artifacts": task["artifacts"],
                             "outputs": [output],
                             "gates": [{"gateId": "output-check", "status": "pass",
                                        "inputSha256": task["inputSha256"],
                                        "outputManifestSha256": digest([output]),
                                        "evidence": gate_evidence}]}}, run_id + "-submit")


def sha_tree(root):
    out = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def lock_rows(run_root):
    lock = json.loads((run_root / "run-lock.json").read_text(encoding="utf-8"))
    return {row["key"]: row["version"] for row in lock["resources"]}, lock


def record(name, ok, detail):
    RESULTS.append({"case": name, "pass": bool(ok), "detail": detail})
    print(json.dumps({"case": name, "pass": bool(ok), "detail": detail}, ensure_ascii=False))


def case_p1():
    state_path = PROJECTS / "p11-demo" / "state.json"
    run_a = "p11-p1-a-" + time.strftime("%H%M%S")
    prepared = call(prepare_request(run_a, "1.0.0", state_path), run_a + "-prepare")
    nexted = do_next(run_a, prepared["result"]["state"])
    submitted = do_submit(run_a, nexted)
    root_a = RUNS / run_a
    before = sha_tree(root_a)

    add_release("1.1.0")
    point_to("1.1.0")

    run_b = "p11-p1-b-" + time.strftime("%H%M%S")
    prepared_b = call(prepare_request(run_b, "1.1.0", state_path), run_b + "-prepare")
    nexted_b = do_next(run_b, prepared_b["result"]["state"])
    do_submit(run_b, nexted_b)
    rows_b, _lock_b = lock_rows(RUNS / run_b)
    after = sha_tree(root_a)

    record("P1-兼容升级后继续原项目",
           submitted["result"]["state"]["status"] == "succeeded" and before == after
           and rows_b.get("workflow:alpha") == "1.1.0",
           {"oldRunUnchanged": before == after, "oldRunFiles": len(before),
            "newRunAlpha": rows_b.get("workflow:alpha"),
            "oldRunSha": {k: v for k, v in list(before.items())[:4]}})


def case_p2():
    state_path = PROJECTS / "p11-demo" / "state.json"
    before_state = hashlib.sha256(state_path.read_bytes()).hexdigest()
    run_id = "p11-p2-" + time.strftime("%H%M%S")
    prepared = call(prepare_request(run_id, "1.0.0", state_path), run_id + "-prepare")
    nexted = do_next(run_id, prepared["result"]["state"])
    submitted = do_submit(run_id, nexted)
    root = RUNS / run_id
    _rows, lock = lock_rows(root)
    handoff = json.loads((root / "run-handoff.json").read_text(encoding="utf-8"))
    after_state = hashlib.sha256(state_path.read_bytes()).hexdigest()
    snapshot = lock.get("environmentSnapshot")
    record("P2-来源不全的老项目",
           submitted["result"]["state"]["status"] == "succeeded"
           and snapshot is None and handoff["in"]["environmentSnapshot"] is None
           and handoff["in"]["continuity"] == {} and before_state == after_state,
           {"lockEnvironmentSnapshot": snapshot,
            "handoffEnvironmentSnapshot": handoff["in"]["environmentSnapshot"],
            "continuity": handoff["in"]["continuity"],
            "stateJsonUntouched": before_state == after_state,
            "stateHasEnvironment": "environment" in json.loads(state_path.read_text(encoding="utf-8")),
            "runStatus": submitted["result"]["state"]["status"]})


def case_p3():
    state_path = PROJECTS / "p11-demo" / "state.json"
    run_id = "p11-p3-" + time.strftime("%H%M%S")
    prepared = call(prepare_request(run_id, "1.0.0", state_path), run_id + "-prepare")
    nexted = do_next(run_id, prepared["result"]["state"])
    root = RUNS / run_id
    lock_before = (root / "run-lock.json").read_bytes()

    add_release("1.1.0")
    point_to("1.1.0")

    submitted = do_submit(run_id, nexted)
    rows, _lock = lock_rows(root)
    record("P3-在途run遇兼容升级",
           submitted["result"]["state"]["status"] == "succeeded"
           and (root / "run-lock.json").read_bytes() == lock_before
           and rows.get("workflow:alpha") == "1.0.0",
           {"lockUnchanged": (root / "run-lock.json").read_bytes() == lock_before,
            "alphaInLock": rows.get("workflow:alpha"),
            "pointerNow": json.loads((TOOL / "alpha" / "current.json").read_text(encoding="utf-8"))["version"],
            "runStatus": submitted["result"]["state"]["status"]})
    point_to("1.0.0")


def case_n1():
    run_bad = "p11-n1-bad-" + time.strftime("%H%M%S")
    answer, rc = raw_call(prepare_request(run_bad, "9.9.9"), run_bad + "-prepare")
    bad_dir = RUNS / run_bad
    run_ok = "p11-n1-ok-" + time.strftime("%H%M%S")
    prepared = call(prepare_request(run_ok, "1.0.0"), run_ok + "-prepare")
    nexted = do_next(run_ok, prepared["result"]["state"])
    submitted = do_submit(run_ok, nexted)
    record("N1-下游锁解不开只拒该run",
           answer.get("ok") is False and submitted["result"]["state"]["status"] == "succeeded",
           {"rejectedOk": answer.get("ok"), "error": answer.get("error"),
            "rejectedRunDirCreated": bad_dir.exists(), "otherRunStatus": submitted["result"]["state"]["status"]})


def bridge_summary(project, anchor_rev):
    args = [sys.executable, "-B", str(BRIDGE_CLI), "summary", "--project", project,
            "--state-root", str(PROJECTS), "--tmp-dir", str(BASE / "bridge-tmp")]
    if anchor_rev is not None:
        args += ["--anchor-state-rev", str(anchor_rev)]
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=180)
    try:
        return json.loads(proc.stdout), proc.returncode
    except ValueError:
        return {"raw": proc.stdout[-400:], "stderr": proc.stderr[-400:]}, proc.returncode


def case_n2():
    answer, rc = bridge_summary("p11-demo", 1)
    anchor = answer.get("anchor", {})
    record("N2-桥锚点落后读继续写前刷新",
           rc == 0 and anchor.get("action") == "reinject-continue-read",
           {"anchor": anchor, "stateRev": answer.get("stateRev"), "rc": rc})


def case_n3():
    answer, rc = bridge_summary("p11-demo", 99)
    anchor = answer.get("anchor", {})
    record("N3-锚点超前停下确认",
           rc == 0 and anchor.get("action") == "stop-conflict",
           {"anchor": anchor, "stateRev": answer.get("stateRev"), "rc": rc})


def case_n4():
    missing, rc_missing = bridge_summary("p11-demo", None)
    unknown, rc_unknown = bridge_summary("p11-absent", 3)
    record("N4-跨端缺摘要标未验证",
           missing.get("anchor", {}).get("action") == "reinject"
           and unknown.get("ok") is False
           and unknown.get("error", {}).get("code") == "UNKNOWN_PROJECT",
           {"noAnchor": missing.get("anchor"), "noAnchorRc": rc_missing,
            "unknownProject": unknown.get("anchor"), "unknownError": unknown.get("error"),
            "unknownRc": rc_unknown,
            "bridgeReadsRunHandoff": "run-handoff" in BRIDGE_CLI.read_text(encoding="utf-8")})


def main():
    BASE.mkdir(parents=True, exist_ok=True)
    build_fixture()
    for case in (case_p1, case_p2, case_p3, case_n1, case_n2, case_n3, case_n4):
        try:
            case()
        except SystemExit as exc:
            record(case.__name__, False, {"aborted": str(exc)[:400]})
    report = {"cases": RESULTS, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "passed": sum(1 for r in RESULTS if r["pass"]), "total": len(RESULTS)}
    write(BASE / "continuity-report.json", report)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
