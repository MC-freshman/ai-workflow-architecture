"""1.2.0 单测：D-185 worker→agent 映射、D-186 parentOutput 契约。

不建真实 run、不联网：用临时目录 + FakeDriver 覆写 State/Lock/Plan/Stage/PeerLock/Call。
"""
import json
import pathlib
import shutil
import sys
import tempfile

RELEASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RELEASE))

import wfat_driver as W  # noqa: E402

ARCH_BODY = {
    "components": [{"name": "api", "responsibility": "serve requests"}],
    "interfaces": [{"name": "POST /run", "signature": "run(objective) -> runId", "owner": "api"}],
    "dataFlow": [{"from": "cli", "to": "api", "what": "objective"}],
    "decisions": [{"choice": "single process", "why": "simplest"}],
}

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" " + str(detail) if detail != "" else ""))
    if not cond:
        failures.append(name)


class FakeDriver(W.Driver):
    """只覆写读写面；不读平台 config、不派发子进程。"""

    def __init__(self, root, stage_map=None, parent_outputs="schemas/arch.schema.json"):
        self.root = pathlib.Path(root)
        self.runs = self.root / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.cfg = {"platform": "fake", "agentRoot": str(self.root / "agents")}
        self.stage_map_data = stage_map if stage_map is not None else {"agents": {"architect": "software-architect"}}
        self.parent_outputs = parent_outputs
        self.calls = []
        self.run_id = "wfat-fake-parent"
        self.child_id = "wfat-fake-parent-architect-1"

    # ---- 只读面 ----
    def state(self, run_id):
        return json.loads((self.runs / run_id / "state.json").read_text(encoding="utf-8"))

    def lock(self, run_id):
        return json.loads((self.runs / run_id / "run-lock.json").read_text(encoding="utf-8"))

    def plan(self, run_id):
        return json.loads((self.runs / run_id / "plan.json").read_text(encoding="utf-8"))

    def stage_of(self, run_id, stage_id):
        for stage in self.plan(run_id)["stages"]:
            if stage["id"] == stage_id:
                return stage
        raise W.Rejected("UNKNOWN_STAGE", stage_id)

    def _stage_map(self, run_id):
        return self.stage_map_data

    def _peer_lock(self):
        return {"software-architect": "1.0.4"}

    def _child_id(self, run_id, stage_id, index=1):
        return run_id + "-" + stage_id.lower() + "-" + str(index)

    def call(self, operation, run_id, payload, expected_rev=None):
        self.calls.append({"operation": operation, "runId": run_id, "payload": payload,
                           "expectedRev": expected_rev})
        return {"ok": True}

    # ---- 测试夹具 ----
    def write_parent(self):
        root = self.runs / self.run_id
        (root).mkdir(parents=True, exist_ok=True)
        (root / "state.json").write_text(json.dumps({
            "runId": self.run_id, "status": "running", "stateRevision": 7,
            "activeAttempt": {"stageId": "ARCHITECT", "attempt": 1,
                              "inputSha256": "0" * 64, "artifacts": []},
        }), encoding="utf-8")
        (root / "plan.json").write_text(json.dumps({"stages": [
            {"id": "ARCHITECT", "worker": "architect", "outputs": self.parent_outputs},
        ]}), encoding="utf-8")
        (root / "run-lock.json").write_text(json.dumps({
            "execution": {"rigor": "balanced"},
            "selection": {"agent": "agent:agent-team"},
        }), encoding="utf-8")
        (root / "team").mkdir(parents=True, exist_ok=True)
        (root / "team" / "stage-map.json").write_text(
            json.dumps(self.stage_map_data, ensure_ascii=False), encoding="utf-8")

    def write_child(self, final_body):
        root = self.runs / self.child_id
        (root / "evidence" / "WORK" / "1").mkdir(parents=True, exist_ok=True)
        rel = "evidence/WORK/1/output.json"
        (root / rel).write_text(json.dumps(final_body, ensure_ascii=False), encoding="utf-8")
        (root / "state.json").write_text(json.dumps({
            "runId": self.child_id, "status": "succeeded",
            "completed": [{"stageId": "WORK", "attempt": 1,
                           "outputs": [{"path": rel}]}],
        }), encoding="utf-8")
        (root / "run-lock.json").write_text(json.dumps({
            "execution": {"rigor": "balanced"},
            "selection": {"agent": "agent:software-architect"},
            "resources": [{"key": "agent:software-architect", "version": "1.0.4"}],
        }), encoding="utf-8")


def new_driver(parent_outputs="schemas/arch.schema.json", stage_map=None):
    root = tempfile.mkdtemp(prefix="wfat-12-")
    driver = FakeDriver(root, stage_map=stage_map, parent_outputs=parent_outputs)
    driver.write_parent()
    return driver


def cleanup(driver):
    shutil.rmtree(driver.root, ignore_errors=True)


# T1 peer() 用 agent id 查锁与派发
d1 = new_driver()
try:
    out = d1.peer(d1.run_id, 1)
    prepare = next(c for c in d1.calls if c["operation"] == "prepare")
    check("T1 target-id", prepare["payload"]["target"]["id"] == "software-architect",
          prepare["payload"]["target"]["id"])
    check("T1 peer-id", out["peerId"] == "software-architect", out["peerId"])
    check("T1 peer-version", out["peerVersion"] == "1.0.4" and
          prepare["payload"]["target"]["version"] == "1.0.4", out["peerVersion"])
    check("T1 child-id", out["childRunId"] == d1.child_id, out["childRunId"])
finally:
    cleanup(d1)

# T2 父阶段 arch.schema.json：从 findings[0].parentOutput 取 body
d2 = new_driver()
try:
    d2.write_child({"findings": [{"id": "f1", "parentOutput": ARCH_BODY}], "status": "ok"})
    d2.complete_peer(d2.run_id, "ARCHITECT", 1)
    attempt_dir = d2.runs / d2.run_id / "evidence" / "ARCHITECT" / "1"
    body = json.loads((attempt_dir / "output.json").read_text(encoding="utf-8"))
    envelope = json.loads((attempt_dir / "peer-envelope.json").read_text(encoding="utf-8"))
    submit = d2.calls[-1]
    paths = [o["path"] for o in submit["payload"]["outputs"]]
    check("T2 body-is-parentOutput", body == ARCH_BODY, list(body)[:4])
    check("T2 envelope-sidecar", envelope.get("schema") == "ai-team-handoff/v1"
          and envelope["parentStageId"] == "ARCHITECT", envelope.get("schema"))
    check("T2 outputs-paths",
          paths == ["evidence/ARCHITECT/1/output.json", "evidence/ARCHITECT/1/peer-envelope.json"],
          paths)
    check("T2 submit-stage", submit["payload"]["stageId"] == "ARCHITECT"
          and submit["payload"]["gates"] == [], submit["payload"]["stageId"])
finally:
    cleanup(d2)

# T3 父阶段 peer-result.schema.json：仍提交 handoff 信封
d3 = new_driver(parent_outputs="schemas/peer-result.schema.json")
try:
    d3.write_child({"status": "ok", "result": "x"})
    d3.complete_peer(d3.run_id, "ARCHITECT", 1)
    attempt_dir = d3.runs / d3.run_id / "evidence" / "ARCHITECT" / "1"
    body = json.loads((attempt_dir / "output.json").read_text(encoding="utf-8"))
    paths = [o["path"] for o in d3.calls[-1]["payload"]["outputs"]]
    check("T3 body-is-envelope", body.get("schema") == "ai-team-handoff/v1", body.get("schema"))
    check("T3 peer-fields", body["peerId"] == "software-architect"
          and body["childRunId"] == d3.child_id and body["status"] == "completed",
          body.get("peerId"))
    check("T3 sidecar-and-outputs", (attempt_dir / "peer-envelope.json").is_file()
          and "evidence/ARCHITECT/1/peer-envelope.json" in paths, paths)
finally:
    cleanup(d3)

# T4 子 run 无 parentOutput 且父阶段非 peer-result -> PEER_RESULT_MISSING
d4 = new_driver()
try:
    d4.write_child({"findings": [{"id": "f1"}], "items": [{"note": "no contract"}], "status": "ok"})
    try:
        d4.complete_peer(d4.run_id, "ARCHITECT", 1)
        check("T4 missing-rejected", False, "no rejection")
    except W.Rejected as exc:
        check("T4 missing-rejected", exc.code == "PEER_RESULT_MISSING", exc.code)
        check("T4 message-names-schema", "schemas/arch.schema.json" in str(exc), str(exc)[:160])
        check("T4 message-names-parentOutput", "parentOutput" in str(exc), str(exc)[:160])
    check("T4 no-half-write", not (d4.runs / d4.run_id / "evidence" / "ARCHITECT" / "1"
                                   / "output.json").exists())
finally:
    cleanup(d4)

print("FAILURES", failures)
raise SystemExit(1 if failures else 0)
