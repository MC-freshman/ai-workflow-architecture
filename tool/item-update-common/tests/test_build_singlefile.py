# -*- coding: utf-8 -*-
"""Isolated unit tests for tool/item-update-common/build_singlefile.py (Map 103 PA.0)."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

COMMON_ROOT = Path(__file__).resolve().parents[1]


def _load_builder():
    spec = importlib.util.spec_from_file_location("iuc_build_singlefile", COMMON_ROOT / "build_singlefile.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


builder = _load_builder()


def _write_utf8(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def test_deterministic_flatten_future_main_and_mutable_global(tmp_path: Path):
    src = tmp_path / "pkg/src/demo_src"
    _write_utf8(
        src / "core.py",
        '"""Demo package docstring."""\n'
        "from __future__ import annotations\n"
        "import os\n"
        "\n"
        "ROOT = '/default'\n"
        "\n"
        "def set_root(val: str) -> None:\n"
        "    global ROOT\n"
        "    ROOT = val\n",
    )
    _write_utf8(
        src / "ops.py",
        '"""Helper docstring (must not replace main)."""\n'
        "from __future__ import annotations\n"
        "import os\n"
        "from . import core\n"
        "from demo_src.core import set_root\n"
        "\n"
        "def get_root() -> str:\n"
        "    return core.ROOT\n"
        "\n"
        "def force_root(val: str) -> None:\n"
        "    core.ROOT = val\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    print('SHOULD_BE_STRIPPED')\n",
    )
    _write_utf8(
        src / "entry.py",
        "from __future__ import annotations\n"
        "from . import ops\n"
        "\n"
        "def run(val: str) -> str:\n"
        "    return val + ':' + os.sep\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    print('KEEP_MAIN')\n",
    )
    target = builder.TargetSpec(
        name="demo",
        src_dir="pkg/src/demo_src",
        src_pkg="demo_src",
        outputs=("pkg/demo.py",),
        header="# GENERATED from pkg/src/ DO NOT EDIT",
        modules=("core.py", "ops.py", "entry.py"),
        dependencies={"ops.py": ("core.py",), "entry.py": ("ops.py",)},
        docstring_module="core.py",
        header_module="core.py",
        keep_main=True,
        main_module="entry.py",
    )

    out1 = builder.build_target_bytes(tmp_path, target)
    out2 = builder.build_target_bytes(tmp_path, target)
    assert out1 == out2
    text = out1.decode("utf-8")
    assert "\r" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert text.count("from __future__ import annotations") == 1
    assert text.index("Demo package docstring.") < text.index("# GENERATED from pkg/src/ DO NOT EDIT")
    assert text.index("# GENERATED from pkg/src/ DO NOT EDIT") < text.index("from __future__ import annotations")
    assert "SHOULD_BE_STRIPPED" not in text
    assert "KEEP_MAIN" in text
    assert "core.ROOT" not in text
    assert "import ops" not in text

    # Execute generated module in isolation (never importing src/)
    ns = {}
    exec(compile(out1, "demo.py", "exec"), ns)
    assert ns["get_root"]() == "/default"
    ns["force_root"]("/custom")
    assert ns["ROOT"] == "/custom"
    assert ns["get_root"]() == "/custom"
    ns["set_root"]("/via-setter")
    assert ns["get_root"]() == "/via-setter"


def test_no_main_added_when_keep_main_false(tmp_path: Path):
    src = tmp_path / "pkg/src/eng_src"
    _write_utf8(
        src / "a.py",
        "VALUE = 42\n\nif __name__ == '__main__':\n    print(VALUE)\n",
    )
    target = builder.TargetSpec(
        name="eng",
        src_dir="pkg/src/eng_src",
        src_pkg="eng_src",
        outputs=("pkg/eng.py",),
        header="# GENERATED from pkg/src/ DO NOT EDIT",
        modules=("a.py",),
        keep_main=False,
    )
    text = builder.build_target_bytes(tmp_path, target).decode("utf-8")
    assert "__main__" not in text
    assert "VALUE = 42" in text


def test_duplicate_symbol_and_cycle_and_order_fail_closed(tmp_path: Path):
    src = tmp_path / "pkg/src/s"
    _write_utf8(src / "a.py", "_PRIV = 1\n")
    _write_utf8(src / "b.py", "_PRIV = 2\n")
    dup_target = builder.TargetSpec(
        name="dup",
        src_dir="pkg/src/s",
        src_pkg="s",
        outputs=("pkg/out.py",),
        header="# GENERATED",
        modules=("a.py", "b.py"),
    )
    with pytest.raises(builder.BuildError) as ei:
        builder.build_target_bytes(tmp_path, dup_target)
    assert ei.value.code == "DUPLICATE_SYMBOL"

    _write_utf8(src / "b.py", "OTHER = 2\n")
    cyc_target = builder.TargetSpec(
        name="cyc",
        src_dir="pkg/src/s",
        src_pkg="s",
        outputs=("pkg/out.py",),
        header="# GENERATED",
        modules=("a.py", "b.py"),
        dependencies={"a.py": ("b.py",), "b.py": ("a.py",)},
    )
    with pytest.raises(builder.BuildError) as ei2:
        builder.build_target_bytes(tmp_path, cyc_target)
    assert ei2.value.code == "DEPENDENCY_CYCLE"

    ord_target = builder.TargetSpec(
        name="ord",
        src_dir="pkg/src/s",
        src_pkg="s",
        outputs=("pkg/out.py",),
        header="# GENERATED",
        modules=("a.py", "b.py"),
        dependencies={"a.py": ("b.py",)},
    )
    with pytest.raises(builder.BuildError) as ei3:
        builder.build_target_bytes(tmp_path, ord_target)
    assert ei3.value.code == "ORDER_VIOLATION"


def test_unlisted_and_missing_modules_fail_closed(tmp_path: Path):
    src = tmp_path / "pkg/src/s"
    _write_utf8(src / "a.py", "X = 1\n")
    _write_utf8(src / "extra.py", "Y = 2\n")
    target = builder.TargetSpec(
        name="t",
        src_dir="pkg/src/s",
        src_pkg="s",
        outputs=("pkg/out.py",),
        header="# GENERATED",
        modules=("a.py",),
    )
    with pytest.raises(builder.BuildError) as ei:
        builder.build_target_bytes(tmp_path, target)
    assert ei.value.code == "UNLISTED_MODULE"


def test_forbidden_substring_rejected(tmp_path: Path):
    src = tmp_path / "pkg/src/vc_src"
    bad = "repo" + "_lint"
    _write_utf8(src / "a.py", f"# mentions {bad}\nX = 1\n")
    target = builder.TargetSpec(
        name="vc",
        src_dir="pkg/src/vc_src",
        src_pkg="vc_src",
        outputs=("pkg/vc.py",),
        header="# GENERATED",
        modules=("a.py",),
        forbidden_substrings=(bad,),
    )
    with pytest.raises(builder.BuildError) as ei:
        builder.build_target_bytes(tmp_path, target)
    assert ei.value.code == "FORBIDDEN_SUBSTRING"


def test_strict_seal_fails_on_pyc_pycache_space_and_symlink(tmp_path: Path):
    pkg = tmp_path / "pkg"
    _write_utf8(pkg / "ok.py", "X = 1\n")
    sums = builder.render_strict_sha256sums(pkg)
    assert b"  ok.py\n" in sums and b"SHA256SUMS" not in sums

    # .pyc must fail closed (unlike seal.py)
    pyc = pkg / "mod.pyc"
    pyc.write_bytes(b"pyc")
    with pytest.raises(builder.BuildError) as ei:
        builder.render_strict_sha256sums(pkg)
    assert ei.value.code == "FORBIDDEN_BYTECODE"
    pyc.unlink()

    # __pycache__ must fail closed
    cache = pkg / "__pycache__"
    cache.mkdir()
    with pytest.raises(builder.BuildError) as ei2:
        builder.render_strict_sha256sums(pkg)
    assert ei2.value.code == "FORBIDDEN_BYTECODE"
    cache.rmdir()

    # space in filename must fail closed
    sp = pkg / "bad name.py"
    _write_utf8(sp, "Z = 1\n")
    with pytest.raises(builder.BuildError) as ei3:
        builder.render_strict_sha256sums(pkg)
    assert ei3.value.code == "INVALID_PATH"
    sp.unlink()

    # symlink test (skip cleanly only when OS refuses symlink creation)
    outside = tmp_path / "outside.txt"
    _write_utf8(outside, "nope\n")
    link = pkg / "link.txt"
    try:
        os.symlink(outside, link)
    except OSError:
        return
    with pytest.raises(builder.BuildError) as ei4:
        builder.render_strict_sha256sums(pkg)
    assert ei4.value.code == "FORBIDDEN_LINK"


def test_dual_output_write_check_and_drift_detection(tmp_path: Path):
    src = tmp_path / "tool/runtime-contracts/src/vc_src"
    _write_utf8(src / "a.py", "API = 1\n")
    _write_utf8(tmp_path / "tool/repo-lint/marker.txt", "ok\n")
    spec = builder.PackageSpec(
        package_id="runtime-contracts",
        package_dir="tool/runtime-contracts",
        seal_roots=("tool/runtime-contracts", "tool/repo-lint"),
        targets=(
            builder.TargetSpec(
                name="vc",
                src_dir="tool/runtime-contracts/src/vc_src",
                src_pkg="vc_src",
                outputs=(
                    "tool/runtime-contracts/contracts/runtime/validate_contracts.py",
                    "tool/repo-lint/contracts/runtime/validate_contracts.py",
                ),
                header="# GENERATED from tool/runtime-contracts/src/ DO NOT EDIT",
                modules=("a.py",),
                forbidden_substrings=("repo" + "_lint",),
            ),
        ),
    )
    res = builder.run_package_write(tmp_path, spec)
    assert res["ok"] is True
    out_a = (tmp_path / "tool/runtime-contracts/contracts/runtime/validate_contracts.py").read_bytes()
    out_b = (tmp_path / "tool/repo-lint/contracts/runtime/validate_contracts.py").read_bytes()
    assert out_a == out_b

    # Both SHA256SUMS contain only package-relative POSIX paths (no ../)
    s_a = (tmp_path / "tool/runtime-contracts/SHA256SUMS").read_text(encoding="utf-8")
    s_b = (tmp_path / "tool/repo-lint/SHA256SUMS").read_text(encoding="utf-8")
    assert "../" not in s_a and "../" not in s_b
    assert "contracts/runtime/validate_contracts.py" in s_a
    assert "contracts/runtime/validate_contracts.py" in s_b

    assert builder.run_package_check(tmp_path, spec)["ok"] is True

    # Tampering 1 byte in either output triggers ARTIFACT_DRIFT
    (tmp_path / "tool/repo-lint/contracts/runtime/validate_contracts.py").write_bytes(out_b + b"# x\n")
    chk = builder.run_package_check(tmp_path, spec)
    assert chk["ok"] is False
    assert chk["errors"][0]["code"] == "ARTIFACT_DRIFT"


def test_cli_check_all_and_require_all(tmp_path: Path):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    script = str(COMMON_ROOT / "build_singlefile.py")

    p1 = subprocess.run([sys.executable, "-B", script, "--repo-root", str(tmp_path), "--check-all"], capture_output=True, text=True, env=env)
    assert p1.returncode == 0
    d1 = json.loads(p1.stdout)
    assert d1["checked"] == [] and len(d1["skipped"]) == 4

    p2 = subprocess.run([sys.executable, "-B", script, "--repo-root", str(tmp_path), "--check-all", "--require-all"], capture_output=True, text=True, env=env)
    assert p2.returncode == 1
    d2 = json.loads(p2.stdout)
    assert d2["ok"] is False and set(d2["missing"]) == set(builder.SOURCE_OWNING_ORDER)
