"""P5 单测：D-179 work-order 签名口径。

覆盖：
  T1 磁盘原件（无 workOrderPath）签名自洽
  T2 step 返回值形态（含 workOrderPath）签名自洽
  T3 只改 workOrderPath 的值不影响签名
  T4 篡改内容字段仍判 HASH_MISMATCH

不建真实 run：T4 走 submit 的拒绝分支，该分支在读写 run 状态之前触发。
"""
import copy
import json
import pathlib
import shutil
import sys
import tempfile

RELEASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RELEASE))

import wfat_driver as W  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[3]
TMPROOT = pathlib.Path(tempfile.mkdtemp(prefix="wfat-p5-"))
CFG_DATA = json.loads((ROOT / "workbuddy" / "bridge" / "workbuddy-config.json").read_text(encoding="utf-8-sig"))
CFG_DATA.update(platformRoot=str(TMPROOT), runsRoot=str(TMPROOT / "runs"), runner=str(ROOT / "tool" / "wf-runner"), toolRoot=str(ROOT / "tool"), agentRoot=str(ROOT / "agent"))
CONFIG = str(TMPROOT / "workbuddy-config.json")
pathlib.Path(CONFIG).write_text(json.dumps(CFG_DATA), encoding="utf-8")
driver = W.Driver(CONFIG)
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" " + detail if detail else ""))
    if not cond:
        failures.append(name)


def make_work_order():
    wo = {
        "schema": "ai-team-work-order/v1",
        "parentRunId": "wfat-p5-probe",
        "activeRunId": "wfat-p5-probe",
        "stageId": "SYNTHESIS",
        "attempt": 1,
        "inputSha256": "0" * 64,
        "expectedStateRevision": 8,
        "prompt": "合并并行分支的结论，不生成新事实。",
        "outputSchema": "schemas/synthesis.schema.json",
        "allowedTools": [],
        "taskSpec": {
            "objective": "probe",
            "outputFormat": "schemas/synthesis.schema.json",
            "tools": [],
            "boundaries": [],
        },
    }
    wo["workOrderSha256"] = W.work_order_digest(wo)
    return wo


base = make_work_order()

# T1 磁盘原件形态：签发后立即复算必须自洽
check("T1 disk-original", W.work_order_digest(base) == base["workOrderSha256"])

# T2 step 返回形态：注入 workOrderPath 后签名不变
with_path = copy.deepcopy(base)
with_path["workOrderPath"] = str(ROOT / "workbuddy" / "runtime" / "runs" / "wfat-p5-probe" / "evidence" / "work-order-SYNTHESIS-1.json")
check("T2 step-return-with-path", W.work_order_digest(with_path) == base["workOrderSha256"])

# T3 导航字段的值不参与签名
other_path = copy.deepcopy(with_path)
other_path["workOrderPath"] = "/other/work-order.json"
check("T3 path-value-irrelevant", W.work_order_digest(other_path) == base["workOrderSha256"])

# T4 篡改内容字段仍被拒：真实调用 submit，期望 HASH_MISMATCH
tampered = copy.deepcopy(with_path)
tampered["prompt"] = "tampered"
tmp = pathlib.Path(tempfile.mkdtemp(prefix="wfat-p5-"))
try:
    wo_path = tmp / "wo.json"
    result_path = tmp / "result.json"
    wo_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    result_path.write_text(
        json.dumps({"covered": [], "gaps": [], "conflicts": [], "sources": []}),
        encoding="utf-8")
    try:
        driver.submit("wfat-p5-probe", str(wo_path), str(result_path))
        check("T4 tamper-rejected", False, "no rejection")
    except W.Rejected as exc:
        check("T4 tamper-rejected", exc.code == "HASH_MISMATCH", exc.code)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("FAILURES", failures)
shutil.rmtree(TMPROOT, ignore_errors=True)
raise SystemExit(1 if failures else 0)
