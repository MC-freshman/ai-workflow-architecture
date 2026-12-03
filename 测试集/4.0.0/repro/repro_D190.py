"""D-190 最小复现：memory-check 不检出未登记进 index 的额外页面。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, parse_out, run_kernel, sha  # noqa: E402


def main(argv):
    out = parse_out(argv)
    base = Path(out) / "D190"
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    page = root / "global.md"
    page.write_text("# global\n", encoding="utf-8")
    (root / "index.json").write_text(json.dumps({
        "schema": "ai-memory-index/v1",
        "pages": [{"path": "global.md", "sha256": sha(page)}],
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    orphan = root / "notes" / "orphan.md"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_text("not in index\n", encoding="utf-8")
    proc = run_kernel(["memory-check", "--memory-root", str(root)])
    try:
        result = json.loads(proc.stdout)
    except Exception:  # noqa: BLE001
        result = None
    return emit("D-190", (result or {}).get("status") == "OK", {
        "memoryRoot": str(root), "orphan": str(orphan), "orphanSha256": sha(orphan),
        "returncode": proc.returncode, "status": (result or {}).get("status"),
        "stdout": proc.stdout[-400:], "stderr": proc.stderr[-300:],
        "expectation": "盘面存在但 index 未登记的页面应报 INDEX_MISMATCH",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
