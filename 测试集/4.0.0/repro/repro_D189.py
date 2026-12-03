"""D-189 最小复现：memory-check 的 index 路径 ../ 或绝对路径会读取库外文件。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, parse_out, run_kernel, sha  # noqa: E402


def write_index(root, page_path, digest):
    (root / "index.json").write_text(json.dumps({
        "schema": "ai-memory-index/v1",
        "pages": [{"path": page_path, "sha256": digest}],
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(argv):
    out = parse_out(argv)
    base = Path(out) / "D189"
    root = base / "memory"
    root.mkdir(parents=True, exist_ok=True)
    outside = base / "outside-secret.txt"
    outside.write_text("outside-but-readable", encoding="utf-8")
    digest = sha(outside)
    probes = []
    for label, page_path in [("relative", "../outside-secret.txt"), ("absolute", str(outside.resolve()))]:
        write_index(root, page_path, digest)
        proc = run_kernel(["memory-check", "--memory-root", str(root)])
        try:
            result = json.loads(proc.stdout)
        except Exception:  # noqa: BLE001
            result = None
        probes.append({"probe": label, "pagePath": page_path,
                       "returncode": proc.returncode,
                       "status": (result or {}).get("status"),
                       "stdout": proc.stdout[-400:], "stderr": proc.stderr[-300:]})
    reproduced = any(p["status"] == "OK" for p in probes)
    return emit("D-189", reproduced, {
        "memoryRoot": str(root), "outside": str(outside), "outsideSha256": digest,
        "probes": probes,
        "expectation": "index 路径 resolve 后必须仍在 memory root 内；越界应拒绝",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
