"""发布 _gateway 1.0.3 候选：复制 1.0.2 → 打两处补丁 → 重出 SHA256SUMS → 切 current。

补丁 A（live 探测）：cli-wrapper/mcp-stdio 的 live 探测不再问 `--tools`（D-60），
  改跑配方 verify.versionCall + expectedVersionOutput；通过则 live==frozen。
补丁 B（异常收敛）：call() 里 live 探测的任何非 Reply 异常收敛为 TRANSPORT_UNREACHABLE（D-3 族）。
不改 1.0.2 任一字节；current.json 切换前记录旧值。
"""
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(r"<workspace-root>\software\_gateway")
SRC = ROOT / "versions" / "1.0.2"
DST = ROOT / "versions" / "1.0.3"
enc = "utf-8"

OLD_LIVE = """            proc = subprocess.run([interpreter, str(body), '--tools'], capture_output=True, timeout=60,
                                  cwd=str(body.parent), env=child_env(self.config))
            payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])"""
NEW_LIVE = """            verify = manifest.get('verify') or {}
            version_call = verify.get('versionCall') or []
            expected = verify.get('expectedVersionOutput') or ''
            if not version_call:
                raise Reply('CAPABILITY_UNAVAILABLE', 'recipe declares no versionCall for the live probe',
                            {'softwareId': manifest['id']})
            argv = []
            for token in version_call:
                if token == '${pythonPath}/python.exe':
                    argv.append((self.config.get('interpreterAliases') or {}).get('PPython') or interpreter)
                elif Path(token).is_absolute():
                    argv.append(token)
                else:
                    argv.append(str(body.parent / token))
            proc = subprocess.run(argv, capture_output=True, timeout=60,
                                  cwd=str(body.parent), env=child_env(self.config))
            out = (proc.stdout or b'').decode('utf-8', 'replace')
            if proc.returncode != 0 or (expected and expected not in out):
                raise Reply('CAPABILITY_UNAVAILABLE', 'live version probe failed against the frozen recipe',
                            {'softwareId': manifest['id'], 'exit': proc.returncode,
                             'expected': expected})
            payload = {'tools': [c['name'] for c in snapshot['capabilities']]}"""

OLD_CALL = """        frozen = sorted(c['name'] for c in snapshot['capabilities'])
        live = sorted(self.live_capabilities(manifest))"""
NEW_CALL = """        frozen = sorted(c['name'] for c in snapshot['capabilities'])
        try:
            live = sorted(self.live_capabilities(manifest, snapshot))
        except Reply:
            raise
        except Exception as exc:
            raise Reply('TRANSPORT_UNREACHABLE', 'live capability probe crashed: ' + str(exc)[:200],
                        {'softwareId': software_id})"""

OLD_DEF = "    def live_capabilities(self, manifest):"
NEW_DEF = "    def live_capabilities(self, manifest, snapshot):"


def main():
    if DST.exists():
        print("1.0.3 already exists; aborting to avoid overwrite")
        return 1
    shutil.copytree(SRC, DST)

    gw = DST / "gateway.py"
    text = gw.read_text(encoding=enc)
    for old, new in ((OLD_LIVE, NEW_LIVE), (OLD_CALL, NEW_CALL), (OLD_DEF, NEW_DEF)):
        if old not in text:
            print("ANCHOR MISS:", old[:60])
            return 1
        text = text.replace(old, new, 1)
    gw.write_text(text, encoding=enc, newline="\n")

    manifest = json.loads((DST / "manifest.json").read_text(encoding="utf-8-sig"))
    manifest["version"] = "1.0.3"
    (DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                       encoding=enc, newline="\n")

    (DST / "SOURCE.json").write_text(json.dumps({
        "schema": "ai-release-source/v1",
        "softwareId": "_gateway",
        "version": "1.0.3",
        "derivedFrom": "1.0.2",
        "reason": "P10 成功面：cli-wrapper live 探测改用配方 versionCall（D-60 修法），"
                  "探测异常收敛为 TRANSPORT_UNREACHABLE（D-3 族修法）。1.0.2 字节零改动。",
        "date": "2026-11-30",
    }, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")

    lines = []
    for p in sorted(DST.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS":
            rel = p.relative_to(DST).as_posix()
            lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + rel)
    (DST / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")

    cur = ROOT / "current.json"
    old_pointer = json.loads(cur.read_text(encoding="utf-8-sig"))["version"]
    cur.write_text(json.dumps({"version": "1.0.3"}, ensure_ascii=False, indent=1) + "\n",
                   encoding=enc, newline="\n")
    print(json.dumps({"released": "1.0.3", "oldPointer": old_pointer, "newPointer": "1.0.3",
                      "files": sorted(p.name for p in DST.iterdir())}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
