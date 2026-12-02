"""看 Python 实际收到的 argv 是什么：长度、是否含代理字符、能否被 JSON 序列化。"""
import json
import sys

arg = sys.argv[1] if len(sys.argv) > 1 else ""
report = {
    "len": len(arg),
    "repr": repr(arg)[:160],
    "hasSurrogate": any(0xD800 <= ord(ch) <= 0xDFFF for ch in arg),
    "surrogateCodepoints": [hex(ord(ch)) for ch in arg if 0xD800 <= ord(ch) <= 0xDFFF][:6],
    "encodableUtf8": True,
}
try:
    arg.encode("utf-8")
except UnicodeEncodeError as exc:
    report["encodableUtf8"] = False
    report["encodeError"] = str(exc)[:120]
try:
    report["jsonOk"] = len(json.dumps({"o": arg}, ensure_ascii=True)) > 0
except Exception as exc:  # noqa: BLE001
    report["jsonOk"] = False
    report["jsonError"] = str(exc)[:120]
print(json.dumps(report, ensure_ascii=True, indent=1))
