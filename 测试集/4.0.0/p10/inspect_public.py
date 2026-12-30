"""侦察公开仓导出机制与既有版本面，确定本次可安全同步的范围。"""
import json
from pathlib import Path

P = Path(r"<workspace-root>\workbuddy\runtime\tmp\github-public")
enc = "utf-8-sig"

# 1 EXPORT-MANIFEST 结构
em = json.loads((P / "EXPORT-MANIFEST.json").read_text(encoding=enc))
print("EXPORT-MANIFEST keys:", list(em.keys())[:8])
for k, v in em.items():
    if isinstance(v, list):
        print(" ", k, "len=", len(v), "sample=", json.dumps(v[0], ensure_ascii=False)[:120] if v else "-")
    elif isinstance(v, dict):
        print(" ", k, "dict keys:", list(v.keys())[:8])

# 2 PUBLICATION-BOUNDARY 头部
b = (P / "PUBLICATION-BOUNDARY.md").read_text(encoding="utf-8", errors="replace")
print("--- boundary head ---")
print("\n".join(b.splitlines()[:14]))

# 3 REPOSITORY-SHA256SUMS 格式
s = (P / "REPOSITORY-SHA256SUMS").read_text(encoding="utf-8", errors="replace").splitlines()
print("--- sums lines:", len(s), "sample:", s[0][:120] if s else "-")

# 4 provenance 里是否涉及 tool 仓（repo-lint/wf-runner/team-group/_gateway）
pv = (P / "PUBLIC-RELEASE-PROVENANCE.json").read_text(encoding=enc)
for key in ("repo-lint", "wf-runner", "team-group", "_gateway", "wf-kernel"):
    print("provenance mentions", key, ":", key in pv)

# 5 公开仓现存的各 tool 版本
for repo, sub in (("tool/wf-runner", "versions"), ("tool/repo-lint", "versions"),
                  ("tool/team-group", "versions"), ("software/_gateway", "versions"),
                  ("tool/wf-kernel", None)):
    d = P / repo / sub if sub else P / repo
    if d.is_dir():
        print(repo, "->", sorted(x.name for x in d.iterdir())[-6:])
    else:
        print(repo, "MISSING")
