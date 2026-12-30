"""P22：把内核收敛件固化为 tool/wf-kernel/versions/1.0.0（清单+闭包+指针）。"""
import hashlib
import json
import shutil
from pathlib import Path

enc = "utf-8"
SRC = Path(r"<workspace-root>\测试集\4.0.0\kernel")
DST = Path(r"<workspace-root>\tool\wf-kernel\versions\1.0.0")
if DST.exists():
    raise SystemExit("1.0.0 exists")
DST.mkdir(parents=True)

for name in ("kernel.py", "project_state.py"):
    shutil.copy(SRC / name, DST / name)
    hash_src = hashlib.sha256((SRC / name).read_bytes()).hexdigest()
    hash_dst = hashlib.sha256((DST / name).read_bytes()).hexdigest()
    assert hash_src == hash_dst, name

(DST / "manifest.json").write_text(json.dumps({
    "schema": "ai-tool/v1",
    "id": "wf-kernel",
    "displayName": "4.0 unified kernel (selection/state/handoff/dispatch/claim/submit/gates/fanout/peer/status)",
    "version": "1.0.0",
    "entry": "kernel.py",
    "requires": ["project_state.py"],
    "dependencies": {
        "runner": "tool/wf-runner (per-end config)",
        "contracts": "tool/runtime-contracts 1.6.0",
        "teamGroup": "tool/team-group >=1.1.0",
        "agentTeam": "agent/agent-team 1.0.4 peer-lock"
    },
    "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
    "note": "策略文件 policy.json 属平台 runtime 状态（workbuddy/runtime/tmp/4.0.0-p12/policy.json），不随本包冻结"
}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")

(DST / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "wf-kernel", "version": "1.0.0",
    "derivedFrom": "测试集/4.0.0/kernel（P5/P6/P7/K1-K6/K15-K19 收敛，逐字节复制并哈希一致）",
    "reason": "P22 打包发布：内核候选固化为语义化版本。源文件继续留在测试集作为历史快照。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")

(DST / "README.md").write_text("""# wf-kernel 1.0.0

4.0 统一内核（冻结发布态）。

- `run` 选版+状态+交接 · `verify` 独立复算+篡改即拒 · `dispatch/advance/submit` 生命周期
- `pipeline` 线性多阶段（门禁按 plan 声明分派：process/output-schema）
- `team` 团队工作流（fanout 多分支 + peer 子代理 + D-2 守卫 BRANCH_NOT_SUCCEEDED）
- `status` 四问（版本/步骤/阻塞/恢复）· `select` 选版+单来源 · `guard` 写策略（默认拒绝）

统一解释器：workbuddy 管理器环境 host/Scripts/python.exe。
写策略：workbuddy/runtime/tmp/4.0.0-p12/policy.json（默认拒绝，仅声明写区放行）。
""", encoding=enc, newline="\n")

lines = []
for p in sorted(DST.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(DST).as_posix())
(DST / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

cur = Path(r"<workspace-root>\tool\wf-kernel\current.json")
cur.write_text(json.dumps({"version": "1.0.0"}, ensure_ascii=False, indent=1) + "\n",
               encoding=enc, newline="\n")
print(json.dumps({"released": "tool/wf-kernel 1.0.0",
                  "files": sorted(p.name for p in DST.iterdir()),
                  "registry": "未注册（registry 无 tool 类 kind，登记为待补）"},
                 ensure_ascii=False, indent=1))
