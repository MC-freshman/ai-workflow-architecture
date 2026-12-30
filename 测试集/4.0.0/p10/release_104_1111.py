"""发布 _gateway 1.0.4（D-3：invoke 网络层异常收敛）与 team-group 1.1.1（D-2：fanout 守卫）。"""
import hashlib
import json
import shutil
from pathlib import Path

enc = "utf-8"


def sums(d):
    lines = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS":
            lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(d).as_posix())
    (d / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")


# ---------- _gateway 1.0.4 ----------
gsrc = Path(r"<workspace-root>\software\_gateway\versions\1.0.3")
gdst = Path(r"<workspace-root>\software\_gateway\versions\1.0.4")
if gdst.exists():
    raise SystemExit("gateway 1.0.4 exists")
shutil.copytree(gsrc, gdst)
gw = gdst / "gateway.py"
text = gw.read_text(encoding=enc)

OLD_MCP = """        elif manifest['kind'] == 'mcp-stdio':
            proc = subprocess.run([prefix[0], str(body), json.dumps({'capability': capability['name'],
                                                          'arguments': arguments}, ensure_ascii=False)],
                                  capture_output=True, timeout=int(invocation.get('timeout') or 300),
                                  cwd=str(body.parent), env=child_env(self.config))
            payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
        else:
            payload = self.post(invocation['endpoint'], {'capability': capability['name'],
                                                         'arguments': arguments})
            _write_request('dispatched-completed')"""
NEW_MCP = """        elif manifest['kind'] == 'mcp-stdio':
            proc = subprocess.run([prefix[0], str(body), json.dumps({'capability': capability['name'],
                                                          'arguments': arguments}, ensure_ascii=False)],
                                  capture_output=True, timeout=int(invocation.get('timeout') or 300),
                                  cwd=str(body.parent), env=child_env(self.config))
            try:
                payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
            except Exception as exc:
                _write_request('dispatched-uncertain')
                raise Reply('TRANSPORT_UNREACHABLE', 'body returned no structured response: ' + str(exc)[:160],
                            {'softwareId': manifest['id'],
                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None)})
        else:
            try:
                payload = self.post(invocation['endpoint'], {'capability': capability['name'],
                                                             'arguments': arguments})
            except Exception as exc:
                _write_request('dispatched-uncertain')
                raise Reply('TRANSPORT_UNREACHABLE', 'endpoint unreachable or invalid response: ' + str(exc)[:160],
                            {'softwareId': manifest['id'], 'endpoint': invocation.get('endpoint')})
            _write_request('dispatched-completed')"""
for old, new in ((OLD_MCP, NEW_MCP),):
    if old not in text:
        raise SystemExit("ANCHOR MISS gateway")
    text = text.replace(old, new, 1)
text = text.replace("GATEWAY_VERSION = '1.0.3'", "GATEWAY_VERSION = '1.0.4'", 1)
gw.write_text(text, encoding=enc, newline="\n")
manifest = json.loads((gdst / "manifest.json").read_text(encoding="utf-8-sig"))
manifest["version"] = "1.0.4"
(gdst / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                    encoding=enc, newline="\n")
(gdst / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "_gateway", "version": "1.0.4",
    "derivedFrom": "1.0.3",
    "reason": "D-3 修复：mcp-stdio/mcp-http 的 invoke 网络层异常与无结构响应收敛为 "
              "TRANSPORT_UNREACHABLE 并记 dispatched-uncertain。1.0.3 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
sums(gdst)
gcur = Path(r"<workspace-root>\software\_gateway\current.json")
gold = json.loads(gcur.read_text(encoding="utf-8-sig"))["version"]
gcur.write_text(json.dumps({"version": "1.0.4"}, ensure_ascii=False, indent=1) + "\n",
                encoding=enc, newline="\n")

# ---------- team-group 1.1.1 ----------
tsrc = Path(r"<workspace-root>\tool\team-group\versions\1.1.0")
tdst = Path(r"<workspace-root>\tool\team-group\versions\1.1.1")
if tdst.exists():
    raise SystemExit("team-group 1.1.1 exists")
shutil.copytree(tsrc, tdst)
td = tdst / "wfat_driver.py"
ttext = td.read_text(encoding=enc)
OLD_FAN = """        overall = "ok" if ok == len(rows) else ("failed" if ok == 0 else "partial")
        body = {"schema": "ai-team-fanout/v1", "stageId": sid, "branches": rows, "status": overall}"""
NEW_FAN = """        failed = [r for r in rows if r["status"] != "completed"]
        if failed:
            raise Rejected("BRANCH_NOT_SUCCEEDED",
                           "fanout branches not all completed: "
                           + ", ".join("%s=%s" % (r["childRunId"], r["status"]) for r in failed))
        overall = "ok"
        body = {"schema": "ai-team-fanout/v1", "stageId": sid, "branches": rows, "status": overall}"""
if OLD_FAN not in ttext:
    raise SystemExit("ANCHOR MISS team-group")
ttext = ttext.replace(OLD_FAN, NEW_FAN, 1)
td.write_text(ttext, encoding=enc, newline="\n")
tmanifest = json.loads((tdst / "manifest.json").read_text(encoding="utf-8-sig"))
tmanifest["version"] = "1.1.1"
(tdst / "manifest.json").write_text(json.dumps(tmanifest, ensure_ascii=False, indent=1) + "\n",
                                    encoding=enc, newline="\n")
(tdst / "SOURCE.json").write_text(json.dumps({
    "schema": "ai-release-source/v1", "softwareId": "team-group", "version": "1.1.1",
    "derivedFrom": "1.1.0",
    "reason": "D-2 修复：complete-fanout 前置全部分支 completed，否则 Rejected(BRANCH_NOT_SUCCEEDED) "
              "并点名子 run；不再把未完成分支封存进父证据。1.1.0 字节零改动。",
    "date": "2026-11-30"}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
sums(tdst)
tcur = Path(r"<workspace-root>\tool\team-group\current.json")
told = json.loads(tcur.read_text(encoding="utf-8-sig"))["version"]
tcur.write_text(json.dumps({"version": "1.1.1"}, ensure_ascii=False, indent=1) + "\n",
                encoding=enc, newline="\n")

print(json.dumps({"gateway": {"released": "1.0.4", "oldPointer": gold},
                  "teamGroup": {"released": "1.1.1", "oldPointer": told}},
                 ensure_ascii=False, indent=1))
