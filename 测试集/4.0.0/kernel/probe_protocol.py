"""定位 objective 异常：直接跑协议校验，把 ValidationError 的 message/path 打出来。"""
import json
import sys

sys.path.insert(0, r"<workspace-root>\tool\wf-runner\versions\0.13.3")
from runtime_core import Contracts  # noqa: E402
from jsonschema.exceptions import ValidationError  # noqa: E402

CONTRACTS = r"<workspace-root>\tool\runtime-contracts\versions\1.6.0"
SCANNER = r"<workspace-root>\tool\repo-lint\versions\0.7.2"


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
    contracts = Contracts(CONTRACTS, SCANNER)
    cases = {
        "ascii_ok": "kernel advance probe",
        "ascii_bad": "kernel submit probe",
        "cjk": "为过滤广告项目实现规则行归一并通过断言",
    }
    out = {}
    for name, objective in cases.items():
        req = request_with(objective)
        try:
            contracts.validate("protocol", req)
            out[name] = {"ok": True}
        except ValidationError as exc:
            out[name] = {"ok": False, "message": exc.message,
                         "path": list(exc.absolute_path),
                         "validator": exc.validator}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:200]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
