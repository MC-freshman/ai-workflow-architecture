# -*- coding: utf-8 -*-
"""Deterministic SHA256SUMS sealing, verification, and safe path utilities."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional


class SealError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_rel_posix(rel: str) -> str:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or ":" in rel:
        raise SealError("INVALID_REQUEST", f"Unsafe relative path: {rel!r}")
    parts = PurePosixPath(rel).parts
    if any(p in ("", ".", "..") for p in parts):
        raise SealError("INVALID_REQUEST", f"Path traversal rejected: {rel!r}")
    return "/".join(parts)


def assert_unlinked_under(root: Path, rel: str) -> Path:
    safe_rel = validate_rel_posix(rel)
    resolved_root = root.resolve()
    cur = root
    for part in safe_rel.split("/"):
        cur = cur / part
        if cur.is_symlink():
            raise SealError("HASH_MISMATCH", f"Symlink forbidden inside sealed root: {safe_rel}")
    resolved = cur.resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise SealError("HASH_MISMATCH", f"Path escapes root: {safe_rel}") from exc
    return cur


def _write_bytes_lf(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp." + str(os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        if path.exists():
            os.chmod(str(path), stat.S_IWRITE | stat.S_IREAD)
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def render_sha256sums(root: Path, exclude: Optional[Iterable[str]] = None) -> bytes:
    """Compute SHA256SUMS bytes covering every file under root except SHA256SUMS & exclude."""
    excluded = {"SHA256SUMS"} | {validate_rel_posix(x) for x in (exclude or ())}
    if root.is_symlink():
        raise SealError("HASH_MISMATCH", f"Root itself must not be a symlink: {root}")
    rows: list[str] = []
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for d in list(dirnames):
            if (dp / d).is_symlink():
                raise SealError("HASH_MISMATCH", f"Symlink directory forbidden inside root: {(dp / d).relative_to(root).as_posix()}")
        for fn in sorted(filenames):
            fp = dp / fn
            if fp.is_symlink():
                raise SealError("HASH_MISMATCH", f"Symlink file forbidden inside root: {fp.relative_to(root).as_posix()}")
            rel = fp.relative_to(root).as_posix()
            if rel in excluded or rel.endswith(".pyc"):
                continue
            rows.append(f"{sha256_file(fp)}  {rel}")
    rows.sort(key=lambda r: r.split("  ", 1)[1])
    return ("\n".join(rows) + ("\n" if rows else "")).encode("utf-8")


def seal_root(root: Path, exclude: Optional[Iterable[str]] = None) -> tuple[str, bool]:
    """Write SHA256SUMS atomically (only when bytes changed). Returns (64-hex fingerprint, changed)."""
    new_bytes = render_sha256sums(root, exclude=exclude)
    sums_path = root / "SHA256SUMS"
    changed = True
    if sums_path.is_file() and not sums_path.is_symlink():
        if sums_path.read_bytes() == new_bytes:
            changed = False
    if changed:
        _write_bytes_lf(sums_path, new_bytes)
    return sha256_bytes(new_bytes), changed


def verify_seal(root: Path, exclude: Optional[Iterable[str]] = None) -> tuple[bool, list[str]]:
    """Bidirectionally verify SHA256SUMS on disk. Returns (ok, error_messages)."""
    sums_path = root / "SHA256SUMS"
    if not sums_path.is_file() or sums_path.is_symlink():
        return False, ["SHA256SUMS missing or symlink"]
    excluded = {"SHA256SUMS"} | {validate_rel_posix(x) for x in (exclude or ())}
    listed: dict[str, str] = {}
    errors: list[str] = []
    for lineno, line in enumerate(sums_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            continue
        if "  " not in line:
            errors.append(f"SHA256SUMS malformed line {lineno}")
            continue
        digest, rel = line.split("  ", 1)
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            errors.append(f"SHA256SUMS bad digest at line {lineno}")
            continue
        try:
            rel = validate_rel_posix(rel)
        except SealError as exc:
            errors.append(exc.message)
            continue
        if rel in excluded:
            errors.append(f"SHA256SUMS must not list excluded file: {rel}")
            continue
        if rel in listed:
            errors.append(f"SHA256SUMS duplicate entry: {rel}")
            continue
        listed[rel] = digest
    actual: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for d in list(dirnames):
            if (dp / d).is_symlink():
                errors.append(f"symlink directory: {(dp / d).relative_to(root).as_posix()}")
        for fn in sorted(filenames):
            fp = dp / fn
            rel = fp.relative_to(root).as_posix()
            if rel in excluded or rel.endswith(".pyc"):
                continue
            if fp.is_symlink():
                errors.append(f"symlink file: {rel}")
                continue
            actual.add(rel)
    for missing in sorted(set(listed) - actual):
        errors.append(f"listed file missing: {missing}")
    for extra in sorted(actual - set(listed)):
        errors.append(f"unlisted file: {extra}")
    for rel in sorted(set(listed) & actual):
        if sha256_file(root / rel) != listed[rel]:
            errors.append(f"hash mismatch: {rel}")
    return not errors, errors


def read_fingerprint(root: Path) -> Optional[str]:
    sums_path = root / "SHA256SUMS"
    if not sums_path.is_file() or sums_path.is_symlink():
        return None
    return sha256_file(sums_path)


def audit_sha12(full_sha256: str) -> str:
    return full_sha256[:12].lower()


def seal_tree_bottom_up(root: Path, subroots: Iterable[Path], exclude: Optional[Iterable[str]] = None) -> tuple[str, list[dict]]:
    """Reseal subroots first, then root as final commit point."""
    changed_rows: list[dict] = []
    # Deepest subroots first
    ordered = sorted({p.resolve() for p in subroots}, key=lambda p: len(p.parts), reverse=True)
    for sub in ordered:
        fp, changed = seal_root(sub)
        if changed:
            rel = sub.relative_to(root.resolve()).as_posix() + "/SHA256SUMS"
            changed_rows.append({"action": "write", "path": rel, "sha256": fp})
    root_fp, root_changed = seal_root(root, exclude=exclude)
    if root_changed:
        changed_rows.append({"action": "write", "path": "SHA256SUMS", "sha256": root_fp})
    return root_fp, changed_rows
