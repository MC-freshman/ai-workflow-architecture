"""Read a platform's pinned configuration and registries. No business or installation actions."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys


ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6


def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / name).is_dir() for name in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    explicit = os.environ.get("AI_ROOT")
    if explicit:
        candidate = Path(explicit).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / name).is_dir() for name in ROOT_MARKERS):
            raise ValueError("ROOT_NOT_FOUND: AI_ROOT does not contain tool/, agent/ and software/")
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise ValueError(
                "ROOT_CONFLICT: AI_ROOT (%s) does not match script workspace root (%s); "
                "refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) "
                "or run the script inside AI_ROOT." % (resolved, script_root)
            )
        return resolved
    if script_root is not None:
        return script_root
    raise ValueError("ROOT_NOT_FOUND: cannot locate repo root containing tool/, agent/ and software/")


def _path(root, value):
    if (not isinstance(value, str) or not value or value != value.strip() or PureWindowsPath(value).drive
            or value.startswith("~") or any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00", "\r", "\n"))
            or any(segment in ("", "..", ".") for segment in value.split("/"))):
        raise ValueError("CONFIG_PATH_INVALID")
    path = root / value
    if path.resolve() != path:
        raise ValueError("CONFIG_PATH_INVALID")
    return path


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _probe(request, descriptor):
    root = _repo_root()
    platform = request["platformId"]
    if not re.fullmatch("[a-z][a-z0-9-]{1,30}", platform):
        raise ValueError("INVALID_PLATFORM")
    if descriptor != _path(root, platform + "/bridge/client-adapter.json"):
        raise ValueError("CLIENT_ROUTE_NOT_VERIFIED")
    if _read(descriptor)["platformId"] != platform or _sha(descriptor.read_bytes()) != request["adapterSha256"]:
        raise ValueError("CLIENT_ADAPTER_DRIFT")
    bridge = _read(_path(root, platform + "/bridge.json"))
    config_path = _path(root, bridge["runner"]["config"])
    if config_path.parent != descriptor.parent or bridge["platform"] != platform:
        raise ValueError("PLATFORM_CONFIG_ID_MISMATCH")
    data = config_path.read_bytes()
    config = json.loads(data.decode("utf-8-sig"))
    if config["platform"] != platform or _sha(data) != request["configSha256"]:
        raise ValueError("PLATFORM_CONFIG_ID_MISMATCH")
    pins = {}
    for key in ("contracts", "runner", "scannerRelease"):
        name = config[key]
        release = _path(root, name)
        if release.parent != root / "tool":
            raise ValueError("INVALID_RESOURCE_ROOT")
        pins[key] = {"path": name, "sha256": _sha((release / "SHA256SUMS").read_bytes())}
    digest = _sha(json.dumps(pins, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
    if digest != request["versionsSha256"] or not re.fullmatch("[a-f0-9]{64}", request["challenge"]):
        raise ValueError("CLIENT_BINDING_CHANGED")
    counts = {}
    for repo in ("tool", "agent", "software"):
        directory = _path(root, config[repo + "Root"])
        if directory != root / repo:
            raise ValueError("INVALID_REGISTRY_ROOT")
        registry = _read(directory / "registry.json")
        counts[repo] = sum(len(rows) for rows in registry.values() if isinstance(rows, list))
    return {"schema": "architecture-client-receipt/v1", "challenge": request["challenge"],
            "platformId": platform, "adapterSha256": _sha(descriptor.read_bytes()),
            "configSha256": _sha(data), "versionsSha256": digest, "registriesRead": counts,
            "client": "architecture-json-cli-client", "service": "platform-owned-json-cli",
            "transport": "json-cli", "businessRunExecuted": False, "nativeVendorClientVerified": False}


def _external_probe(request, transport):
    """Explicit third-party stdio probe only. Never start the retired shared service."""
    server = _read(transport)["server"]
    command = [server["executable"], *server["args"]]
    if (not Path(command[0]).is_absolute() or any(Path(s).name.lower() == "mcp_service.py" for s in command)
            or request.get("tool") != "architecture_probe"):
        raise ValueError("CLIENT_ROUTE_NOT_VERIFIED")
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "architecture-json-cli-client", "version": "0.4.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "architecture_probe", "arguments": request["arguments"]}},
    ]
    result = subprocess.run(command, input="".join(json.dumps(m) + "\n" for m in messages),
                            capture_output=True, check=True, timeout=20, encoding="utf-8",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    replies = {r["id"]: r["result"] for r in map(json.loads, result.stdout.splitlines()) if "id" in r}
    if not replies[1] or not any(t["name"] == "architecture_probe" for t in replies[2]["tools"]):
        raise ValueError("CLIENT_ROUTE_NOT_VERIFIED")
    receipt = json.loads(replies[3]["content"][0]["text"])
    receipt.update(client="architecture-json-cli-client", transport="mcp-stdio", nativeVendorClientVerified=False)
    return receipt


if __name__ == "__main__":
    request = json.load(sys.stdin)
    path = Path(sys.argv[1]).resolve()
    if path.name == "mcp-transport.json" and path.parent == Path.cwd().resolve():
        value = _external_probe(request, path)
    else:
        value = _probe(request, path)
    print(json.dumps(value))
