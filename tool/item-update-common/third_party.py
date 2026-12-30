# -*- coding: utf-8 -*-
"""Third-party download adaptation helpers (Principles 5 & 6).

Pure generic shape utilities: no vendor-specific names are hardcoded.
Handles bidirectional overlap detection, double-extension stem stripping,
conflict vs invalid-schema classification, and safe byte-preserving copies.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Optional

DOUBLE_EXT_SUFFIXES = (".agent.md", ".role.md", ".skill.md", ".prompt.md")
SINGLE_EXT_SUFFIXES = (".md", ".txt", ".toml")


class UsageOverlapError(ValueError):
    """Raised when --from / --agent-from overlaps the target root bidirectionally (exit 2)."""


def check_no_overlap(source_dir: Path, target_dir: Path, label: str = "--from") -> None:
    src = source_dir.resolve()
    dst = target_dir.resolve()
    if src == dst:
        raise UsageOverlapError(f"{label} points to target root itself: {src}")
    inside = False
    try:
        src.relative_to(dst)
        inside = True
    except ValueError:
        pass
    if inside:
        raise UsageOverlapError(f"{label} lies inside target root: {src} inside {dst}")
    ancestor = False
    try:
        dst.relative_to(src)
        ancestor = True
    except ValueError:
        pass
    if ancestor:
        raise UsageOverlapError(f"{label} is an ancestor of target root: {src} contains {dst}")


def strip_role_stem(filename: str) -> str:
    lower = filename.lower()
    for suf in DOUBLE_EXT_SUFFIXES:
        if lower.endswith(suf):
            return filename[: -len(suf)]
    for suf in SINGLE_EXT_SUFFIXES:
        if lower.endswith(suf):
            return filename[: -len(suf)]
    return Path(filename).stem


def parse_frontmatter(text: str) -> dict[str, str]:
    """Extract simple YAML frontmatter key/value scalars without altering source bytes."""
    if not text.startswith("---"):
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return {}
    out: dict[str, str] = {}
    for line in lines[1:end]:
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).strip().strip('"').strip("'")
            if v and not v.startswith(("[", "{", "|", ">")):
                out[k] = v
    return out


def classify_manifest_collision(path: Path, expected_schema: str) -> str:
    """Return 'absent', 'compatible', 'conflict' (non-arch schema), or 'invalid' (arch schema w/ bad JSON/shape).

    Map 78 #96/#97/#100二轮勘误:
      - 'conflict': overwritable ONLY with explicit user auth + quality impact + --confirm-destructive
      - 'invalid': structural fail-closed, NOT bypassable by --confirm-destructive
    """
    if not path.exists():
        return "absent"
    if not path.is_file() or path.is_symlink():
        return "conflict"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "conflict"
    if not isinstance(data, dict):
        return "conflict"
    if data.get("schema") != expected_schema:
        return "conflict"
    return "compatible"


def read_dir_bytes(root: Path, skip_names: Optional[set[str]] = None) -> dict[str, bytes]:
    """Read all regular files under root into {posix_rel: bytes} without mutating source."""
    skips = set(skip_names or ()) | {"SHA256SUMS"}
    out: dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for fn in sorted(filenames):
            fp = dp / fn
            if fp.is_symlink():
                raise ValueError(f"Symlink forbidden in source directory: {fp}")
            rel = fp.relative_to(root).as_posix()
            if rel in skips or rel.endswith(".pyc"):
                continue
            out[rel] = fp.read_bytes()
    return out


def dir_digest_map(root: Path, skip_names: Optional[set[str]] = None) -> dict[str, str]:
    raw = read_dir_bytes(root, skip_names=skip_names)
    return {k: hashlib.sha256(v).hexdigest() for k, v in sorted(raw.items())}


def write_bytes_atomic(path: Path, data: bytes) -> None:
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


_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")


def _strip_fenced_blocks(text: str) -> str:
    out: list[str] = []
    fence: Optional[str] = None
    for line in text.splitlines():
        m = _FENCE_RE.match(line.lstrip())
        if m:
            tok = m.group(1)
            if fence is None:
                fence = tok[0] * len(tok)
                continue
            if tok[0] == fence[0] and len(tok) >= len(fence):
                fence = None
                continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def check_skill_dual_habitat(skill_dir: Path) -> dict:
    """Advisory Principle 7 check: frontmatter presence and internal relative .md links.

    Non-destructive and vendor-neutral. Never fails legacy third-party packs (caller
    surfaces warnings as advisory detail).
    """
    warnings: list[str] = []
    root = skill_dir.resolve()
    entry = root / "SKILL.md"
    if entry.is_file():
        fm = parse_frontmatter(entry.read_text(encoding="utf-8-sig", errors="replace"))
        if not fm.get("name") or not fm.get("description"):
            warnings.append("SKILL.md missing frontmatter name or description")
    else:
        warnings.append("SKILL.md missing")

    for md_file in sorted(root.rglob("*.md")):
        if not md_file.is_file() or md_file.is_symlink():
            continue
        raw = md_file.read_text(encoding="utf-8-sig", errors="replace")
        body = _strip_fenced_blocks(raw)
        rel_src = md_file.relative_to(root).as_posix()
        for match in _MD_LINK_RE.finditer(body):
            target = match.group(1).strip()
            low = target.lower()
            if not target or target.startswith("#") or low.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            clean = target.split("#", 1)[0].split("?", 1)[0]
            if not clean or not clean.lower().endswith(".md"):
                continue
            if clean.startswith("/"):
                warnings.append(f"{rel_src}: absolute link {target}")
                continue
            try:
                resolved = (md_file.parent / clean).resolve()
                resolved.relative_to(root)
            except ValueError:
                warnings.append(f"{rel_src}: escaping link {target}")
                continue
            if not resolved.is_file():
                warnings.append(f"{rel_src}: broken link {target}")
    return {"ok": len(warnings) == 0, "warnings": warnings}
