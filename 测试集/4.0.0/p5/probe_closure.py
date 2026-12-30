"""P5 ② 实算探针：用真实 Contracts/Scanner 在两端各解析一次业务工作流，比对闭包。

只读：不写 run 目录、不改任何配置。
"""
import hashlib
import json
import sys

RUNNER = r"<workspace-root>\tool\wf-runner\versions\0.13.3"
sys.path.insert(0, RUNNER)

from runtime_core import Contracts, Rejected  # noqa: E402
from resolution import Resolver  # noqa: E402

TOOL_ROOT = r"<workspace-root>\tool"
AGENT_ROOT = r"<workspace-root>\agent"

ENDS = [
    {
        "end": "codex",
        "contracts": r"<workspace-root>\tool\runtime-contracts\versions\1.6.0",
        "scanner": r"<workspace-root>\tool\repo-lint\versions\0.7.0",
        "bridge": r"<workspace-root>\codex\bridge\bridge.json",
        "runner": r"<workspace-root>\tool\wf-runner\versions\0.13.1",
    },
    {
        "end": "workbuddy",
        "contracts": r"<workspace-root>\tool\runtime-contracts\versions\1.6.0",
        "scanner": r"<workspace-root>\tool\repo-lint\versions\0.7.2",
        "bridge": r"<workspace-root>\workbuddy\bridge\bridge.json",
        "runner": r"<workspace-root>\tool\wf-runner\versions\0.13.3",
    },
]


def probe(spec, ident):
    out = {"end": spec["end"], "ident": ident}
    try:
        contracts = Contracts(spec["contracts"], spec["scanner"])
        resolver = Resolver(contracts, TOOL_ROOT, AGENT_ROOT, spec["bridge"], spec["runner"], None, None)
        selected, source = resolver.choose("workflow", ident)
        out["selected"] = {"kind": selected[0], "ident": selected[1], "version": selected[2]}
        out["sourceKind"] = (source or {}).get("kind")
        try:
            resolver.resolve(selected, source)
            closure = sorted("%s:%s@%s" % key for key in resolver.scanner.closure(selected))
            out["closureCount"] = len(closure)
            out["businessClosureSha256"] = hashlib.sha256(
                "\n".join(closure).encode("utf-8")).hexdigest()
            out["closureSample"] = closure[:5]
        except Rejected as exc:
            out["resolveRejected"] = {"code": exc.code, "message": exc.message}
        except Exception as exc:  # noqa: BLE001
            out["resolveError"] = type(exc).__name__ + ": " + str(exc)[:200]
    except Rejected as exc:
        out["chooseRejected"] = {"code": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001
        out["error"] = type(exc).__name__ + ": " + str(exc)[:200]
    return out


def main():
    idents = ["se-pipeline", "expert-task"]
    groups = []
    for ident in idents:
        results = [probe(spec, ident) for spec in ENDS]
        hashes = [r.get("businessClosureSha256") for r in results]
        groups.append({
            "ident": ident,
            "ends": results,
            "sameBusinessClosure": bool(hashes[0]) and hashes[0] == hashes[1],
        })
    summary = {
        "samples": groups,
        "allSame": all(g["sameBusinessClosure"] for g in groups),
        "engineDiff": {
            "runner": [spec["runner"].rsplit("\\", 1)[-1] for spec in ENDS],
            "scanner": [spec["scanner"].rsplit("\\", 1)[-1] for spec in ENDS],
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
