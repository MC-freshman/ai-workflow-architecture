"""D-4 定位：真实路径第一道关是 Contracts.read（strict_load + canonical）。

分别在内存与文件两种形态下测三种 objective，看哪一步开始拒绝。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"<workspace-root>\tool\wf-runner\versions\0.13.3")
from runtime_core import Contracts, Rejected  # noqa: E402

CONTRACTS = r"<workspace-root>\tool\runtime-contracts\versions\1.6.0"
SCANNER = r"<workspace-root>\tool\repo-lint\versions\0.7.2"
TMP = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-d4")
CASES = {
    "ascii_ok": "kernel advance probe",
    "ascii_bad": "kernel submit probe",
    "cjk": "为过滤广告项目实现规则行归一并通过断言",
}


def request_with(objective):
    return {
        "schemaVersion": "ai-run-protocol/v1.2",
        "kind": "request",
        "operation": "prepare",
        "runId": "probe-0001",
        "requestId": "prepare-probe-0001",
        "idempotencyKey": "prepare-probe-0001",
        "payload": {
            "platform": "workbuddy",
            "parentRunId": None,
            "target": {"mode": "workflow", "id": "se-pipeline", "version": "1.3.0"},
            "parameters": {"objective": objective},
            "inputSources": [],
            "rigor": "fast",
        },
    }


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    contracts = Contracts(CONTRACTS, SCANNER)
    out = {}
    for name, objective in CASES.items():
        body = request_with(objective)
        path = TMP / (name + ".json")
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8", newline="\n")
        row = {}
        try:
            contracts.canonical(body)
            row["canonical"] = "ok"
        except Exception as exc:  # noqa: BLE001
            row["canonical"] = type(exc).__name__ + ": " + str(exc)[:120]
        try:
            contracts.read(path)
            row["read"] = "ok"
        except Rejected as exc:
            row["read"] = "Rejected(" + exc.code + "): " + str(exc)[:160]
        except Exception as exc:  # noqa: BLE001
            row["read"] = type(exc).__name__ + ": " + str(exc)[:160]
        try:
            contracts.validate("protocol", body)
            row["validate"] = "ok"
        except Exception as exc:  # noqa: BLE001
            row["validate"] = type(exc).__name__ + ": " + str(exc)[:160]
        out[name] = row
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
