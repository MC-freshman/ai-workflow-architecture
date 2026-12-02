import copy
import pathlib
import re
import sys

RELEASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RELEASE))

import compile_team as C

TEAMS = [
    "wfat-architecture-review",
    "wfat-llm-app",
    "wfat-tech-research",
    "wfat-data-science",
    "wfat-security-audit",
    "wfat-game-production",
]
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (" " + detail if detail in ("", None) else str(detail)))
    if not condition:
        failures.append(name)


for team_id in TEAMS:
    team = C.load_team(RELEASE / "teams" / (team_id + ".yaml"))
    first = C.compile_team(team)
    second = C.compile_team(copy.deepcopy(team))
    check(team_id + ":deterministic", first["compiledSha256"] == second["compiledSha256"])
    check(team_id + ":display", first["map"]["teamDisplayName"].startswith("wfat ") and first["map"]["teamDisplayName"].endswith("专家团"))
    check(team_id + ":cn-roles", all(re.search(r"[\u4e00-\u9fff]", value) for value in first["map"]["roleDisplayNames"].values()))
    check(team_id + ":agents", all(agent in first["map"]["agents"].values() for agent in [role["agent"] for role in team["roles"]]))
    check(team_id + ":required", first["workflow"]["requiredStages"] == ["INTAKE", "CLOSURE"])
    check(team_id + ":fanout", len(first["map"]["fanout"]) >= 1)

print("FAILURES", failures)
raise SystemExit(1 if failures else 0)
