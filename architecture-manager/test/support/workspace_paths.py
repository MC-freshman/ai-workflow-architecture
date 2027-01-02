"""Path, machine override and project-state regressions in disposable workspaces.

The fixture copies the Python components under test into each disposable
``workspace`` root. Root resolution now fails closed with ROOT_CONFLICT when
``AI_ROOT`` disagrees with the script's own three-repo workspace root, so
loading the scripts from the real checkout while pointing ``AI_ROOT`` at a
temporary fixture would trip that production guard instead of exercising the
component. Copying keeps ``script_root == AI_ROOT`` without weakening it.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PACKAGES = ("tool/wf-runner", "tool/wf-kernel", "tool/platform-conformance",
                    "software/_connector", "software/_gateway")
sys.path.insert(0, str(ROOT / "tool/wf-runner"))


def module(name, relative, base=ROOT):
    spec = importlib.util.spec_from_file_location(name, base / relative)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="move fixture ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "workspace"
        for name in ["tool", "agent", "software", "config", "codex/runtime", "codex/bridge"]:
            (self.root / name).mkdir(parents=True)
        for relative in FIXTURE_PACKAGES:
            shutil.copytree(ROOT / relative, self.root / relative,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        (self.root / "config/client-map.json").write_text(json.dumps({
            "schema": "ai-client-map/v1",
            "platforms": ["codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"],
            "clients": [{"client": p, "platform": p, "dispatch": "cli" if p == "doubao" else "runnable", "status": "unverified" if p == "dsh" else "active", "displayName": p} for p in ["codex", "dsh", "workbuddy", "zcode", "qoder", "doubao"]]
        }), encoding="utf-8")
        env = patch.dict(os.environ, AI_ROOT=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.config = self.root / "codex/bridge/software-gateway-config.json"
        self.machine = self.root / "codex/runtime/machine-local.json"
        self._isolate_imports()
        self.cli = module("test_cli", "tool/wf-runner/cli.py", self.root)
        self.sandbox = module("test_sandbox", "tool/wf-runner/sandbox.py", self.root)
        self.kernel = module("test_kernel", "tool/wf-kernel/kernel.py", self.root)
        self.ps = module("test_project_state", "tool/wf-kernel/project_state.py", self.root)
        self.kernel.ps = self.ps
        self.conformance = module("test_conformance", "tool/platform-conformance/conformance/env_config.py", self.root)
        self.connectors = [module("test_" + name, "software/_" + name + "/" + name + ".py", self.root)
                           for name in ("connector", "gateway")]

    def _isolate_imports(self):
        """Drop cached modules and sys.path entries from earlier fixture roots."""
        suffixes = tuple("/" + relative for relative in FIXTURE_PACKAGES)
        for name, loaded in list(sys.modules.items()):
            filename = getattr(loaded, "__file__", None) or ""
            normalized = filename.replace("\\", "/")
            if normalized and any(suffix in normalized for suffix in suffixes):
                del sys.modules[name]
        sys.path[:] = [entry for entry in sys.path
                       if not any(entry.replace("\\", "/").endswith(suffix) for suffix in suffixes)]
        sys.path.insert(0, str(self.root / "tool/wf-runner"))

    def declare(self, **fields):
        value = dict(schema="ai-machine-local/v1", platform="codex")
        value.update(fields)
        self.machine.write_text(json.dumps(value), encoding="utf-8")

    def test_tracked_paths_are_relative_and_resolved_once(self):
        from runtime_core import Rejected
        valid = "codex/bridge/config.json"
        tests = [(self.kernel._path, self.kernel.ConfigPathError),
                 (lambda s: self.cli._config_path(s, self.root, "runner"), Rejected),
                 (lambda s: self.conformance.resolve_path(s, self.root, "runner"), RuntimeError)]
        for m in self.connectors:
            tests.append((lambda s, m=m: m._config_path(s, self.root, "softwareRoot"),
                          getattr(m, "Refuse", None) or m.Reply))
        for read, error in tests:
            self.assertEqual(Path(read(valid)), self.root / valid)
            for bad in ["", "../outside", "codex/../tool", "/root", "C:/old/root", "Z:old",
                        r"\\host\share", r"tool\runner", "%ROOT%/runner", "$HOME", "<id>",
                        "tool//runner", "tool/.", "tool/runner ", str(self.root / "tool")]:
                with self.subTest(value=bad, reader=read), self.assertRaises(error):
                    read(bad)
        source = {"platform": "codex", "platformRoot": "codex",
                  "scriptEnvironmentRungs": [{"executionBackend": valid}]}
        resolved = self.cli._resolve_config_paths(source)
        self.assertIs(resolved, self.cli._resolve_config_paths(resolved))
        self.assertEqual(source["scriptEnvironmentRungs"][0]["executionBackend"], valid)
        self.assertEqual(Path(resolved["scriptEnvironmentRungs"][0]["executionBackend"]), self.root / valid)
        with self.assertRaises(Rejected):
            self.cli._resolve_config_paths(dict(source, platformRoot="different"))

    def test_platform_input_roots_load_from_tracked_configs(self):
        """Exercise the same arrays that dispatch reads, under an empty test root."""
        from runtime_core import Rejected

        for platform, filename in (("zcode", "zcode-config.json"),
                                   ("codex", "runner-config.json")):
            with self.subTest(platform=platform):
                source = ROOT / platform / "bridge" / filename
                config = json.loads(source.read_text(encoding="utf-8-sig"))
                self.assertEqual(config["platform"], platform)
                # Only resolve inside the disposable root. The real runtime is out of scope.
                inputs = config["inputRoots"]
                self.assertIsInstance(inputs, list)
                self.assertTrue(inputs)
                sample = {"platform": platform, "platformRoot": platform, "inputRoots": inputs}
                by_runner = self.cli._resolve_config_paths(sample)["inputRoots"]
                by_conformance = self.conformance.resolve_config(sample)["inputRoots"]
                self.assertEqual(by_runner, by_conformance)
                for path in by_runner:
                    self.assertNotEqual(Path(path), self.root)
                    self.assertTrue(Path(path).is_relative_to(self.root))

        invalid = {"platform": "codex", "platformRoot": "codex", "inputRoots": ["."]}
        for load, error in ((self.cli._resolve_config_paths, Rejected),
                            (self.conformance.resolve_config, RuntimeError)):
            with self.subTest(reader=load), self.assertRaisesRegex(error, r"inputRoots\[\]"):
                load(invalid)

    def test_bad_explicit_root_is_not_replaced_from_the_component_directory(self):
        with patch.dict(os.environ, AI_ROOT=str(self.root / "missing")):
            for read in [self.kernel._resolve_root, self.ps._resolve_root, self.cli._repo_root,
                         self.sandbox._repo_root, self.conformance.repo_root,
                         *(m._repo_root for m in self.connectors)]:
                with self.subTest(reader=read), self.assertRaisesRegex(Exception, "AI_ROOT|ROOT_UNRESOLVED"):
                    read()

    def test_machine_local_keeps_unrelated_leaves_and_blocks_bad_choices(self):
        from runtime_core import Rejected
        external = str(Path(sys.executable).resolve())
        bundled = self.root / "codex/runtime/app.py"
        bundled.write_bytes(b"fixture")
        internal = bundled.relative_to(self.root).as_posix()
        raw = {"platform": "windows", "platformId": "codex",
               "bodies": {"one": internal, "two": internal}, "softwareRoot": "software"}
        for m in self.connectors:
            refusal = getattr(m, "Refuse", None) or m.Reply
            self.declare(bodies={"two": external}, interpreters={".py": external})
            sources = {}
            out = m._resolve_config(raw, self.config, sources)
            self.assertEqual(out["platform"], "windows")
            self.assertEqual(out["bodies"], {"one": str(bundled), "two": external})
            self.assertEqual(sources["bodies.one"]["kind"], "bundled")
            self.assertEqual(sources["bodies.two"]["kind"], "explicit")
            self.assertEqual(sources["interpreters..py"]["kind"], "explicit")
            self.assertEqual(raw["bodies"]["one"], internal)
            with self.assertRaises(refusal):
                m._resolve_config(dict(raw, platformId="other"), self.config)
            self.declare(interpreters={".py": str(self.root.parent / "missing.exe")})
            with self.assertRaises(refusal) as failed:
                m._resolve_config(raw, self.config)
            self.assertEqual(failed.exception.code, "CAPABILITY_UNAVAILABLE")
            self.assertIn("configKey", failed.exception.named)
        with self.assertRaisesRegex(Rejected, "explicit"):
            self.cli._resolve_config_paths({"platform": "codex", "platformRoot": "codex"})

    def test_machine_schema_and_ownership_validation(self):
        from runtime_core import Rejected
        for invalid in [{"platform": "other"}, {"schema": "wrong"}, {"unknown": {}},
                        {"bodies": {"bad": None}}, {"clientExecutable": "relative"},
                        {"wslExecutable": str(self.root / "tool")},
                        {"interpreters": {"__proto__": sys.executable}}]:
            self.declare(**invalid)
            for reader, error in [(self.sandbox, Rejected)] + [
                    (m, getattr(m, "Refuse", None) or m.Reply) for m in self.connectors]:
                with self.subTest(reader=reader, keys=list(invalid)), self.assertRaises(error):
                    reader._load_machine_local("codex", self.root)

    def test_three_sources_and_no_default_shared_grants(self):
        from runtime_core import Rejected
        bundled = self.root / "codex/runtime/python.exe"
        bundled.write_bytes(b"fixture")
        bundled.chmod(0o755)
        candidate = self.root.parent / ("python.exe" if os.name == "nt" else "python3")
        candidate.write_bytes(b"fixture")
        candidate.chmod(0o755)
        with patch.dict(os.environ, PATH=os.pathsep.join([".", str(candidate.parent)])):
            for selected, overrides, kind in [(bundled, {}, "bundled"),
                     (bundled, {"interpreters": {".py": str(candidate)}}, "explicit"),
                     (bundled.parent / "absent.exe", {}, "auto-detected")]:
                sources = {}
                self.sandbox._resolve_interpreters({".py": str(selected)}, overrides, self.root, "codex", sources)
                self.assertEqual(sources[".py"]["kind"], kind)
                self.assertEqual(len(sources[".py"]["sha256"]), 64)
            with self.assertRaisesRegex(Rejected, "bundled"):
                self.sandbox._resolve_interpreters({".py": str(bundled.parent)}, {}, self.root, "codex")
            for m in self.connectors:
                sources = {}
                m._resolve_config({"interpreters": {".py": "codex/runtime/absent.exe"}}, self.config, sources)
                self.assertEqual(sources["interpreters..py"]["kind"], "auto-detected")
        with patch.object(self.sandbox, "_wsl_executable", return_value="test-wsl"):
            backend = {"pathMap": [{"windows": "Z:/", "linux": "/mnt/z/"}]}
            self.assertEqual(self.sandbox._wsl2_layout(backend, self.root)["sharedReadOnlyBinds"], [])
            backend["sharedReadOnlyBinds"] = [{"name": "tool", "windows": "Z:/old/tool"}]
            current = self.sandbox._wsl2_layout(backend, self.root)
            self.assertEqual(current["sharedReadOnlyBinds"], [{"name": "tool", "windows": str(self.root / "tool")}])

    def test_old_and_new_checkpoint_sources(self):
        ps = self.ps
        ps.init("sample", "codex")
        relative = "codex/runtime/runs/demo/run-lock.json"
        lock = self.root / relative
        lock.parent.mkdir(parents=True)
        lock.write_text('{"resources":[]}', encoding="utf-8")
        (lock.parent / "plan.json").write_text('{"stages":[{"id":"WORK"}]}', encoding="utf-8")
        cp = ps.checkpoint("sample", "demo", lock, "codex")
        self.assertEqual(cp["source"], relative)
        path = ps.state_path("sample")
        snapshot = path.read_bytes()
        self.assertEqual(ps._resolve_source(str(self.root.parent / "old" / relative), "codex"), lock)
        original = self.root.parent / "unmoved" / relative
        original.parent.mkdir(parents=True)
        original.write_bytes(lock.read_bytes())
        self.assertEqual(ps._resolve_source(str(original), "codex"), original)
        with self.assertRaisesRegex(ps.Reject, "MISSING_EXECUTOR"):
            ps._resolve_source("another/qoder/runtime/runs/demo/run-lock.json", "codex")
        with self.assertRaisesRegex(ps.Reject, "MISSING_EXECUTOR"):
            ps._resolve_source("../outside", "codex")
        with self.assertRaisesRegex(ps.Reject, "MISSING_INPUT"):
            ps.checkpoint("sample", "demo", original, "codex")
        self.assertEqual(path.read_bytes(), snapshot)
        self.assertEqual(cp["lockSha256"], hashlib.sha256(lock.read_bytes()).hexdigest())
        self.assertEqual(ps.handoff("sample", "demo", "next", "codex")["handoff"]["remaining"], ["WORK"])

    def test_isolated_roots_are_paired_and_disjoint(self):
        from types import SimpleNamespace
        k = self.kernel
        standard = self.root / "codex/runtime/runs"
        runs = self.root / "codex/runtime/tmp/runs"
        projects = runs.parent / "projects"
        args = SimpleNamespace(end="codex", runs_root=None)
        with patch.object(k, "_runs_root", return_value=standard):
            self.assertEqual(k._run_paths(args), standard)
            self.ps.set_root(projects)
            with self.assertRaisesRegex(self.ps.Reject, "DISPATCH_ROOT_INVALID"):
                k._run_paths(args)
            for bad in [projects, projects.parent, projects / "nested", standard, standard / "nested",
                        self.root / "other/runtime/tmp", self.root.parent / "outside"]:
                args.runs_root = str(bad)
                with self.assertRaisesRegex(self.ps.Reject, "DISPATCH_ROOT_INVALID"):
                    k._run_paths(args)
            args.runs_root = str(runs)
            self.assertEqual(k._run_paths(args), runs)
            self.assertFalse(runs.exists())


if __name__ == "__main__":
    unittest.main()
