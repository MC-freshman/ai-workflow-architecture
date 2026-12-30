"""纠正：还原 1.0.0（git），两处修正发布为 1.0.1。"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

enc = "utf-8"
ROOT = Path(r"<workspace-root>\tool\wf-kernel")
V0 = ROOT / "versions" / "1.0.0"
V1 = ROOT / "versions" / "1.0.1"
FILES = ("kernel.py", "project_state.py")

# 1. 还原 1.0.0 到已提交字节
for name in FILES:
    blob = subprocess.run(["git", "-C", "<workspace-root>", "show", "57c640d2:tool/wf-kernel/versions/1.0.0/" + name],
                          capture_output=True).stdout
    if not blob:
        raise SystemExit("git show failed for " + name)
    (V0 / name).write_bytes(blob)
lines = [hashlib.sha256((V0 / f).read_bytes()).hexdigest() + "  " + f for f in sorted(FILES)]
other = [p for p in sorted(V0.iterdir()) if p.is_file() and p.name not in FILES and p.name != "SHA256SUMS"]
lines += [hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name for p in other]
(V0 / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

# 2. 1.0.1 = 1.0.0 + 两处修正
if V1.exists():
    raise SystemExit("1.0.1 exists")
shutil.copytree(V0, V1)
ps = V1 / "project_state.py"
t = ps.read_text(encoding=enc)
OLD_P = """        if len(state["records"]) > keep:
            state["records"] = state["records"][-keep:]"""
NEW_P = """        if len(state["records"]) > keep:
            overflow = state["records"][:-keep]
            arch = state.setdefault("recordsArchive", [])
            arch.extend(overflow)
            state["recordsArchiveCount"] = len(arch)
            state["records"] = state["records"][-keep:]"""
assert OLD_P in t, "ps anchor"
t = t.replace(OLD_P, NEW_P, 1)
ps.write_text(t, encoding=enc, newline="\n")

k = V1 / "kernel.py"
t = k.read_text(encoding=enc)
OLD_K = """        log.append({"stage": sid, "accepted": sub.get("ok"), "error": sub.get("error")})
        if not sub.get("ok"):"""
NEW_K = """        log.append({"stage": sid, "accepted": sub.get("ok"), "error": sub.get("error")})
        if sid == "REVIEW" and isinstance(body, dict) and body.get("status") == "blocked" \\
                and (body.get("defects") or []):
            _call("stop", run_id, {"reason": "REVIEW_BLOCKED: %d defect(s)" % len(body["defects"])},
                  expected_rev=_rev(runs_root, run_id), end=args.end)
            log.append({"stage": sid, "blocked": "REVIEW_BLOCKED",
                        "defects": [d.get("defectId") for d in body["defects"]]})
            break
        if not sub.get("ok"):"""
assert OLD_K in t, "kernel anchor"
t = t.replace(OLD_K, NEW_K, 1)
k.write_text(t, encoding=enc, newline="\n")

m = json.loads((V1 / "manifest.json").read_text(encoding="utf-8-sig"))
m["version"] = "1.0.1"
(V1 / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n",
                                  encoding=enc, newline="\n")
(V1 / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "wf-kernel", "version": "1.0.1",
    "derivedFrom": "1.0.0",
    "reason": "① records 归档策略（>keep 溢出进 recordsArchive 并计数）；"
              "② 内核 REVIEW blocked 守卫（有缺陷即停父 run，不进 CLOSURE）。1.0.0 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
lines = []
for p in sorted(V1.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(V1).as_posix())
(V1 / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")
(ROOT / "current.json").write_text(json.dumps({"version": "1.0.1"}, ensure_ascii=False, indent=1) + "\n",
                                   encoding=enc, newline="\n")
print(json.dumps({"released": "1.0.1", "restored100": True}, ensure_ascii=False, indent=1))
