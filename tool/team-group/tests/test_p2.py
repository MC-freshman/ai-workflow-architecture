"""P2 单测：编译器纯函数性、结构正确、非法团队被拒。"""
import copy
import pathlib
import sys

RELEASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RELEASE))

import compile_team as C  # noqa: E402

TEAM = RELEASE / "teams" / "sw-dev.yaml"
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" " + detail if detail else ""))
    if not cond:
        failures.append(name)


base = C.load_team(TEAM)
r1 = C.compile_team(base)
r2 = C.compile_team(copy.deepcopy(base))

check("T1 deterministic", r1["compiledSha256"] == r2["compiledSha256"], r1["compiledSha256"][:12])
check("T1 workflow-equal", r1["workflow"] == r2["workflow"])

wf = r1["workflow"]
map_ = r1["map"]

check("T2 stage-count", len(wf["stages"]) == 7, str(len(wf["stages"])))
check("T2 fanout-count", len(map_["fanout"]) == 2, str(list(map_["fanout"])))
check("T2 roles", wf["roles"] == ["orchestrator", "research", "product", "architect", "implement", "audit"], str(wf["roles"]))
check("T2 required-stages", wf["requiredStages"] == ["INTAKE", "CLOSURE"], str(wf["requiredStages"]))
check("T2 default-scenario", wf["defaultScenario"] == "default")

ids = [s["id"] for s in wf["stages"]]
check("T2 order", ids == ["INTAKE", "FANOUT_1", "SYNTHESIS", "ARCHITECT", "FANOUT_2", "REVIEW", "CLOSURE"], str(ids))

f1 = map_["fanout"]["FANOUT_1"]
check("T3 fanout1-branches", [b["stage"] for b in f1] == ["RESEARCH", "SPEC"], str(f1))
check("T3 fanout1-workers", [b["worker"] for b in f1] == ["research", "product"], str([b["worker"] for b in f1]))

review = next(s for s in wf["stages"] if s["id"] == "REVIEW")
check("T4 review-gate", review.get("gates") == ["gate-review"], str(review.get("gates")))
check("T4 review-repair", review.get("onFail") == "repair" and review.get("maxIterations") == 10,
      str((review.get("onFail"), review.get("maxIterations"))))
check("T4 gate-def", wf["gateDefinitions"]["gate-review"]["type"] == "output-schema")

check("T5 budget-map", map_["teamBudget"]["maxRepair"] == 10)
check("T5 canwrite", map_["canWrite"] == {"research": False, "product": False, "architect": False,
                                          "implement": True, "audit": False}, str(map_["canWrite"]))

# T6 非法：worker 未声明角色
bad = copy.deepcopy(base)
bad["stages"]["INTAKE"]["worker"] = "nobody"
try:
    C.validate(bad)
    check("T6 reject-unknown-role", False, "no error")
except SystemExit as exc:
    check("T6 reject-unknown-role", "undeclared role" in str(exc), str(exc)[:60])

# T7 非法：schema 缺 roles
bad2 = copy.deepcopy(base)
bad2.pop("roles")
try:
    C.validate(bad2)
    check("T7 reject-schema", False, "no error")
except SystemExit as exc:
    check("T7 reject-schema", "schema violations" in str(exc), str(exc)[:60])

print("FAILURES", failures)
raise SystemExit(1 if failures else 0)
