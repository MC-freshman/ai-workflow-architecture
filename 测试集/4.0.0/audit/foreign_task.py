"""异类任务：对 <workspace-root>软件开发\\过滤广告 做只读清单一致性检查，并把结论写进项目状态。

断言（全部机器可判）：
  ① manifest.json 可解析且 version 非空
  ② manifest 引用的 background/content/popup 脚本确实存在
  ③ cosmetic.json 可解析且条目数 > 0
  ④ 检查前后项目文件数与哈希不变（零写入）
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(r"<workspace-root>软件开发\过滤广告")
EXT = ROOT / "extension"
STATE = Path(r"<workspace-root>\test_tmp")  # 占位，实际用 project_state 的固定根
KERNEL = Path(r"<workspace-root>\测试集\4.0.0\kernel")
sys.path.insert(0, str(KERNEL))
import project_state as ps  # noqa: E402


def snapshot(root):
    items = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            items[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return items


def main():
    before = snapshot(ROOT)
    checks = {}

    manifest_path = EXT / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    checks["manifestParses"] = True
    checks["version"] = manifest.get("version")
    checks["versionPresent"] = bool(manifest.get("version"))

    referenced = []
    for key in ("background", "action"):
        value = manifest.get(key)
        if isinstance(value, dict):
            for sub in ("service_worker", "default_popup"):
                if isinstance(value.get(sub), str):
                    referenced.append(value[sub])
    for cs in manifest.get("content_scripts", []) or []:
        for js in cs.get("js", []) or []:
            referenced.append(js)
    missing = [r for r in referenced if not (EXT / r).is_file()]
    checks["referenced"] = len(referenced)
    checks["missingReferenced"] = missing
    checks["allReferencedExist"] = not missing

    cosmetic = json.loads((EXT / "cosmetic.json").read_text(encoding="utf-8-sig"))
    entries = len(cosmetic) if isinstance(cosmetic, list) else len(cosmetic.keys())
    checks["cosmeticEntries"] = entries
    checks["cosmeticNonEmpty"] = entries > 0

    after = snapshot(ROOT)
    checks["filesBefore"] = len(before)
    checks["filesAfter"] = len(after)
    checks["zeroWrite"] = before == after

    passed = all([checks["versionPresent"], checks["allReferencedExist"],
                  checks["cosmeticNonEmpty"], checks["zeroWrite"]])

    try:
        ps.init("p-foreign", "workbuddy")
    except ps.Reject as exc:
        if exc.code != "PROJECT_EXISTS":
            raise
    entry = ps.record("p-foreign", "workbuddy",
                      {"task": "过滤广告 extension 清单一致性检查", "checks": checks, "passed": passed})

    body = json.dumps(entry["payload"], ensure_ascii=False, sort_keys=True)
    print(json.dumps({"passed": passed, "stateRev": entry["rev"],
                      "digest": hashlib.sha256(body.encode("utf-8")).hexdigest()[:16],
                      "checks": checks}, ensure_ascii=False, indent=1))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
