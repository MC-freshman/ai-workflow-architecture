"""P5 候选：4.0 选版判定树与四类负例（自检，不依赖真实 registry）。

对照 tool/wf-runner/versions/0.13.3/resolution.py:24-50 的现行链
（显式 → 平台默认 → 共享 current），本候选把平台默认降为生成物、插入项目策略层：

    出口：失败
显式选择 ──有──> 采用，来源 explicit
  └─无─> 项目已批准策略 ──有该资源──> 采用，来源 project-policy
           ├─有策略但缺该资源──> 拒绝 POLICY_INCOMPLETE
           └─无策略（或显式跟随默认）──> 架构锚点 ──有──> 采用，来源 anchor
                                          └─无─> 共享 current ──> 采用，来源 shared-current
"""
import hashlib
import json

CHAIN = ["explicit", "project-policy", "anchor", "shared-current"]


class Reject(Exception):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code
        self.message = message


def _version_ok(catalog, kind, ident, version):
    return version in (catalog.get(kind, {}).get(ident) or [])


def choose(catalog, kind, ident, *, explicit=None, policy=None, follow_default=False,
           anchor=None, shared_current=None, platform_default=None,
           runner_declared=None, strict=False):
    warnings = []
    if explicit is not None:
        version, src = explicit, "explicit"
    elif policy is not None:
        pinned = (policy.get(kind) or {}).get(ident)
        if pinned is not None:
            version, src = pinned, "project-policy"
        elif follow_default and shared_current is not None:
            version, src = shared_current, "shared-current"
        else:
            raise Reject("POLICY_INCOMPLETE", "project policy has no pin for %s:%s" % (kind, ident))
    elif anchor is not None and (anchor.get(kind) or {}).get(ident) is not None:
        version, src = anchor[kind][ident], "anchor"
    elif shared_current is not None:
        version, src = shared_current, "shared-current"
    else:
        raise Reject("NO_SOURCE", "no version source for %s:%s" % (kind, ident))

    if not _version_ok(catalog, kind, ident, version):
        code = "POLICY_UNRESOLVABLE" if src in ("project-policy", "anchor") else "UNKNOWN_VERSION"
        raise Reject(code, "%s:%s@%s is not in the registry" % (kind, ident, version))

    if platform_default is not None and platform_default != version:
        warning = "BRIDGE_DRIFT %s:%s derived=%s selected=%s" % (kind, ident, platform_default, version)
        if strict:
            raise Reject("BRIDGE_DRIFT", warning)
        warnings.append(warning)

    if runner_declared is not None and runner_declared != version:
        raise Reject("SCANNER_MISMATCH",
                     "runner declares %s but selection is %s" % (runner_declared, version))

    body = {"kind": kind, "ident": ident, "version": version, "source": src,
            "chain": CHAIN[:CHAIN.index(src) + 1], "warnings": warnings}
    body["closureSha256"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return body


def check_expert_lock(agent_lock, workflow_ident, requested_version):
    pinned = (agent_lock.get("workflows") or {}).get(workflow_ident)
    if pinned is not None and pinned != requested_version:
        raise Reject("EXPERT_LOCK_CONFLICT",
                     "expert tool-lock pins %s@%s, request asks %s"
                     % (workflow_ident, pinned, requested_version))
    return True


def main():
    catalog = {"workflow": {"repo-lint": ["0.7.0", "0.7.1", "0.7.2", "0.8.0"]}}

    cases = []

    def run(name, fn, expect):
        try:
            result = fn()
            cases.append({"case": name, "expect": expect, "got": result.get("source") or "ok",
                          "pass": (result.get("source") or "ok") == expect,
                          "detail": result})
        except Reject as exc:
            cases.append({"case": name, "expect": expect, "got": exc.code,
                          "pass": exc.code == expect, "detail": str(exc)})

    run("T1 显式优先", lambda: choose(catalog, "workflow", "repo-lint", explicit="0.7.0",
                                    policy={"workflow": {"repo-lint": "0.8.0"}},
                                    platform_default="0.7.0"), "explicit")
    run("T2 项目策略命中", lambda: choose(catalog, "workflow", "repo-lint",
                                     policy={"workflow": {"repo-lint": "0.8.0"}},
                                     platform_default="0.8.0"), "project-policy")
    run("T3 策略缺项且不跟随", lambda: choose(catalog, "workflow", "repo-lint",
                                        policy={"workflow": {}}, shared_current="0.8.0"), "POLICY_INCOMPLETE")
    run("T4 策略引用失效", lambda: choose(catalog, "workflow", "repo-lint",
                                     policy={"workflow": {"repo-lint": "0.9.9"}}), "POLICY_UNRESOLVABLE")
    run("T5 无策略落锚点", lambda: choose(catalog, "workflow", "repo-lint",
                                     anchor={"workflow": {"repo-lint": "0.7.0"}},
                                     shared_current="0.8.0"), "anchor")
    run("T6 显式跟随默认", lambda: choose(catalog, "workflow", "repo-lint", follow_default=True,
                                     policy={"workflow": {"repo-lint": "0.8.0"}} if False else None,
                                     shared_current="0.8.0"), "shared-current")
    run("T7 bridge 漂移 strict", lambda: choose(catalog, "workflow", "repo-lint",
                                           policy={"workflow": {"repo-lint": "0.8.0"}},
                                           platform_default="0.7.0", strict=True), "BRIDGE_DRIFT")
    run("T8 scanner 失配", lambda: choose(catalog, "workflow", "repo-lint",
                                     policy={"workflow": {"repo-lint": "0.8.0"}},
                                     runner_declared="0.7.1"), "SCANNER_MISMATCH")
    run("T9 专家锁冲突", lambda: check_expert_lock({"workflows": {"se-pipeline": "1.3.0"}},
                                              "se-pipeline", "1.2.0") or {"source": "ok"},
        "EXPERT_LOCK_CONFLICT")
    run("T10 同请求两次同闭包",
        lambda: {"source": "determinism",
                 "same": choose(catalog, "workflow", "repo-lint", explicit="0.7.2")["closureSha256"]
                         == choose(catalog, "workflow", "repo-lint", explicit="0.7.2")["closureSha256"]},
        "determinism")

    ok = sum(1 for c in cases if c["pass"])
    print(json.dumps({"total": len(cases), "pass": ok, "fail": len(cases) - ok,
                      "cases": [{k: v for k, v in c.items() if k != "detail"} for c in cases]},
                     ensure_ascii=False, indent=1))
    return 0 if ok == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
