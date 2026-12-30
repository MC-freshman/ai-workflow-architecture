# -*- coding: utf-8 -*-
"""Deterministic AST single-file builder and strict SHA256SUMS sealer (Map 103 PA.0).

Dev-time shared tool under tool/item-update-common/. Never imported at runtime by
any generated artifact, never imports or executes target src/ modules, never reads
or modifies manifest.json / SOURCE.json / registry.json, and fails closed on
__pycache__ / .pyc / .pyo / symlinks / junctions / spaces / non-ASCII paths.
Compatible with Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Sequence, Set, Tuple

SOURCE_OWNING_ORDER: Tuple[str, ...] = (
    "environment-bridge",
    "wf-kernel",
    "wf-runner",
    "runtime-contracts",
)

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


class BuildError(RuntimeError):
    def __init__(self, code: str, message: str, detail: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


@dataclass(frozen=True)
class TargetSpec:
    name: str
    src_dir: str
    src_pkg: str
    outputs: Tuple[str, ...]
    header: str
    modules: Tuple[str, ...] = ()
    dependencies: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    docstring_module: Optional[str] = None
    header_module: Optional[str] = None
    keep_main: bool = False
    main_module: Optional[str] = None
    forbidden_substrings: Tuple[str, ...] = ()


@dataclass(frozen=True)
class PackageSpec:
    package_id: str
    package_dir: str
    seal_roots: Tuple[str, ...]
    targets: Tuple[TargetSpec, ...]


PACKAGES: Dict[str, PackageSpec] = {
    "environment-bridge": PackageSpec(
        package_id="environment-bridge",
        package_dir="tool/environment-bridge",
        seal_roots=("tool/environment-bridge",),
        targets=(
            TargetSpec(
                name="bridge",
                src_dir="tool/environment-bridge/src/bridge_src",
                src_pkg="bridge_src",
                outputs=("tool/environment-bridge/bridge.py",),
                header="# GENERATED from tool/environment-bridge/src/ DO NOT EDIT",
                keep_main=True,
            ),
        ),
    ),
    "wf-kernel": PackageSpec(
        package_id="wf-kernel",
        package_dir="tool/wf-kernel",
        seal_roots=("tool/wf-kernel",),
        targets=(
            TargetSpec(
                name="project_state",
                src_dir="tool/wf-kernel/src/psrc",
                src_pkg="psrc",
                outputs=("tool/wf-kernel/project_state.py",),
                header="# GENERATED from tool/wf-kernel/src/ DO NOT EDIT",
                keep_main=True,
            ),
            TargetSpec(
                name="kernel",
                src_dir="tool/wf-kernel/src/kernel_src",
                src_pkg="kernel_src",
                outputs=("tool/wf-kernel/kernel.py",),
                header="# GENERATED from tool/wf-kernel/src/ DO NOT EDIT",
                keep_main=True,
            ),
        ),
    ),
    "wf-runner": PackageSpec(
        package_id="wf-runner",
        package_dir="tool/wf-runner",
        seal_roots=("tool/wf-runner",),
        targets=(
            TargetSpec(
                name="engine",
                src_dir="tool/wf-runner/src/engine_src",
                src_pkg="engine_src",
                outputs=("tool/wf-runner/engine.py",),
                header="# GENERATED from tool/wf-runner/src/ DO NOT EDIT",
                keep_main=False,
            ),
        ),
    ),
    "runtime-contracts": PackageSpec(
        package_id="runtime-contracts",
        package_dir="tool/runtime-contracts",
        seal_roots=("tool/runtime-contracts", "tool/repo-lint"),
        targets=(
            TargetSpec(
                name="validate_contracts",
                src_dir="tool/runtime-contracts/src/vc_src",
                src_pkg="vc_src",
                outputs=(
                    "tool/runtime-contracts/contracts/runtime/validate_contracts.py",
                    "tool/repo-lint/contracts/runtime/validate_contracts.py",
                ),
                header="# GENERATED from tool/runtime-contracts/src/ DO NOT EDIT",
                keep_main=True,
                forbidden_substrings=("repo" + "_lint",),
            ),
        ),
    ),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_reparse_or_symlink(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        st = os.lstat(str(path))
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _validate_manifest_rel(rel: str) -> str:
    if not rel or rel.startswith("/") or "\\" in rel or ":" in rel:
        raise BuildError("INVALID_PATH", f"Unsafe manifest relative path: {rel!r}")
    if " " in rel:
        raise BuildError("INVALID_PATH", f"Space forbidden in SHA256SUMS path: {rel!r}")
    if any(ord(ch) >= 128 for ch in rel):
        raise BuildError("INVALID_PATH", f"Non-ASCII forbidden in SHA256SUMS path: {rel!r}")
    parts = PurePosixPath(rel).parts
    if any(p in ("", ".", "..") for p in parts):
        raise BuildError("INVALID_PATH", f"Path traversal forbidden in SHA256SUMS path: {rel!r}")
    return "/".join(parts)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.buildtmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            os.chmod(str(path), stat.S_IWRITE | stat.S_IREAD)
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def render_strict_sha256sums(root: Path) -> bytes:
    """Strictly enumerate root and fail closed on __pycache__, .pyc/.pyo, symlinks/junctions, spaces, or non-ASCII."""
    if not root.is_dir():
        raise BuildError("MISSING_ROOT", f"Seal root does not exist: {root}")
    if _is_reparse_or_symlink(root):
        raise BuildError("FORBIDDEN_LINK", f"Seal root must not be a symlink/junction: {root}")

    rows: List[str] = []
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        dirnames.sort()
        filenames.sort()

        for d in dirnames:
            sub = dp / d
            rel = sub.relative_to(root).as_posix()
            if d == "__pycache__":
                raise BuildError("FORBIDDEN_BYTECODE", f"Bytecode cache directory forbidden: {rel}", {"path": rel})
            if _is_reparse_or_symlink(sub):
                raise BuildError("FORBIDDEN_LINK", f"Symlink/junction directory forbidden: {rel}", {"path": rel})

        for fn in filenames:
            fp = dp / fn
            rel = fp.relative_to(root).as_posix()
            if rel == "SHA256SUMS":
                continue
            if _is_reparse_or_symlink(fp):
                raise BuildError("FORBIDDEN_LINK", f"Symlink/junction file forbidden: {rel}", {"path": rel})
            if fp.suffix.lower() in (".pyc", ".pyo"):
                raise BuildError("FORBIDDEN_BYTECODE", f"Bytecode file forbidden: {rel}", {"path": rel})
            safe_rel = _validate_manifest_rel(rel)
            rows.append(f"{sha256_file(fp)}  {safe_rel}")

    rows.sort(key=lambda r: r.split("  ", 1)[1])
    return ("\n".join(rows) + ("\n" if rows else "")).encode("utf-8")


def seal_root_strict(root: Path) -> Tuple[str, bool]:
    new_bytes = render_strict_sha256sums(root)
    sums_path = root / "SHA256SUMS"
    if sums_path.is_file() and not _is_reparse_or_symlink(sums_path):
        if sums_path.read_bytes() == new_bytes:
            return sha256_bytes(new_bytes), False
    write_bytes_atomic(sums_path, new_bytes)
    return sha256_bytes(new_bytes), True


def _is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 or len(test.comparators) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    left, right = test.left, test.comparators[0]
    pairs = ((left, right), (right, left))
    for a, b in pairs:
        if isinstance(a, ast.Name) and a.id == "__name__" and isinstance(b, ast.Constant) and b.value == "__main__":
            return True
    return False


def _extract_leading_headers(raw_text: str) -> List[str]:
    lines = raw_text.split("\n")
    out: List[str] = []
    for idx, line in enumerate(lines[:2]):
        if idx == 0 and line.startswith("#!"):
            out.append(line)
        elif "coding" in line and line.lstrip().startswith("#"):
            out.append(line)
    return out


def _assign_target_names(target: ast.expr) -> List[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: List[str] = []
        for elt in target.elts:
            names.extend(_assign_target_names(elt))
        return names
    if isinstance(target, ast.Starred):
        return _assign_target_names(target.value)
    return []


def _top_level_defined_names(tree: ast.Module) -> Set[str]:
    names: Set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                names.update(_assign_target_names(t))
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            names.update(_assign_target_names(stmt.target))
    return names


def _load_target_order_config(target: TargetSpec, src_root: Path) -> Tuple[Tuple[str, ...], Dict[str, Tuple[str, ...]], Optional[str], Optional[str], Optional[str]]:
    modules = target.modules
    deps = dict(target.dependencies)
    doc_mod = target.docstring_module
    hdr_mod = target.header_module
    main_mod = target.main_module
    cfg_path = src_root / "build_order.json"
    if not modules and cfg_path.is_file() and not _is_reparse_or_symlink(cfg_path):
        raw = cfg_path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            raise BuildError("BOM_FORBIDDEN", f"UTF-8 BOM forbidden in {cfg_path}")
        cfg = json.loads(raw.decode("utf-8"))
        if not isinstance(cfg, dict) or not isinstance(cfg.get("modules"), list):
            raise BuildError("INVALID_BUILD_ORDER", f"build_order.json must contain a 'modules' list: {cfg_path}")
        modules = tuple(str(x) for x in cfg["modules"])
        if isinstance(cfg.get("dependencies"), dict):
            deps = {str(k): tuple(str(v) for v in vs) for k, vs in cfg["dependencies"].items()}
        doc_mod = cfg.get("docstringModule", doc_mod)
        hdr_mod = cfg.get("headerModule", hdr_mod)
        main_mod = cfg.get("mainModule", main_mod)
    return modules, deps, doc_mod, hdr_mod, main_mod


def _resolve_module_order(target: TargetSpec, src_root: Path) -> Tuple[List[str], Optional[str], Optional[str], Optional[str]]:
    if not src_root.is_dir():
        raise BuildError("MISSING_SRC", f"Source directory missing: {src_root}")
    disk_mods: Set[str] = set()
    for dirpath, dirnames, filenames in os.walk(str(src_root), followlinks=False):
        dp = Path(dirpath)
        for d in sorted(dirnames):
            sub = dp / d
            if d == "__pycache__":
                raise BuildError("FORBIDDEN_BYTECODE", f"Bytecode cache directory forbidden in src: {sub}")
            if _is_reparse_or_symlink(sub):
                raise BuildError("FORBIDDEN_LINK", f"Symlink/junction forbidden in src: {sub}")
        for fn in sorted(filenames):
            fp = dp / fn
            if _is_reparse_or_symlink(fp):
                raise BuildError("FORBIDDEN_LINK", f"Symlink/junction forbidden in src: {fp}")
            if fp.suffix.lower() in (".pyc", ".pyo"):
                raise BuildError("FORBIDDEN_BYTECODE", f"Bytecode file forbidden in src: {fp}")
            if fp.suffix == ".py":
                rel = fp.relative_to(src_root).as_posix()
                if rel != "__init__.py":
                    disk_mods.add(rel)

    modules, target_deps, doc_mod, hdr_mod, main_mod = _load_target_order_config(target, src_root)
    if not modules:
        raise BuildError("MISSING_MODULES_LIST", f"Target {target.name!r} must declare explicit ordered modules list")

    seen: Set[str] = set()
    ordered: List[str] = []
    for mod in modules:
        rel = _validate_manifest_rel(mod)
        if rel in seen:
            raise BuildError("DUPLICATE_MODULE", f"Duplicate module in order list: {rel}")
        seen.add(rel)
        ordered.append(rel)

    missing = sorted(seen - disk_mods)
    extra = sorted(disk_mods - seen)
    if missing:
        raise BuildError("MISSING_MODULE", f"Declared modules missing on disk: {missing}", {"missing": missing})
    if extra:
        raise BuildError("UNLISTED_MODULE", f"Unlisted .py files under src/: {extra}", {"extra": extra})

    if target_deps:
        # Validate acyclic DAG and verify declared order respects edges.
        deps: Dict[str, List[str]] = {}
        for m in ordered:
            dlist = list(target_deps.get(m, ()))
            for d in dlist:
                if d not in seen:
                    raise BuildError("UNKNOWN_DEPENDENCY", f"Module {m!r} depends on unknown module {d!r}")
            deps[m] = dlist
        color: Dict[str, int] = {}

        def visit(node: str, stack: List[str]) -> None:
            st = color.get(node, 0)
            if st == 1:
                raise BuildError("DEPENDENCY_CYCLE", f"Cycle detected in module dependencies: {' -> '.join(stack + [node])}")
            if st == 2:
                return
            color[node] = 1
            for nxt in deps[node]:
                visit(nxt, stack + [node])
            color[node] = 2

        for m in ordered:
            if color.get(m, 0) == 0:
                visit(m, [])
        pos = {m: i for i, m in enumerate(ordered)}
        for m, dlist in deps.items():
            for d in dlist:
                if pos[d] >= pos[m]:
                    raise BuildError("ORDER_VIOLATION", f"Module {m!r} appears before its dependency {d!r}")

    return ordered, doc_mod, hdr_mod, main_mod


def _module_stem(rel: str) -> str:
    return PurePosixPath(rel).with_suffix("").as_posix().replace("/", ".")


def _is_internal_import(node: ast.stmt, src_pkg: str, stems: Set[str]) -> bool:
    if isinstance(node, ast.ImportFrom):
        if node.level and node.level >= 1:
            if node.module is None:
                return all(a.name in stems for a in node.names)
            return node.module in stems or node.module.split(".")[0] in stems or node.module == src_pkg
        mod = node.module or ""
        return mod == src_pkg or mod.startswith(src_pkg + ".")
    if isinstance(node, ast.Import):
        return all(
            a.name == src_pkg or a.name.startswith(src_pkg + ".")
            for a in node.names
        )
    return False


def _collect_internal_module_aliases(tree: ast.Module, src_pkg: str, stems: Set[str]) -> Dict[str, str]:
    """Map local alias -> internal module stem for `from . import core` / `import pkg.core as core`."""
    aliases: Dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom):
            mod = stmt.module or ""
            is_rel_pkg = stmt.level >= 1 and stmt.module is None
            is_abs_pkg = mod == src_pkg
            if is_rel_pkg or is_abs_pkg:
                for a in stmt.names:
                    if a.name in stems:
                        aliases[a.asname or a.name] = a.name
        elif isinstance(stmt, ast.Import):
            for a in stmt.names:
                prefix = src_pkg + "."
                if a.name.startswith(prefix):
                    sub = a.name[len(prefix):]
                    if sub in stems and a.asname:
                        aliases[a.asname] = sub
    return aliases


class _GlobalAttrRewriter(ast.NodeTransformer):
    """Rewrite `<mod_alias>.<GLOBAL>` to `<GLOBAL>` and track mutated globals per function."""

    def __init__(self, alias_to_stem: Dict[str, str], mod_exports: Dict[str, Set[str]]):
        self.alias_to_stem = alias_to_stem
        self.mod_exports = mod_exports
        self._func_stack: List[Set[str]] = []

    def _visit_func(self, node):
        self._func_stack.append(set())
        try:
            node = self.generic_visit(node)
            mutated = self._func_stack[-1]
        finally:
            self._func_stack.pop()
        if mutated:
            existing_globals: Set[str] = set()
            for st in node.body:
                if isinstance(st, ast.Global):
                    existing_globals.update(st.names)
            needed = sorted(mutated - existing_globals)
            if needed:
                insert_idx = 0
                if (
                    node.body
                    and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)
                ):
                    insert_idx = 1
                node.body.insert(insert_idx, ast.Global(names=needed))
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef):
        return self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        return self._visit_func(node)

    def visit_Attribute(self, node: ast.Attribute):
        node = self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id in self.alias_to_stem:
            stem = self.alias_to_stem[node.value.id]
            if node.attr in self.mod_exports.get(stem, set()):
                if self._func_stack and isinstance(node.ctx, (ast.Store, ast.Del)):
                    self._func_stack[-1].add(node.attr)
                return ast.copy_location(ast.Name(id=node.attr, ctx=node.ctx), node)
        return node


def build_target_bytes(repo_root: Path, target: TargetSpec) -> bytes:
    """Deterministically compile a TargetSpec from src/ into a single Python 3.9 module bytes."""
    src_root = repo_root / target.src_dir
    ordered_rels, cfg_doc_mod, cfg_hdr_mod, cfg_main_mod = _resolve_module_order(target, src_root)
    stems = {_module_stem(r) for r in ordered_rels}

    raw_texts: Dict[str, str] = {}
    trees: Dict[str, ast.Module] = {}
    mod_exports: Dict[str, Set[str]] = {}

    for rel in ordered_rels:
        raw = (src_root / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            raise BuildError("BOM_FORBIDDEN", f"UTF-8 BOM forbidden in source file: {rel}")
        text = raw.decode("utf-8").replace("\r\n", "\n")
        for needle in target.forbidden_substrings:
            if needle in text:
                raise BuildError("FORBIDDEN_SUBSTRING", f"Forbidden substring {needle!r} found in {rel}")
        raw_texts[rel] = text
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError as exc:
            raise BuildError("SYNTAX_ERROR", f"Syntax error in {rel}: {exc}") from exc
        trees[rel] = tree
        mod_exports[_module_stem(rel)] = _top_level_defined_names(tree)

    doc_mod = cfg_doc_mod or ordered_rels[0]
    if doc_mod not in trees:
        raise BuildError("INVALID_DOCSTRING_MODULE", f"docstring_module not in modules: {doc_mod}")
    hdr_mod = cfg_hdr_mod or ordered_rels[0]
    if hdr_mod not in raw_texts:
        raise BuildError("INVALID_HEADER_MODULE", f"header_module not in modules: {hdr_mod}")
    if target.keep_main and cfg_main_mod is not None and cfg_main_mod not in trees:
        raise BuildError("INVALID_MAIN_MODULE", f"main_module not in modules: {cfg_main_mod}")

    header_lines = _extract_leading_headers(raw_texts[hdr_mod])
    module_doc: Optional[str] = None
    doc_tree = trees[doc_mod]
    if (
        doc_tree.body
        and isinstance(doc_tree.body[0], ast.Expr)
        and isinstance(doc_tree.body[0].value, ast.Constant)
        and isinstance(doc_tree.body[0].value.value, str)
    ):
        module_doc = doc_tree.body[0].value.value

    future_names: Set[str] = set()
    seen_imports: Set[str] = set()
    defined_owner: Dict[str, str] = {}
    body_chunks: List[str] = []
    main_blocks: List[Tuple[str, ast.stmt]] = []

    for rel in ordered_rels:
        tree = trees[rel]
        alias_map = _collect_internal_module_aliases(tree, target.src_pkg, stems)
        rewriter = _GlobalAttrRewriter(alias_map, mod_exports)
        emitted_stmts: List[ast.stmt] = []

        for idx, stmt in enumerate(tree.body):
            # Drop module docstrings (only docstring_module's docstring is promoted to top)
            if (
                idx == 0
                and isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                continue

            if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
                for a in stmt.names:
                    future_names.add(a.name)
                continue

            if _is_internal_import(stmt, target.src_pkg, stems):
                continue

            if _is_main_guard(stmt):
                if target.keep_main:
                    if cfg_main_mod is None or rel == cfg_main_mod:
                        main_blocks.append((rel, rewriter.visit(stmt)))
                continue

            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                # Mixed internal/external Import node: reject to force clean imports
                if isinstance(stmt, ast.Import) and any(
                    a.name == target.src_pkg or a.name.startswith(target.src_pkg + ".")
                    for a in stmt.names
                ):
                    raise BuildError("MIXED_IMPORT", f"Mixed internal/external import in {rel}: {ast.unparse(stmt)}")
                sig = ast.dump(stmt, include_attributes=False)
                if sig in seen_imports:
                    continue
                seen_imports.add(sig)
                emitted_stmts.append(stmt)
                continue

            # Check duplicate top-level symbol definitions across modules (including private names)
            stmt_names: List[str] = []
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stmt_names = [stmt.name]
            elif isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    stmt_names.extend(_assign_target_names(t))
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                stmt_names = _assign_target_names(stmt.target)

            for nm in stmt_names:
                prev = defined_owner.get(nm)
                if prev is not None and prev != rel:
                    raise BuildError(
                        "DUPLICATE_SYMBOL",
                        f"Duplicate top-level symbol {nm!r} defined in both {prev!r} and {rel!r}",
                        {"symbol": nm, "first": prev, "second": rel},
                    )
                defined_owner[nm] = rel

            stmt = rewriter.visit(stmt)
            emitted_stmts.append(stmt)

        if emitted_stmts:
            mod_text = "\n\n".join(ast.unparse(s) for s in emitted_stmts)
            body_chunks.append(mod_text)

    if target.keep_main:
        if cfg_main_mod is not None and len(main_blocks) != 1:
            raise BuildError(
                "MAIN_GUARD_ERROR",
                f"Expected exactly 1 __main__ guard in {cfg_main_mod!r}, found {len(main_blocks)}",
            )
        if cfg_main_mod is None and len(main_blocks) > 1:
            mods = [m for m, _ in main_blocks]
            raise BuildError(
                "MAIN_GUARD_ERROR",
                f"Multiple __main__ guards found without main_module set: {mods}",
            )

    parts: List[str] = []
    if header_lines:
        parts.append("\n".join(header_lines))
    if module_doc is not None:
        parts.append(ast.unparse(ast.Expr(value=ast.Constant(value=module_doc))))
    parts.append(target.header)
    if future_names:
        parts.append("from __future__ import " + ", ".join(sorted(future_names)))
    if body_chunks:
        parts.append("\n\n".join(body_chunks))
    if target.keep_main and main_blocks:
        parts.append(ast.unparse(main_blocks[0][1]))

    rendered = "\n\n".join(parts) + "\n"
    rendered = rendered.replace("\r\n", "\n")

    for needle in target.forbidden_substrings:
        if needle in rendered:
            raise BuildError("FORBIDDEN_SUBSTRING", f"Forbidden substring {needle!r} found in generated output for {target.name}")

    try:
        compile(rendered, f"<{target.name}>", "exec")
    except SyntaxError as exc:
        raise BuildError("GENERATED_SYNTAX_ERROR", f"Generated artifact failed compile(): {exc}") from exc

    return rendered.encode("utf-8")


def _package_has_any_src(repo_root: Path, spec: PackageSpec) -> bool:
    return any((repo_root / t.src_dir).exists() for t in spec.targets)


def run_package_write(repo_root: Path, spec: PackageSpec, only_target: Optional[str] = None) -> dict:
    written: List[dict] = []
    targets = spec.targets
    if only_target is not None:
        targets = tuple(t for t in spec.targets if t.name == only_target)
        if not targets:
            raise BuildError("UNKNOWN_TARGET", f"Unknown target {only_target!r} for package {spec.package_id}")
    for target in targets:
        data = build_target_bytes(repo_root, target)
        digest = sha256_bytes(data)
        for out_rel in target.outputs:
            out_path = repo_root / out_rel
            write_bytes_atomic(out_path, data)
            written.append({"target": target.name, "path": out_rel, "sha256": digest, "bytes": len(data)})

    sealed: List[dict] = []
    for seal_rel in spec.seal_roots:
        fp, changed = seal_root_strict(repo_root / seal_rel)
        sealed.append({"root": seal_rel, "sha256": fp, "sha12": fp[:12], "changed": changed})

    return {"ok": True, "mode": "write", "package": spec.package_id, "written": written, "sealed": sealed}


def run_package_check(repo_root: Path, spec: PackageSpec, only_target: Optional[str] = None, skip_missing_src: bool = False) -> dict:
    checked_outputs: List[dict] = []
    skipped_targets: List[str] = []
    errors: List[dict] = []
    targets = spec.targets
    if only_target is not None:
        targets = tuple(t for t in spec.targets if t.name == only_target)
        if not targets:
            raise BuildError("UNKNOWN_TARGET", f"Unknown target {only_target!r} for package {spec.package_id}")
    for target in targets:
        src_root = repo_root / target.src_dir
        if not src_root.is_dir():
            if skip_missing_src:
                skipped_targets.append(f"{spec.package_id}:{target.name}")
                continue
            errors.append({"code": "MISSING_SRC", "target": target.name, "path": target.src_dir})
            continue
        try:
            expected = build_target_bytes(repo_root, target)
        except BuildError as exc:
            errors.append({"code": exc.code, "target": target.name, "message": exc.message})
            continue
        exp_sha = sha256_bytes(expected)
        for out_rel in target.outputs:
            out_path = repo_root / out_rel
            if not out_path.is_file() or _is_reparse_or_symlink(out_path):
                errors.append({"code": "MISSING_OUTPUT", "target": target.name, "path": out_rel})
                continue
            actual = out_path.read_bytes()
            act_sha = sha256_bytes(actual)
            if actual != expected:
                errors.append({
                    "code": "ARTIFACT_DRIFT",
                    "target": target.name,
                    "path": out_rel,
                    "expectedSha256": exp_sha,
                    "actualSha256": act_sha,
                })
            else:
                checked_outputs.append({"target": target.name, "path": out_rel, "sha256": act_sha})
    return {
        "ok": not errors,
        "mode": "check",
        "package": spec.package_id,
        "outputs": checked_outputs,
        "skippedTargets": skipped_targets,
        "errors": errors,
    }


def run_check_all(repo_root: Path, require_all: bool = False) -> dict:
    checked: List[str] = []
    skipped: List[str] = []
    missing: List[str] = []
    errors: List[dict] = []

    for pkg_id in SOURCE_OWNING_ORDER:
        spec = PACKAGES[pkg_id]
        if not _package_has_any_src(repo_root, spec):
            if require_all:
                missing.append(pkg_id)
                errors.append({"code": "SRC_MISSING", "package": pkg_id, "message": f"No src/ found for required package {pkg_id}"})
            else:
                skipped.append(pkg_id)
            continue
        res = run_package_check(repo_root, spec, skip_missing_src=not require_all)
        checked.append(pkg_id)
        for st in res.get("skippedTargets") or []:
            skipped.append(st)
        if not res["ok"]:
            for e in res["errors"]:
                errors.append(dict(e, package=pkg_id))

    return {
        "ok": not errors,
        "mode": "check-all",
        "requireAll": require_all,
        "checked": checked,
        "skipped": skipped,
        "missing": missing,
        "errors": errors,
    }


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic AST single-file builder and strict SHA256SUMS sealer")
    parser.add_argument("--repo-root", default=str(_default_repo_root()), help="Workspace root directory")
    parser.add_argument("--package", choices=list(SOURCE_OWNING_ORDER), default=None)
    parser.add_argument("--target", default=None, help="Optional single target name within --package")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true", help="Rebuild target artifact(s) and strictly reseal SHA256SUMS")
    action.add_argument("--check", action="store_true", help="Read-only rebuild and byte-compare artifact(s)")
    action.add_argument("--check-all", action="store_true", help="Check all source-owning packages that have src/")
    parser.add_argument("--require-all", action="store_true", help="With --check-all, fail if any of the 4 packages lacks src/")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    try:
        if args.check_all:
            if args.package is not None or args.target is not None:
                raise BuildError("INVALID_ARGS", "--package/--target cannot be combined with --check-all")
            result = run_check_all(repo_root, require_all=args.require_all)
        else:
            if args.require_all:
                raise BuildError("INVALID_ARGS", "--require-all requires --check-all")
            if args.package is None:
                raise BuildError("INVALID_ARGS", "--package is required for --write / --check")
            spec = PACKAGES[args.package]
            if args.write:
                result = run_package_write(repo_root, spec, only_target=args.target)
            else:
                result = run_package_check(repo_root, spec, only_target=args.target)
    except BuildError as exc:
        out = {"ok": False, "error": {"code": exc.code, "message": exc.message, "detail": exc.detail}}
        print(json.dumps(out, ensure_ascii=False, sort_keys=True))
        return 1

    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
