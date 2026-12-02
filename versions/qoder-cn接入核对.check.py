#!/usr/bin/env python3
"""qoder-cn 接入状态只读核对（方案Q 2026-11-27）。

用法：python -B versions/qoder-cn接入核对.check.py
输出：JSON（ok / residual / conflict 三类判定 + 证据）
退出码：0 = 无 conflict；1 = 存在 conflict（与方案Q 声明直接矛盾）

只读：不写任何被检对象。
"""
import datetime
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CN = ROOT / "qoder-cn"
QD = ROOT / "qoder"


def pinned(cfg, key):
    v = cfg.get(key)
    return pathlib.Path(v).name if isinstance(v, str) and v else None


def state():
    cfg_path = CN / "bridge/qoder-cn-config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig")) if cfg_path.is_file() else {}
    bridge_target = cfg.get("bridge")
    runs = CN / "runtime/runs"
    run_dirs = [d for d in runs.iterdir() if d.is_dir()] if runs.is_dir() else []
    last = max(run_dirs, key=lambda d: d.stat().st_mtime) if run_dirs else None
    statuses = {}
    for d in run_dirs:
        st = d / "state.json"
        if st.is_file():
            try:
                s = json.loads(st.read_text(encoding="utf-8-sig")).get("status")
            except ValueError:
                s = "unreadable"
        else:
            s = "no-state"
        statuses[s] = statuses.get(s, 0) + 1
    cap = CN / "bridge/capabilities.json"
    cap_platform = None
    cap_retired = False
    if cap.is_file():
        try:
            capdoc = json.loads(cap.read_text(encoding="utf-8-sig"))
            cap_platform = capdoc.get("platform")
            cap_retired = bool(capdoc.get("retired"))
        except ValueError:
            cap_platform = "unreadable"
    adapter = CN / "bridge/client-adapter.json"
    adapter_platform = None
    adapter_retired = False
    if adapter.is_file():
        try:
            addoc = json.loads(adapter.read_text(encoding="utf-8-sig"))
            adapter_platform = addoc.get("platformId")
            adapter_retired = bool(addoc.get("retired"))
        except ValueError:
            adapter_platform = "unreadable"
    return {
        "hasBridgeJson": (CN / "bridge.json").exists(),
        "configBridgeTarget": bridge_target,
        "configBridgeExists": bool(bridge_target) and pathlib.Path(bridge_target).exists(),
        "platform": cfg.get("platform"),
        "pinnedRunner": pinned(cfg, "runner"),
        "pinnedScanner": pinned(cfg, "scannerRelease"),
        "capabilitiesPlatform": cap_platform,
        "capabilitiesRetired": cap_retired,
        "clientAdapterPlatform": adapter_platform,
        "clientAdapterRetired": adapter_retired,
        "configDeprecated": bool(cfg.get("deprecated")),
        "runCount": len(run_dirs),
        "runStatuses": statuses,
        "lastRun": last.name if last else None,
        "lastRunMtime": datetime.datetime.fromtimestamp(last.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if last else None,
        "runningCount": sum(v for k, v in statuses.items() if k in ("prepared", "running")),
        "qoderTodayRuns": len([d for d in (QD / "runtime/runs").iterdir() if d.is_dir() and "20261127" in d.name]) if (QD / "runtime/runs").is_dir() else 0,
    }


def verdict(s):
    out = []

    def add(i, v, ev, cons):
        out.append({"id": i, "verdict": v, "evidence": ev, "consequence": cons})

    add("Q1", "ok" if not s["hasBridgeJson"] else "residual",
        f"qoder-cn/bridge.json exists={s['hasBridgeJson']}",
        "声称不拥有 bridge.json" if not s["hasBridgeJson"] else "仍存在 bridge.json，与声明不符")

    add("Q2", "residual" if (not s["configBridgeExists"] and not s["configDeprecated"]) else "ok",
        f"config.bridge={s['configBridgeTarget']} exists={s['configBridgeExists']} deprecated={s['configDeprecated']}",
        "config 的 bridge 字段悬空且未标废弃，误用即失败" if (not s["configBridgeExists"] and not s["configDeprecated"]) else "悬空但有 deprecated 标记，误用可识别")

    add("Q3", "ok" if s["runningCount"] == 0 else "residual",
        f"runs={s['runCount']} statuses={s['runStatuses']}",
        "无在途 run，旧数据可安全只读" if s["runningCount"] == 0 else "存在在途 run，不能当只读历史")

    add("Q4", "conflict" if (s["capabilitiesPlatform"] == "qoder-cn" and not s["capabilitiesRetired"]) else "ok",
        f"capabilities.platform={s['capabilitiesPlatform']} retired={s['capabilitiesRetired']}",
        "仍以 platform=qoder-cn 声明能力且未标 retired，按目录枚举的平台工具会把它当在册平台" if (s["capabilitiesPlatform"] == "qoder-cn" and not s["capabilitiesRetired"]) else "已标 retired 或未声明为独立平台")

    add("Q5", "residual" if ((s["pinnedRunner"], s["pinnedScanner"]) != ("0.13.2", "0.7.1") and not s["configDeprecated"]) else "ok",
        f"pinned runner={s['pinnedRunner']} scanner={s['pinnedScanner']} deprecated={s['configDeprecated']}",
        "仍钉旧版且未标废弃，若被当活配置会显示假代差" if ((s["pinnedRunner"], s["pinnedScanner"]) != ("0.13.2", "0.7.1") and not s["configDeprecated"]) else "已标废弃，不参与代差判定")

    add("Q6", "ok" if s["qoderTodayRuns"] > 0 else "residual",
        f"qoder 今日新增 run 目录={s['qoderTodayRuns']}",
        "qoder 侧确有承接" if s["qoderTodayRuns"] > 0 else "未见 qoder 侧新增，承接未证实")

    add("Q7", "residual" if (s["clientAdapterPlatform"] == "qoder-cn" and not s["clientAdapterRetired"]) else "ok",
        f"client-adapter.platformId={s['clientAdapterPlatform']} retired={s['clientAdapterRetired']}",
        "仍以 qoder-cn 声明客户端接入且未标 retired，管理台若读取会把它当可接入客户端" if (s["clientAdapterPlatform"] == "qoder-cn" and not s["clientAdapterRetired"]) else "已标 retired 或未声明为 qoder-cn 客户端")

    add("Q8", "ok" if (s["capabilitiesRetired"] and s["configDeprecated"] and s["clientAdapterRetired"]) else "residual",
        f"capabilities.retired={s['capabilitiesRetired']} config.deprecated={s['configDeprecated']} adapter.retired={s['clientAdapterRetired']}",
        "三处 retired/deprecated 标记不一致，存在半退役态" if not (s["capabilitiesRetired"] and s["configDeprecated"] and s["clientAdapterRetired"]) else "三处标记一致，退役完整")
    return out


def main():
    s = state()
    v = verdict(s)
    conflicts = [x for x in v if x["verdict"] == "conflict"]
    residual = [x for x in v if x["verdict"] == "residual"]
    print(json.dumps({
        "schema": "qoder-cn-adoption-check/v1",
        "checkedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "state": s,
        "verdicts": v,
        "conflicts": len(conflicts),
        "residual": len(residual),
        "ok": not conflicts,
    }, ensure_ascii=False, indent=1))
    return 1 if conflicts else 0


if __name__ == "__main__":
    sys.exit(main())
