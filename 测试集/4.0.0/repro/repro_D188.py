"""D-188 最小复现：project_state 未校验项目 id，../ 或绝对路径可越出状态根。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import emit, load_project_state, parse_out  # noqa: E402


def main(argv):
    out = parse_out(argv)
    ps, ps_path = load_project_state()
    base = Path(out) / "D188"
    root = base / "root"
    root.mkdir(parents=True, exist_ok=True)
    ps.set_root(str(root))
    probes = [
        ("relative", "../escape-relative"),
        ("absolute", str((base / "escape-absolute").resolve())),
        ("dotdot", ".."),
    ]
    rows = []
    for label, pid in probes:
        created = None
        try:
            ps.init(pid, "doubao")
            created = (root / pid / "state.json").resolve()
            if not created.is_file():
                created = (root / pid).resolve() / "state.json"
            created = created.is_file()
        except ps.Reject as exc:
            rows.append({"probe": label, "projectId": pid, "rejectCode": exc.code, "created": False})
            continue
        rows.append({"probe": label, "projectId": pid, "created": bool(created),
                     "statePath": str((root / pid / "state.json").resolve())})
    return emit("D-188", any(r.get("created") for r in rows), {
        "stateRoot": str(root), "projectState": str(ps_path),
        "probes": rows,
        "expectation": "项目 id 含 ../、绝对路径或 .. 时应被拒，不得在状态根之外创建 state.json",
    })


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
