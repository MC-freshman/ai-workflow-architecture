"""D-191 最小复现：memory-check 在 index pages 结构错误时抛 AttributeError。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, parse_out, run_kernel  # noqa: E402


def main(argv):
    out = parse_out(argv)
    base = Path(out) / "D191"
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.json").write_text(json.dumps({
        "schema": "ai-memory-index/v1",
        "pages": {"global.md": "not-a-list"},
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    proc = run_kernel(["memory-check", "--memory-root", str(root)])
    crashed = "Traceback" in (proc.stderr or "")
    try:
        parsed = json.loads(proc.stdout)
    except Exception:  # noqa: BLE001
        parsed = None
    return emit("D-191", crashed or parsed is None, {
        "memoryRoot": str(root), "returncode": proc.returncode,
        "stdout": proc.stdout[-400:], "stderr": proc.stderr[-800:],
        "traceback": crashed, "jsonParsed": parsed is not None,
        "expectation": "结构错误的 index 应结构化拒绝，不应抛栈",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
