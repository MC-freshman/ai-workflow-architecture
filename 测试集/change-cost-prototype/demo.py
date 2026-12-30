#!/usr/bin/env python3
"""A tiny, self-contained prototype for the "small change, small recompute" proposal.

It creates a fake resource version with 6 files, then simulates 5 small changes.
For each change it compares:

  current model: one full SHA256SUMS over all 6 files -> contentManifestSha256
  proposed model: semanticHash over 3 semantic files + a semantic projection
                  of manifest.json; distributionHash over all 6 files

It also demonstrates an incremental hash cache and impact-scoped revalidation.

No file outside a temporary directory is read or written.
Run: python demo.py
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

# What actually affects execution.
SEMANTIC_FILES = {"SKILL.md", "scripts/run.py", "tool-lock.json"}
# What is useful for distribution/audit but does not change a run's behavior.
NON_SEMANTIC_FILES = {"SOURCE.json", "README.md"}
# manifest.json is special: only this projection is semantic.
SEMANTIC_MANIFEST_FIELDS = ("id", "version", "toolLock", "workflows", "runnerWorkflow")

# Which platforms consume which resource files (for impact-scoped revalidation).
PLATFORM_DEPS = {
    "platform-A": {"SKILL.md", "scripts/run.py", "tool-lock.json"},
    "platform-B": {"scripts/run.py", "tool-lock.json"},
}
WORKFLOW_CONSUMERS = {"platform-A", "platform-B"}


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(path: Path, root: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def iter_files(root: Path):
    return sorted(p for p in root.rglob("*") if p.is_file())


def touch(path: Path) -> None:
    """Force a new mtime so the demo cache sees the change."""
    ns = time.time_ns()
    os.utime(path, ns=(ns, ns))


def write_tree(root: Path) -> None:
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(
        "# Demo skill\n\nFollow the protocol.\n", encoding="utf-8"
    )
    (root / "scripts").mkdir()
    (root / "scripts" / "run.py").write_text("print('run')\n", encoding="utf-8")
    (root / "tool-lock.json").write_text(
        json.dumps(
            {
                "schema": "ai-tool-lock/v2",
                "skills": {},
                "workflows": {"demo-flow": "1.0.0"},
                "packs": {},
                "profiles": {},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (root / "SOURCE.json").write_text(
        json.dumps(
            {"source": {"snapshot": "snapshot-2026.08.31"}},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "# Demo\n\nA small resource used by the prototype.\n", encoding="utf-8"
    )
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "id": "demo-skill",
                "version": "1.0.0",
                "displayName": "Demo Skill",
                "toolLock": "tool-lock.json",
                "workflows": ["demo-flow"],
                "runnerWorkflow": "demo-flow",
                "source": {"snapshot": "snapshot-2026.08.31"},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def full_sums(root: Path) -> dict[str, str]:
    return {rel(p, root): sha_file(p) for p in iter_files(root)}


def content_manifest_hash(sums: dict[str, str]) -> str:
    """The current model: hash of a canonical full SHA256SUMS list."""
    lines = [f"{h}  {name}" for name, h in sorted(sums.items())]
    return sha_bytes("\n".join(lines).encode("utf-8"))


def semantic_projection(root: Path) -> dict:
    data = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    return {k: data[k] for k in SEMANTIC_MANIFEST_FIELDS if k in data}


def semantic_hash(root: Path, sums: dict[str, str]) -> str:
    """The proposed model: only execution-affecting files + manifest projection."""
    entries = [f"{sums[name]}  {name}" for name in sorted(SEMANTIC_FILES)]
    projection = semantic_projection(root)
    projection_sha = sha_bytes(
        json.dumps(projection, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    entries.append(f"{projection_sha}  manifest.semantic.json")
    return sha_bytes("\n".join(entries).encode("utf-8"))


class HashCache:
    """Cache keyed by (path, size, mtime_ns). Demo only; production should use
    a git blob or a content hash as the cache key."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, int, int], str] = {}

    def sums(self, root: Path) -> tuple[dict[str, str], list[str]]:
        result: dict[str, str] = {}
        rehashed: list[str] = []
        for path in iter_files(root):
            st = path.stat()
            name = rel(path, root)
            key = (name, st.st_size, st.st_mtime_ns)
            cached = self._cache.get(key)
            if cached is None:
                cached = sha_file(path)
                self._cache[key] = cached
                rehashed.append(name)
            result[name] = cached
        return result, rehashed


def set_json(root: Path, name: str, mutate) -> None:
    path = root / name
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    touch(path)


def run_scenario(name: str, kind: str, mutate, impacted: list[str]):
    with tempfile.TemporaryDirectory(prefix="change-cost-") as td:
        root = Path(td) / "demo-skill-1.0.0"
        write_tree(root)
        cache = HashCache()
        before, _ = cache.sums(root)
        before_cm = content_manifest_hash(before)
        before_sem = semantic_hash(root, before)

        mutate(root)

        after, rehashed = cache.sums(root)
        after_cm = content_manifest_hash(after)
        after_sem = semantic_hash(root, after)
        semantic_rehashed = [n for n in rehashed if n in SEMANTIC_FILES]

        current_mismatch = before_cm != after_cm
        proposed_mismatch = before_sem != after_sem
        current_rehash = f"{len(before)}/{len(before)}"
        proposed_rehash = f"{len(rehashed)}/{len(after)}"
        semantic_rehash = f"{len(semantic_rehashed)}/{len(SEMANTIC_FILES)}"
        return {
            "name": name,
            "kind": kind,
            "current_rehash": current_rehash,
            "current_lock": "MISMATCH" if current_mismatch else "OK",
            "proposed_rehash": proposed_rehash,
            "semantic_rehash": semantic_rehash,
            "semantic_changed": "CHANGED" if proposed_mismatch else "unchanged",
            "proposed_lock": "MISMATCH (correct)" if proposed_mismatch else "OK",
            "impacted": ", ".join(impacted) if impacted else "none",
        }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="change-cost-baseline-") as td:
        root = Path(td) / "demo-skill-1.0.0"
        write_tree(root)
        sums = full_sums(root)
        cm = content_manifest_hash(sums)
        sem = semantic_hash(root, sums)
        print("Demo resource: demo-skill@1.0.0")
        print(f"  files: {len(sums)} (3 semantic + 2 non-semantic + manifest projection)")
        print(f"  current contentManifestSha256 : {cm[:16]}…")
        print(f"  proposed semanticHash         : {sem[:16]}…")
        print(f"  proposed distributionHash     : {cm[:16]}… (same algorithm as current)")
        print("  run-lock: current pins contentManifestSha256; proposed pins semanticHash.")
        print()

    scenarios = [
        (
            "SOURCE.json snapshot label",
            "non-semantic file",
            lambda r: set_json(r, "SOURCE.json", lambda d: d["source"].update({"snapshot": "snapshot-2026.12.10"})),
            [],
        ),
        (
            "README typo",
            "non-semantic file",
            lambda r: ((r / "README.md").write_text("# Demo\n\nA small resource used by the prototype. Fixed typo.\n", encoding="utf-8"), touch(r / "README.md")),
            [],
        ),
        (
            "manifest.displayName",
            "non-semantic field",
            lambda r: set_json(r, "manifest.json", lambda d: d.update({"displayName": "Demo Skill (renamed)"})),
            [],
        ),
        (
            "SKILL.md one line",
            "semantic file",
            lambda r: ((r / "SKILL.md").write_text("# Demo skill\n\nFollow the protocol.\n\nNever bypass the gate.\n", encoding="utf-8"), touch(r / "SKILL.md")),
            ["platform-A"],
        ),
        (
            "manifest.workflows",
            "semantic field",
            lambda r: set_json(r, "manifest.json", lambda d: d.update({"workflows": ["demo-flow", "demo-flow-v2"]})),
            sorted(WORKFLOW_CONSUMERS),
        ),
    ]

    rows = [run_scenario(*s) for s in scenarios]

    print("| 改动 | 类别 | 现行: 重算文件 | 现行: run-lock | 提议: 重算文件 | 提议: 语义文件重算 | 语义哈希 | 提议: run-lock | 受影响平台 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        print(
            f"| {r['name']} | {r['kind']} | {r['current_rehash']} | {r['current_lock']} | "
            f"{r['proposed_rehash']} | {r['semantic_rehash']} | {r['semantic_changed']} | "
            f"{r['proposed_lock']} | {r['impacted']} |"
        )

    print()
    print("读法：")
    print("- 现行模型：任何 1 个文件/字段变化 -> 6/6 全量重算 -> contentManifestSha256 变 -> 钉旧版本的 run-lock 全部失效。")
    print("- 提议模型：非语义改动 -> 只重算 1 个文件，semanticHash 不变，旧 run 继续，0 个平台需要重新验证。")
    print("- 提议模型：语义改动 -> 只重算 1 个文件，semanticHash 变，旧 run 显式拒绝（正确），只有依赖它的平台需要重新验证。")
    print("- manifest.workflows 是语义字段：manifest.json 文件变了 1 次，但语义文件重算 0 次；语义哈希由 manifest 投影变化触发。")
    print()
    print("注意：本原型用 size+mtime 做缓存提示；生产实现应以 git blob 或内容哈希为缓存键。")
    print("本原型只在系统临时目录里创建/修改文件，不读写 <workspace-root> 的生产版本目录。")


if __name__ == "__main__":
    main()