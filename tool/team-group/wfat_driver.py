#!/usr/bin/env python3
"""wfat 平台无关驱动：父 run 协议循环 + peer 子 run + 闭包校验。

不调用模型、不生成业务内容。遇到 prompt 阶段输出 work-order 交给宿主；
遇到 peer 阶段按 peer-lock 起精确版本子 run；全部成功后输出闭包。

用法（平台无关；--config 指向该平台的 runner config）：
  python wfat_driver.py --config CFG start --scenario research --objective "..."
  python wfat_driver.py --config CFG step   --run RUN
  python wfat_driver.py --config CFG submit --run RUN --work-order WO.json --result RESULT.json
  python wfat_driver.py --config CFG peer   --run RUN          # 推进当前 peer 阶段
  python wfat_driver.py --config CFG close  --run RUN
  python wfat_driver.py --config CFG status --run RUN
  python wfat_driver.py --config CFG stop   --run RUN
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

SCENARIOS = ("research", "software-development", "architecture-application",
             "architecture-framework", "novel-writing")
def review_gate(result):
    """D-183: REVIEW 的 blocked 不得被放行。

    - blocked 且 defects 非空 -> 必须走 repair 才能进 CLOSURE
    - blocked 且 defects 为空 -> 允许，但必须写明外部阻塞原因（notes 非空）
    """
    if not isinstance(result, dict):
        return None
    if str(result.get("status") or "") != "blocked":
        return None
    defects = result.get("defects") or []
    if defects:
        return ("REVIEW_BLOCKED: %d defect(s) present; run repair before CLOSURE" % len(defects))
    if not str(result.get("notes") or "").strip():
        return "REVIEW_BLOCKED: blocked without defects requires notes describing the external blocker"
    return None


def stage_output(runs_root, run_id, stage_id):
    """D-184: 取该阶段最后一次尝试的 output.json（没有则空字典）。"""
    root = pathlib.Path(runs_root) / run_id / "evidence" / stage_id
    if not root.is_dir():
        return {}
    attempts = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    for sub in attempts:
        path = sub / "output.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8-sig"))
            except ValueError:
                return {}
    return {}


RIGORS = ("fast", "balanced", "full")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(pathlib.Path(path).read_bytes())


# workOrderPath 是 step() 在签发之后注入的本地导航字段，不属于被签名内容。
# 签发与校验必须共用同一排除集，否则宿主回传 step 返回值即被误判为篡改（D-179）。
WORK_ORDER_SIGNATURE_EXCLUDED = ("workOrderSha256", "workOrderPath")


def work_order_digest(work_order):
    payload = {k: v for k, v in work_order.items() if k not in WORK_ORDER_SIGNATURE_EXCLUDED}
    return sha256_bytes(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode())


class Rejected(Exception):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code


class Driver:
    def __init__(self, config_path):
        self.config_path = pathlib.Path(config_path)
        self.cfg = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        for key in ("runner", "runsRoot", "platform", "toolRoot", "agentRoot"):
            if not self.cfg.get(key):
                raise Rejected("CONFIG_MISSING", "config." + key + " is required")
        self.runner = pathlib.Path(self.cfg["runner"])
        self.runs = pathlib.Path(self.cfg["runsRoot"])
        self.tmp = pathlib.Path(self.cfg.get("platformRoot", ".")) / "runtime" / "tmp" / "wfat"
        self.tmp.mkdir(parents=True, exist_ok=True)

    # ---------- 协议 ----------
    def call(self, operation, run_id, payload, expected_rev=None):
        body = {
            "schemaVersion": "ai-run-protocol/v1.2" if operation == "prepare" else "ai-run-protocol/v1.1",
            "kind": "request", "operation": operation, "runId": run_id,
            "requestId": operation + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "idempotencyKey": operation + "-" + run_id + "-" + uuid.uuid4().hex[:10],
            "payload": payload,
        }
        if expected_rev is not None:
            body["expectedStateRevision"] = expected_rev
        path = self.tmp / (body["requestId"] + ".json")
        path.write_text(json.dumps(body), encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-B", str(self.runner / "cli.py"),
             "--config", str(self.config_path), "--request", str(path)],
            capture_output=True, text=True, encoding="utf-8")
        lines = [ln for ln in (done.stdout or "").splitlines() if ln.strip().startswith("{")]
        if not lines:
            raise Rejected("NO_RESPONSE", (done.stderr or done.stdout or "")[-300:])
        answer = json.loads(lines[-1])
        if not answer.get("ok"):
            err = answer.get("error") or {}
            raise Rejected(err.get("code", "UNKNOWN"), str(err.get("message", ""))[:300])
        return answer.get("result", {})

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
        raise Rejected("UNKNOWN_STAGE", stage_id)

    # ---------- 命令 ----------
    def start(self, scenario, objective, rigor="balanced", profile=None):
        if scenario not in SCENARIOS:
            raise Rejected("INVALID_REQUEST", "unknown scenario: " + str(scenario))
        if rigor not in RIGORS:
            raise Rejected("INVALID_REQUEST", "unknown rigor: " + str(rigor))
        run_id = "wfat-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        params = {"objective": objective}
        if profile:
            params["profile"] = profile
        result = self.call("prepare", run_id, {
            "platform": self.cfg["platform"],
            "parentRunId": None,
            "target": {"mode": "agent", "id": "agent-team", "version": self._agent_version()},
            "parameters": params,
            "inputSources": [],
            "scenario": scenario,
            "rigor": rigor,
        })
        lock = self.lock(run_id)
        return {
            "runId": run_id,
            "scenario": scenario,
            "rigor": rigor,
            "expandedGraphSha256": lock["execution"]["expandedGraphSha256"],
            "plannedStages": [s["id"] for s in self.plan(run_id)["stages"]],
            "lockSha256": result.get("lockSha256"),
        }

    def start_team(self, team_id, objective, rigor="fast", version="1.0.0"):
        """按团队 id 起父 run，并自动写入 stage map（并行分支 + 预算）。"""
        run_id = "wfat-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        self.call("prepare", run_id, {
            "platform": self.cfg["platform"],
            "parentRunId": None,
            "target": {"mode": "workflow", "id": team_id, "version": version},
            "parameters": {"objective": objective},
            "inputSources": [],
            "scenario": "default",
            "rigor": rigor,
        })
        team_group = pathlib.Path(self.cfg["toolRoot"]) / "team-group"
        pointer = json.loads((team_group / "current.json").read_text(encoding="utf-8-sig"))
        slug = team_id[5:] if team_id.startswith("team-") else team_id
        map_path = team_group / "versions" / pointer["version"] / "workflows" / (slug + ".map.json")
        applied = False
        if map_path.is_file():
            self.set_stage_map(run_id, str(map_path))
            applied = True
        lock = self.lock(run_id)
        return {"runId": run_id, "team": team_id, "rigor": rigor,
                "stageMapApplied": applied,
                "expandedGraphSha256": lock["execution"]["expandedGraphSha256"],
                "plannedStages": [s["id"] for s in self.plan(run_id)["stages"]]}

    def step(self, run_id):
        """推进一格：空闲则 next；已 claim 则回答 work-order 或 peer 指令。"""
        self._budget_guard(run_id)
        st = self.state(run_id)
        active = st.get("activeAttempt")
        if not active:
            self.call("next", run_id, {}, expected_rev=st["stateRevision"])
            st = self.state(run_id)
            active = st.get("activeAttempt")
        if not active:
            return {"kind": "terminal", "status": st["status"], "finalOutput": st.get("finalOutput")}
        stage = self.stage_of(run_id, active["stageId"])
        peers = self._peer_lock()
        worker = stage.get("worker")
        lock = self.lock(run_id)
        is_team = str(lock["selection"].get("agent") or "").endswith("agent-team")
        if is_team and worker != "orchestrator":
            if worker not in peers:
                raise Rejected("UNAUTHORIZED", "worker is not covered by peer-lock: " + str(worker))
            return {"kind": "peer", "stageId": active["stageId"], "worker": worker,
                    "attempt": active["attempt"], "inputSha256": active["inputSha256"]}
        if stage.get("action") == "script":
            code = self.execute_script(run_id)
            st = self.state(run_id)
            return {"kind": "script", "stageId": active["stageId"], "exit": code,
                    "status": st["status"], "detail": st.get("error")}
        wo = {
            "schema": "ai-team-work-order/v1",
            "parentRunId": run_id,
            "activeRunId": run_id,
            "stageId": active["stageId"],
            "attempt": active["attempt"],
            "inputSha256": active["inputSha256"],
            "expectedStateRevision": st["stateRevision"],
            "prompt": stage.get("prompt") or active.get("prompt", ""),
            "outputSchema": stage.get("outputs"),
            "allowedTools": active.get("allowedTools", []),
            "taskSpec": {
                "objective": ((lock.get("input") or {}).get("parameters") or {}).get("objective", ""),
                "outputFormat": stage.get("outputs"),
                "tools": sorted({r.get("key", "") for r in lock.get("resources", [])
                                 if r.get("key", "").split(":", 1)[0]
                                 in {"agent", "workflow", "skill", "pack", "software"}}),
                "boundaries": self._agent_policies(lock),
            },
        }
        wo["workOrderSha256"] = work_order_digest(wo)
        path = self.runs / run_id / "evidence" / ("work-order-" + active["stageId"] + "-" + str(active["attempt"]) + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(wo, ensure_ascii=False, indent=1), encoding="utf-8")
        wo["workOrderPath"] = str(path)
        return {"kind": "work-order", "workOrder": wo}

    def execute_script(self, run_id):
        """script 阶段：由引擎在平台密封环境内执行，驱动只触发不代跑。"""
        done = subprocess.run(
            [sys.executable, "-B", str(self.runner / "cli.py"),
             "--config", str(self.config_path), "--execute", run_id],
            capture_output=True, text=True, encoding="utf-8")
        return done.returncode

    def submit(self, run_id, work_order_path, result_path):
        wo = json.loads(pathlib.Path(work_order_path).read_text(encoding="utf-8"))
        body = json.loads(pathlib.Path(result_path).read_text(encoding="utf-8"))
        if wo.get("parentRunId") != run_id:
            raise Rejected("INVALID_REQUEST", "work-order belongs to another run")
        digest = work_order_digest(wo)
        if digest != wo.get("workOrderSha256"):
            raise Rejected("HASH_MISMATCH", "work-order was modified after it was issued")
        stage_id, attempt = wo["stageId"], wo["attempt"]
        rel = "evidence/%s/%s/output.json" % (stage_id, attempt)
        target = self.runs / run_id / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")
        target.write_bytes(data)
        st = self.state(run_id)
        active = st.get("activeAttempt")
        if not active:
            raise Rejected("STALE_ATTEMPT", "no active attempt for run " + run_id
                           + " (status " + st.get("status", "?") + ")")
        stage = self.stage_of(run_id, stage_id)
        outputs = [{"path": rel, "sha256": sha256_bytes(data), "size": len(data)}]
        gates = self._gate_records(run_id, stage, stage_id, attempt, wo["inputSha256"], outputs)
        if stage_id == "REVIEW":
            blocked = review_gate(body)
            if blocked:
                raise Rejected("REVIEW_BLOCKED", blocked)
        return self.call("submit", run_id, {
            "stageId": stage_id, "attempt": attempt, "inputSha256": wo["inputSha256"],
            "artifacts": active.get("artifacts", []),
            "outputs": outputs,
            "gates": gates,
        }, expected_rev=st["stateRevision"])

    def _gate_records(self, run_id, stage, stage_id, attempt, input_sha, outputs):
        """为声明了 gates 的阶段生产证据记录。

        process 类门禁由 runner 自己的 gate_exec 执行（与引擎同源），证据只登记
        schema/gateId/type/status/executorVersion，不声明 targets；output-schema 类
        只登记 status=pass。引擎在 submit 时会重算并比对，故两者必须同源。
        """
        names = stage.get("gates") or []
        if not names:
            return []
        sys.path.insert(0, str(self.runner))
        from engine import Engine, local_schema  # noqa: PLC0415
        import gate_exec  # noqa: PLC0415

        engine = Engine(self.cfg)
        store = engine.store(run_id)
        plan = self.plan(run_id)
        workflow_root = pathlib.Path(plan["workflowRoot"])
        prefix = "evidence/%s/%s/" % (stage_id, attempt)
        manifest_sha = engine.c.hash(outputs)
        records = []
        for name in names:
            decl = (plan.get("gateDefinitions") or {}).get(name) or {}
            if decl.get("type") == "process":
                identity = {"runId": store.root.name, "stageId": stage_id, "attempt": attempt,
                            "gateId": name, "inputSha256": input_sha,
                            "outputManifestSha256": manifest_sha}
                derived = gate_exec.evaluate(engine.c, store.root, workflow_root, decl, prefix,
                                             name, local_schema, execution_identity=identity)
                status = derived.get("status", "fail")
                evidence = {"schema": "ai-gate-evidence/v1", "gateId": name, "type": "process",
                            "status": status,
                            "executorVersion": derived.get("executorVersion", gate_exec.EXECUTOR_VERSION)}
                if derived.get("reason"):
                    evidence["reason"] = str(derived["reason"])[:300]
            else:
                status = "pass"
                evidence = {"schema": "ai-gate-evidence/v1", "gateId": name,
                            "type": decl.get("type", "file"), "status": "pass",
                            "executorVersion": gate_exec.EXECUTOR_VERSION}
            rel = prefix + "gate-%s.json" % name
            target = self.runs / run_id / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(evidence, ensure_ascii=False, indent=1).encode("utf-8")
            target.write_bytes(data)
            records.append({
                "gateId": name, "status": status,
                "inputSha256": input_sha,
                "outputManifestSha256": manifest_sha,
                "evidence": {"path": rel, "sha256": sha256_bytes(data), "size": len(data)},
            })
        return records

    def set_stage_map(self, run_id, map_path):
        """把编译产物的 stage map 落到 run 目录：分支定义 + 预算 + 评审参数。"""
        data = json.loads(pathlib.Path(map_path).read_text(encoding="utf-8"))
        dst = self.runs / run_id / "team" / "stage-map.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        if data.get("teamBudget"):
            self.set_budget(run_id, data["teamBudget"])
        return str(dst)

    def _stage_map(self, run_id):
        path = self.runs / run_id / "team" / "stage-map.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def fanout(self, run_id):
        """并发 prepare 当前 FANOUT 阶段的全部分支（不同 run 之间并发是安全的）。"""
        st = self.state(run_id)
        active = st.get("activeAttempt")
        if not active:
            raise Rejected("INVALID_REQUEST", "no claimed stage; run step first")
        sid = active["stageId"]
        branches = (self._stage_map(run_id).get("fanout") or {}).get(sid)
        if not branches:
            raise Rejected("INVALID_REQUEST", "not a fanout stage: " + str(sid))
        peers = self._peer_lock()
        agents = (self._stage_map(run_id).get("agents") or {})
        rigor = self.lock(run_id)["execution"]["rigor"]

        def spawn(index, branch):
            worker = branch["worker"]
            agent_id = agents.get(worker, worker)
            if agent_id not in peers:
                raise Rejected("UNAUTHORIZED", "worker not covered by peer-lock: " + str(agent_id))
            version = peers[agent_id]
            child_id = self._child_id(run_id, sid, index)
            if (self.runs / child_id).exists():
                raise Rejected("UNAUTHORIZED", "child run already exists: " + child_id)
            self.call("prepare", child_id, {
                "platform": self.cfg["platform"],
                "parentRunId": run_id,
                "target": {"mode": "agent", "id": agent_id, "version": version},
                "parameters": {"objective": "branch %d of %s (%s)" % (index, sid, branch["stage"])},
                "inputSources": [],
                "rigor": rigor,
            })
            return {"branch": index, "stage": branch["stage"], "worker": worker,
                    "workerVersion": version, "childRunId": child_id}

        children, errors = [], []
        with ThreadPoolExecutor(max_workers=max(1, len(branches))) as pool:
            futures = [pool.submit(spawn, i, b) for i, b in enumerate(branches, 1)]
            for future in as_completed(futures):
                try:
                    children.append(future.result())
                except Exception as exc:  # noqa: BLE001
                    errors.append(str(exc)[:300])
        return {"stageId": sid, "children": sorted(children, key=lambda c: c["branch"]), "errors": errors}

    def complete_fanout(self, run_id):
        """汇总分支终态并提交 FANOUT 阶段；部分失败如实记 partial/failed。"""
        st = self.state(run_id)
        active = st.get("activeAttempt")
        if not active:
            raise Rejected("INVALID_REQUEST", "no active attempt")
        sid = active["stageId"]
        branches = (self._stage_map(run_id).get("fanout") or {}).get(sid)
        if not branches:
            raise Rejected("INVALID_REQUEST", "not a fanout stage: " + str(sid))
        rows, ok = [], 0
        for index, branch in enumerate(branches, 1):
            child_id = self._child_id(run_id, sid, index)
            if not (self.runs / child_id).exists():
                rows.append({"branch": index, "stage": branch["stage"], "worker": branch["worker"],
                             "childRunId": child_id, "childRunLockSha256": "0" * 64,
                             "status": "failed", "error": "child run missing"})
                continue
            cst = self.state(child_id)
            status = "completed" if cst["status"] == "succeeded" else (
                "failed" if cst["status"] == "failed" else "stopped")
            if status == "completed":
                ok += 1
            rows.append({"branch": index, "stage": branch["stage"], "worker": branch["worker"],
                         "childRunId": child_id,
                         "childRunLockSha256": sha256_file(self.runs / child_id / "run-lock.json"),
                         "status": status})
        failed = [r for r in rows if r["status"] != "completed"]
        if failed:
            raise Rejected("BRANCH_NOT_SUCCEEDED",
                           "fanout branches not all completed: "
                           + ", ".join("%s=%s" % (r["childRunId"], r["status"]) for r in failed))
        overall = "ok"
        body = {"schema": "ai-team-fanout/v1", "stageId": sid, "branches": rows, "status": overall}
        rel = "evidence/%s/%s/output.json" % (sid, active["attempt"])
        target = self.runs / run_id / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")
        target.write_bytes(data)
        outputs = [{"path": rel, "sha256": sha256_bytes(data), "size": len(data)}]
        return self.call("submit", run_id, {
            "stageId": sid, "attempt": active["attempt"], "inputSha256": active["inputSha256"],
            "artifacts": active.get("artifacts", []),
            "outputs": outputs,
            "gates": self._gate_records(run_id, self.stage_of(run_id, sid), sid,
                                        active["attempt"], active["inputSha256"], outputs),
        }, expected_rev=st["stateRevision"])

    def review_state(self, run_id):
        """读最近一次 REVIEW 产物：状态、缺陷、缺失证据。"""
        plan = self.plan(run_id)
        if not any(s["id"] == "REVIEW" for s in plan["stages"]):
            raise Rejected("INVALID_REQUEST", "graph has no REVIEW stage")
        state = self.state(run_id)
        attempts = [c.get("attempt") for c in state.get("completed") or [] if c.get("stageId") == "REVIEW"]
        if not attempts:
            # 候选修复：含缺陷的 REVIEW 在 submit 写状态前被 review_gate 拒绝，
            # 该尝试只会落在 activeAttempt，永远不会进入 completed。若不回看
            # 活动尝试，repair 永远读不到 REVIEW 输出（死锁）。
            active = state.get("activeAttempt") or {}
            if active.get("stageId") == "REVIEW" and isinstance(active.get("attempt"), int):
                attempts = [active["attempt"]]
        if not attempts:
            return {"exists": False}
        latest = max(a for a in attempts if isinstance(a, int))
        path = self.runs / run_id / "evidence" / "REVIEW" / str(latest) / "output.json"
        if not path.is_file():
            return {"exists": False}
        body = json.loads(path.read_text(encoding="utf-8"))
        return {"exists": True, "attempt": latest, "status": body.get("status"),
                "defects": body.get("defects") or [], "evidenceMissing": body.get("evidenceMissing") or []}

    def _repair_book(self, run_id):
        path = self.runs / run_id / "team" / "repair.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        return {"rounds": 0, "history": [], "defectStreak": {}}

    def _save_repair_book(self, run_id, book):
        path = self.runs / run_id / "team" / "repair.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")

    def repair(self, run_id):
        """按 REVIEW 缺陷定位上游阶段；返回本轮要重起的阶段，并做两处熔断。

        - 轮次上限：teamBudget.maxRepair（缺省 10）
        - 同一 defectId 连续 repeatLimit 轮未修（缺省 3）即 REPAIR_STUCK
        """
        review = self.review_state(run_id)
        if not review.get("exists"):
            raise Rejected("INVALID_REQUEST", "no REVIEW output yet")
        stage_map = self._stage_map(run_id)
        budget = stage_map.get("teamBudget") or {}
        max_rounds = int(budget.get("maxRepair") or 10)
        repeat_limit = int((stage_map.get("critique") or {}).get("repeatLimit") or 3)
        book = self._repair_book(run_id)
        if book["rounds"] >= max_rounds:
            raise Rejected("REPAIR_EXHAUSTED",
                           "repair rounds %d reached limit %d" % (book["rounds"], max_rounds))
        if review.get("status") == "pass":
            return {"round": book["rounds"], "maxRounds": max_rounds, "targets": {},
                    "reviewStatus": "pass", "note": "review already passed"}
        targets = {}
        for defect in review["defects"]:
            defect_id = str(defect.get("defectId") or "d-unknown")
            streak = int(book["defectStreak"].get(defect_id, 0)) + 1
            book["defectStreak"][defect_id] = streak
            if streak >= repeat_limit:
                self._save_repair_book(run_id, book)
                raise Rejected("REPAIR_STUCK",
                               "defect %s unfixed for %d round(s)" % (defect_id, streak))
            targets.setdefault(str(defect.get("stage")), []).append(defect_id)
        book["rounds"] += 1
        book["history"].append({"round": book["rounds"], "reviewAttempt": review["attempt"],
                                "targets": targets})
        self._save_repair_book(run_id, book)
        return {"round": book["rounds"], "maxRounds": max_rounds, "targets": targets,
                "reviewStatus": review.get("status")}

    def peer(self, run_id, branch=1):
        """为当前 peer 阶段的第 branch 个分支起精确版本子 run。

        D-185: 阶段的 worker 是角色名（如 architect），peer-lock 的键是 agent id
        （如 software-architect），必须经 stage map 的 agents 映射后再查锁与取版本。
        """
        st = self.state(run_id)
        active = st.get("activeAttempt")
        if not active:
            raise Rejected("INVALID_REQUEST", "no claimed stage; run step first")
        stage = self.stage_of(run_id, active["stageId"])
        worker = stage.get("worker")
        if worker == "orchestrator":
            raise Rejected("INVALID_REQUEST", "current stage is an orchestrator stage")
        # 无 stage map（非团队 run）时 worker 本身即 agent id，回退保持旧行为。
        agent_id = self._agent_for_worker(self._stage_map(run_id), worker) or worker
        peers = self._peer_lock()
        if agent_id not in peers:
            raise Rejected("UNAUTHORIZED",
                           "worker %s maps to agent %s, which is not covered by peer-lock"
                           % (worker, agent_id))
        version = peers[agent_id]
        child_id = self._child_id(run_id, stage["id"], branch)
        if (self.runs / child_id).exists():
            raise Rejected("UNAUTHORIZED", "child run already exists for this stage: " + child_id)
        rigor = self.lock(run_id)["execution"]["rigor"]
        self.call("prepare", child_id, {
            "platform": self.cfg["platform"],
            "parentRunId": run_id,
            "target": {"mode": "agent", "id": agent_id, "version": version},
            "parameters": {"objective": "Sub-run for stage " + stage["id"] + " of " + run_id},
            "inputSources": [],
            "rigor": rigor,
        })
        return {"childRunId": child_id, "peerId": agent_id, "peerVersion": version, "rigor": rigor}

    def complete_peer(self, run_id, stage_id, branch=1):
        """子 run 成功后按父阶段 schema 提交，并旁挂交接信封。

        D-186: 父阶段 outputs 以 peer-result.schema.json 结尾时 body 是交接信封；
        否则从子 run 最终产物的 parentOutput 取父阶段 body。信封无论哪种情况都另写
        evidence/<stageId>/<attempt>/peer-envelope.json，随 outputs 一并留证。
        """
        child_id = self._child_id(run_id, stage_id, branch)
        cst = self.state(child_id)
        if cst["status"] != "succeeded":
            raise Rejected("INVALID_REQUEST", "child run is not succeeded: " + cst["status"])
        clock = self.lock(child_id)
        plock = self.lock(run_id)
        parent_rigor = plock["execution"]["rigor"]
        child_rigor = clock["execution"]["rigor"]
        if parent_rigor != child_rigor:
            raise Rejected("VERSION_CONFLICT", "child rigor differs from parent")
        completed = cst.get("completed") or []
        last_outputs = (completed[-1].get("outputs") or []) if completed else []
        rel_final = last_outputs[0]["path"] if last_outputs else ""
        result_sha = sha256_file(self.runs / child_id / rel_final) if rel_final else None
        agent_key = clock["selection"].get("agent") or ""
        peer_id = agent_key.split(":", 1)[1] if ":" in agent_key else agent_key
        resource = next((r for r in clock.get("resources", []) if r.get("key") == agent_key), None)
        peer_version = str(resource["version"]) if resource else ""
        envelope = {
            "schema": "ai-team-handoff/v1",
            "parentRunId": run_id,
            "parentStageId": stage_id,
            "worker": peer_id,
            "peerId": peer_id,
            "peerVersion": peer_version,
            "childRunId": child_id,
            "childRunLockSha256": sha256_file(self.runs / child_id / "run-lock.json"),
            "parentEffectiveRigor": parent_rigor,
            "childEffectiveRigor": child_rigor,
            "rigorInheritance": "inheritedFromParent",
            "resultRef": rel_final or "",
            "status": "completed",
        }
        if result_sha:
            envelope["resultSha256"] = result_sha
        if not envelope["peerVersion"]:
            # 从 agent 资源的 current 指针读精确版本，避免写空串
            agent_root = pathlib.Path(self.cfg["agentRoot"]) / envelope["peerId"]
            pointer = json.loads((agent_root / "current.json").read_text(encoding="utf-8-sig"))
            envelope["peerVersion"] = pointer["version"]
        st = self.state(run_id)
        active = st["activeAttempt"]
        stage = self.stage_of(run_id, stage_id)
        expected = str(stage.get("outputs") or "")
        prefix = "evidence/%s/%s/" % (stage_id, active["attempt"])
        if expected.endswith("peer-result.schema.json"):
            body = envelope
        else:
            child_body = {}
            if rel_final:
                try:
                    child_body = json.loads(
                        (self.runs / child_id / rel_final).read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    child_body = {}
            body = self._extract_parent_output(child_body)
            if body is None:
                raise Rejected("PEER_RESULT_MISSING",
                               "parent stage %s expects %s; child run final output %s "
                               "must carry parentOutput" % (stage_id, expected or "(unspecified)",
                                                            rel_final or "(none)"))
        rel = prefix + "output.json"
        target = self.runs / run_id / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")
        target.write_bytes(data)
        outputs = [{"path": rel, "sha256": sha256_bytes(data), "size": len(data)}]
        envelope_rel = prefix + "peer-envelope.json"
        envelope_target = self.runs / run_id / envelope_rel
        envelope_data = json.dumps(envelope, ensure_ascii=False, indent=1).encode("utf-8")
        envelope_target.write_bytes(envelope_data)
        outputs.append({"path": envelope_rel, "sha256": sha256_bytes(envelope_data),
                        "size": len(envelope_data)})
        return self.call("submit", run_id, {
            "stageId": stage_id, "attempt": active["attempt"], "inputSha256": active["inputSha256"],
            "artifacts": active.get("artifacts", []),
            "outputs": outputs,
            "gates": [],
        }, expected_rev=st["stateRevision"])

    @staticmethod
    def _agent_for_worker(stage_map, worker):
        """D-185: 把阶段 worker（角色名）映射为 peer-lock 的 agent id。"""
        if not isinstance(stage_map, dict):
            return None
        agents = stage_map.get("agents")
        if not isinstance(agents, dict):
            return None
        return agents.get(worker)

    @staticmethod
    def _extract_parent_output(child_body):
        """D-186: 从子 run 最终产物中取名为 parentOutput 的对象。"""
        if not isinstance(child_body, dict):
            return None
        top = child_body.get("parentOutput")
        if isinstance(top, dict):
            return top
        for key in ("findings", "items", "deliverables"):
            rows = child_body.get(key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("parentOutput"), dict):
                    return row["parentOutput"]
        return None

    def close(self, run_id):
        st = self.state(run_id)
        lock = self.lock(run_id)
        plan = self.plan(run_id)
        planned = [s["id"] for s in plan["stages"]]
        completed = [c["stageId"] for c in st.get("completed", [])]
        missing = [s for s in planned if s not in completed]
        peer_rows, problems = [], []
        approvals, approval_problems = self._approvals(run_id, lock)
        problems.extend(approval_problems)
        smap = (self._stage_map(run_id).get("fanout") or {})
        peers = self._peer_lock()
        for stage in plan["stages"]:
            sid = stage["id"]
            if sid in smap:
                count = len(smap[sid])
            elif stage.get("worker") in peers:
                count = self._branches_of(stage)
            else:
                count = 0
            if not count:
                continue
            for branch in range(1, count + 1):
                child_id = self._child_id(run_id, stage["id"], branch)
                if not (self.runs / child_id).exists():
                    problems.append("missing child run: " + child_id)
                    continue
                cst = self.state(child_id)
                if cst["status"] != "succeeded":
                    problems.append("child not succeeded: " + child_id + " (" + cst["status"] + ")")
                peer_rows.append({
                    "stageId": stage["id"], "branch": branch, "peerId": stage["worker"],
                    "childRunId": child_id,
                    "childRunLockSha256": sha256_file(self.runs / child_id / "run-lock.json"),
                    "status": "completed" if cst["status"] == "succeeded" else cst["status"],
                })
        if missing:
            problems.append("uncompleted stages: " + ",".join(missing))
        last = stage_output(self.runs, run_id, "CLOSURE")

        def pick(key, fallback):
            value = last.get(key) if isinstance(last, dict) else None
            return value if isinstance(value, list) and value else fallback

        closure = {
            "schema": "ai-team-closure/v1",
            "scenario": lock["execution"].get("scenario"),
            "expandedGraphSha256": lock["execution"]["expandedGraphSha256"],
            "plannedStages": planned,
            "completedStages": completed,
            "peerRuns": peer_rows,
            "contextSkills": pick("contextSkills", lock["execution"].get("contextSkills", [])),
            "scriptEvidence": pick("scriptEvidence", []),
            "softwareEvidence": pick("softwareEvidence", []),
            "humanApprovals": pick("humanApprovals", approvals),
            "status": "blocked" if problems else "ok",
        }
        payload = json.dumps(closure, sort_keys=True, ensure_ascii=False).encode("utf-8")
        closure["resultSha256"] = sha256_bytes(payload)
        if problems:
            closure["notes"] = "; ".join(problems)
        return closure

    def approve(self, run_id, scope_path, approver="host", ttl_minutes=30):
        """写入一次性审批产物；只绑定本 run 的展开图，不替代 runner 原生 consent。"""
        lock = self.lock(run_id)
        scope_doc = json.loads(pathlib.Path(scope_path).read_text(encoding="utf-8"))
        now = datetime.datetime.now(datetime.timezone.utc)
        approval = {
            "schema": "ai-team-approval/v1",
            "approvalId": "ap-" + uuid.uuid4().hex[:12],
            "parentRunId": run_id,
            "expandedGraphSha256": lock["execution"]["expandedGraphSha256"],
            "stageId": scope_doc.get("stageId") or "CLOSURE",
            "attempt": int(scope_doc.get("attempt") or 1),
            "requestSha256": scope_doc.get("requestSha256")
            or sha256_bytes(json.dumps(scope_doc, sort_keys=True, ensure_ascii=False).encode()),
            "scope": scope_doc.get("scope") or {"action": "unspecified"},
            "approver": approver,
            "approvedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expiresAt": (now + datetime.timedelta(minutes=ttl_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "uses": 0,
            "state": "pending",
        }
        path = self.runs / run_id / "approvals" / (approval["approvalId"] + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(approval, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"approvalId": approval["approvalId"], "path": str(path), "expiresAt": approval["expiresAt"]}

    def _approvals(self, run_id, lock):
        """读取并消费审批：绑错 run、图哈希不符、过期、重复使用一律记问题。"""
        folder = self.runs / run_id / "approvals"
        rows, problems = [], []
        if not folder.is_dir():
            return rows, problems
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for path in sorted(folder.glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc.get("parentRunId") != run_id:
                problems.append("approval bound to another run: " + path.name)
                continue
            if doc.get("expandedGraphSha256") != lock["execution"]["expandedGraphSha256"]:
                problems.append("approval graph mismatch: " + path.name)
                continue
            if str(doc.get("expiresAt", "")) < now:
                problems.append("approval expired: " + path.name)
                continue
            if doc.get("state") == "used" or doc.get("uses"):
                problems.append("approval already consumed: " + path.name)
                continue
            # close 是只读计算：不在这里标记 used，消费由真正执行被批准动作的一方完成。
            rows.append({k: doc.get(k) for k in ("approvalId", "stageId", "attempt", "scope",
                                                 "approver", "approvedAt", "expiresAt", "state")})
        return rows, problems

    def _child_id(self, run_id, stage_id, index=1):
        """子 run 身份：<parent>-<stage>-<branch>。

        v1 的旧 run 用无后缀形式；当 index=1 且旧目录存在、新目录不存在时回退，
        保证历史 run 的 close 仍可读。
        """
        base = run_id + "-" + stage_id.lower()
        if index == 1 and not (self.runs / (base + "-1")).exists() and (self.runs / base).exists():
            return base
        return base + "-" + str(index)

    def _branches_of(self, stage):
        return max(1, int(stage.get("branches") or 1))

    def set_budget(self, run_id, budget):
        """把 stage map 的 teamBudget 落到 run 目录，供 _budget_guard 读取。

        不改 run-lock（那是引擎产物，改它会破坏锁哈希）。
        """
        path = self.runs / run_id / "team" / "budget.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(budget, ensure_ascii=False, indent=1), encoding="utf-8")
        return str(path)

    def _budget_guard(self, run_id):
        """优先读 run 目录的 team/budget.json；回退到 run-lock 的 teamBudget（v1 兼容）。"""
        path = self.runs / run_id / "team" / "budget.json"
        budget = None
        if path.is_file():
            budget = json.loads(path.read_text(encoding="utf-8"))
        if not budget:
            budget = (self.lock(run_id).get("execution") or {}).get("teamBudget")
        if not budget:
            return
        state = self.state(run_id)
        per_stage = int(budget.get("perStage") or 0)
        total = int(budget.get("total") or 0)
        spent = len(state.get("completed") or []) * per_stage
        if total and spent > total:
            raise Rejected("BUDGET_EXCEEDED",
                           "team budget %d exceeded (spent %d at %d completed stage(s))"
                           % (total, spent, len(state.get("completed") or [])))

    def _agent_policies(self, lock):
        key = lock["selection"].get("agent")
        if not key:
            return []
        row = next((r for r in lock.get("resources", []) if r.get("key") == key), None)
        if not row:
            return []
        try:
            manifest = json.loads((pathlib.Path(row["path"]) / "manifest.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return []
        return list(manifest.get("policies") or [])

    def _agent_version(self):
        """D-183 同源修正：target 版本必须与 _peer_lock 读到的版本一致，不得硬编码。"""
        path = pathlib.Path(self.cfg["agentRoot"]) / "agent-team" / "current.json"
        return json.loads(path.read_text(encoding="utf-8-sig"))["version"]

    def _peer_lock(self):
        lock_path = pathlib.Path(self.cfg["agentRoot"]) / "agent-team" / "current.json"
        version = json.loads(lock_path.read_text(encoding="utf-8-sig"))["version"]
        root = pathlib.Path(self.cfg["agentRoot"]) / "agent-team" / "versions" / version
        data = json.loads((root / "peer-lock.json").read_text(encoding="utf-8-sig"))
        return data.get("peers") or {}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("command", choices=["start", "start-team", "step", "submit", "peer", "complete-peer",
                                            "fanout", "complete-fanout", "close", "status", "stop",
                                            "approve", "set-map", "repair", "review"])
    parser.add_argument("--run")
    parser.add_argument("--map")
    parser.add_argument("--scope")
    parser.add_argument("--approver", default="host")
    parser.add_argument("--scenario")
    parser.add_argument("--objective")
    parser.add_argument("--profile")
    parser.add_argument("--rigor", default="balanced")
    parser.add_argument("--team")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--work-order")
    parser.add_argument("--result")
    parser.add_argument("--stage")
    parser.add_argument("--branch", type=int, default=1)
    args = parser.parse_args(argv)

    driver = Driver(args.config)
    try:
        if args.command == "start":
            out = driver.start(args.scenario, args.objective or "", args.rigor, args.profile)
        elif args.command == "start-team":
            out = driver.start_team(args.team, args.objective or "", args.rigor, args.version)
        elif args.command == "step":
            out = driver.step(args.run)
        elif args.command == "submit":
            out = driver.submit(args.run, args.work_order, args.result)
        elif args.command == "peer":
            out = driver.peer(args.run, args.branch)
        elif args.command == "complete-peer":
            out = driver.complete_peer(args.run, args.stage, args.branch)
        elif args.command == "close":
            out = driver.close(args.run)
        elif args.command == "approve":
            out = driver.approve(args.run, args.scope, args.approver)
        elif args.command == "set-map":
            out = {"stageMapPath": driver.set_stage_map(args.run, args.map)}
        elif args.command == "fanout":
            out = driver.fanout(args.run)
        elif args.command == "complete-fanout":
            out = driver.complete_fanout(args.run)
        elif args.command == "review":
            out = driver.review_state(args.run)
        elif args.command == "repair":
            out = driver.repair(args.run)
        elif args.command == "status":
            st = driver.state(args.run)
            out = {"runId": args.run, "status": st["status"],
                   "completed": [c["stageId"] for c in st.get("completed", [])],
                   "activeAttempt": st.get("activeAttempt")}
        else:
            st = driver.state(args.run)
            out = driver.call("stop", args.run, {"reason": "wfat stop"},
                              expected_rev=st["stateRevision"])
    except Rejected as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": str(exc)}}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
