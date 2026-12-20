#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""environment-renderer / check.py — P4 机器门。

一条命令出 pass/fail digest：
  - 四段齐全（段名与顺序固定）
  - ≤5 行（默认 4 行），单行 ≤80 字
  - 正文无禁用词（词表第一档）、无只进证据段的值（错误码 / 版本 / 路径 / run id / 哈希 / D-编号）
  - 五类触发样例覆盖：run 关闭 / 拒绝 / 升级提示 / 状态查询 / agent 追问
  - 机器信封仍在（机器通道与输入同一对象，序列化后逐字相同）
  - 词表与字段清单单一源、无重复；SHA256SUMS 可逐文件复算
通知（环境变化通知）按 1-E 试行口径单列：校验单行 ≤80 字、同一事件只发一条，
**不参与放行判定**（TRIAL 行不计入 digest，不影响 exit code）。

用法：python tool/environment-renderer/versions/0.1.0/check.py
退出码：0 = 机器门 PASS；1 = 有 gating 失败。
"""

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True  # 不在版本目录里留 __pycache__

import render as renderer  # noqa: E402

VERSION = "0.1.0"
REQUIRED_TERMS = [
    "run-lock", "stateRev", "briefRev", "tool-lock", "快照", "current",
    "declaredAbsent", "乐观并发", "profileRef", "domainProfile", "binding", "错误码",
]
REQUIRED_SECTIONS = ["发生了什么", "为什么", "下一步", "证据"]
REQUIRED_NEW_WORDS = ["仓库最新", "harness", "漂移"]
FIVE_TRIGGERS = {"run-关闭", "拒绝", "升级提示", "状态查询", "agent-追问"}
EVIDENCE_LITERALS = ("错误码", "哈希", "D-编号", "run id")
VALUE_PATTERNS = [
    (r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", "错误码值"),
    (r"\b\d+\.\d+\.\d+\b", "版本值"),
    (r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.~-]+)+", "路径值"),
    (r"\brun-[A-Za-z0-9][A-Za-z0-9-]{5,}\b", "run id 值"),
    (r"\b[0-9a-f]{32,}\b", "哈希值"),
    (r"\bD-\d+\b", "D-编号"),
    (r"[{}\[\]\"]", "英文 JSON"),
]

STATUS_SAMPLE = {
    "schemaVersion": "ai-summary-event/v1",
    "event": "status-query",
    "projectId": "p-arch-docs",
    "stateRev": 12,
    "runs": [
        {"runId": "run-20261211-0940", "state": "running", "current": True},
        {"runId": "run-20261211-0915", "state": "succeeded", "current": False},
    ],
    "nextStep": "需要细看哪个任务，就说「详情」加编号。",
    "detailRef": "share/projects/p-arch-docs/state.json",
}

QUESTION_SAMPLE = {
    "schemaVersion": "ai-summary-event/v1",
    "event": "agent-question",
    "runId": "run-20261211-0940",
    "topic": "为什么这次运行停在等待确认",
    "pendingDecision": "是否跳过其中一个门",
    "detailRef": "runtime/runs/run-20261211-0940/question-pending.json",
}


class GateFailure(AssertionError):
    pass


def fail(message):
    raise GateFailure(message)


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def banned_hits(wordlist, text):
    hits = []
    for term in wordlist.get("terms", []):
        if term.get("tier") != "banned":
            continue
        internal = term["internal"]
        if re.fullmatch(r"[A-Za-z0-9 _-]+", internal):
            pattern = r"(?<![A-Za-z0-9_])" + re.escape(internal) + r"(?![A-Za-z0-9_])"
            if re.search(pattern, text, re.IGNORECASE):
                hits.append(internal)
        elif internal in text:
            hits.append(internal)
    for literal in EVIDENCE_LITERALS:
        if literal in text:
            hits.append(literal)
    for pattern, label in VALUE_PATTERNS:
        if re.search(pattern, text):
            hits.append(label)
    return hits


def validate_summary(result, wordlist):
    if result.get("kind") != "summary":
        fail("不是摘要形态：" + str(result.get("kind")))
    lines = result.get("lines") or []
    if not 4 <= len(lines) <= 5:
        fail("行数 " + str(len(lines)) + "，应为 4–5 行")
    sections = wordlist["sections"]
    if len(lines) == 4:
        for index, name in enumerate(sections):
            if not lines[index].startswith(name + "："):
                fail("第 " + str(index + 1) + " 行不是「" + name + "」段")
        evidence_index = 3
    else:
        # 硬顶 5 行：只有「下一步」可多占一行，续行紧跟其后、以全角空格起头
        for index in range(3):
            if not lines[index].startswith(sections[index] + "："):
                fail("第 " + str(index + 1) + " 行不是「" + sections[index] + "」段")
        if not lines[3].startswith("　"):
            fail("第 4 行必须是「下一步」的续行（全角空格起头）")
        if not lines[4].startswith(sections[3] + "："):
            fail("5 行形态的最后一行必须是「证据」段")
        evidence_index = 4
    for index, line in enumerate(lines):
        if not 1 <= len(line) <= renderer.MAX_LINE_CHARS:
            fail("第 " + str(index + 1) + " 行长度 " + str(len(line)) + " 超 80 字")
    body = "\n".join(lines[:evidence_index])
    hits = banned_hits(wordlist, body)
    if hits:
        fail("正文含禁用词或只进证据段的值：" + "、".join(hits))
    evidence = lines[evidence_index]
    if len(evidence) <= len(sections[3]) + 1:
        fail("证据段为空（无内容应写「无」）")
    if "。" in evidence or "；" in evidence:
        fail("证据段出现句子，不是引用")
    if re.search(r"[\u4e00-\u9fff]{20,}", evidence):
        fail("证据段出现长句，不是引用")
    if len(set(lines)) != len(lines):
        fail("输出内有重复行")


def assert_machine(result, doc):
    if result.get("machine") is not doc:
        fail("机器通道不是输入原对象")
    left = json.dumps(result["machine"], ensure_ascii=False, sort_keys=True)
    right = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    if left != right:
        fail("机器通道与输入不一致")


def verify_sums():
    sums_path = os.path.join(HERE, "SHA256SUMS")
    if not os.path.isfile(sums_path):
        fail("缺 SHA256SUMS（发布步骤未跑）")
    listed = {}
    with open(sums_path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip("\n")
            if not line.strip():
                continue
            digest, rel = line.split("  ", 1)
            listed[rel] = digest
    actual = set()
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [name for name in dirnames if name != "__pycache__"]
        for filename in filenames:
            rel = os.path.relpath(os.path.join(dirpath, filename), HERE).replace(os.sep, "/")
            if rel == "SHA256SUMS" or rel.endswith(".pyc"):
                continue
            actual.add(rel)
    if set(listed) != actual:
        missing = sorted(actual - set(listed))
        stale = sorted(set(listed) - actual)
        fail("SHA256SUMS 文件集不符：缺 " + str(missing) + "，多 " + str(stale))
    for rel, digest in listed.items():
        with open(os.path.join(HERE, rel), "rb") as handle:
            if hashlib.sha256(handle.read()).hexdigest() != digest:
                fail("SHA256SUMS 摘要不符：" + rel)


def resource_root():
    """资源根（扁平模型）：目标态 tool/<id>/ 即 HERE；过渡期 tool/<id>/versions/<v>/ 的上一级。"""
    parent = os.path.dirname(HERE)
    if os.path.basename(parent) == "versions":
        return os.path.dirname(parent)
    return HERE


def check_root_and_manifest():
    root = resource_root()
    sums_path = os.path.join(root, "SHA256SUMS")
    if not os.path.isfile(sums_path):
        fail("资源根缺 SHA256SUMS（发布步骤未跑）：" + root)
    with open(sums_path, "rb") as handle:
        content = hashlib.sha256(handle.read()).hexdigest()
    manifest = load_json(os.path.join(HERE, "manifest.json"))
    if manifest.get("schema") != "ai-governance-tool/v1":
        fail("manifest schema 不是 ai-governance-tool/v1")
    if manifest.get("id") != "environment-renderer" or manifest.get("version") != VERSION:
        fail("manifest id/version 与资源不符")
    if manifest.get("invocable") is not False:
        fail("invocable 必须为 false（不进 /wf 分母）")
    if (manifest.get("runtime") or {}).get("python") != ">=3.9":
        fail("runtime.python 必须声明 >=3.9")
    return content


def check_wordlist(wordlist):
    tiers = [tier.get("id") for tier in wordlist.get("tiers") or []]
    if tiers != ["banned", "proper", "evidence"]:
        fail("三档必须是 banned / proper / evidence")
    terms = wordlist.get("terms") or []
    internals = [term.get("internal") for term in terms]
    folded = [str(name).lower() for name in internals]
    if len(folded) != len(set(folded)):
        fail("词表有重复词条")
    for required in REQUIRED_TERMS:
        if required not in internals:
            fail("词表缺必需词：" + required)
    for term in terms:
        tier = term.get("tier")
        if tier == "banned" and not term.get("user"):
            fail("禁用档缺用户词：" + str(term.get("internal")))
        if tier == "proper":
            gloss = term.get("gloss") or ""
            if not 0 < len(gloss) <= wordlist["rules"]["properGlossMaxChars"]:
                fail("专名解释须 ≤15 字：" + str(term.get("internal")))
    users = [term.get("user") for term in terms if term.get("tier") == "banned"]
    if len(users) != len(set(users)):
        fail("用户词重复")
    for word in REQUIRED_NEW_WORDS:
        matched = [term for term in terms if term.get("internal") == word]
        if not matched or matched[0].get("tier") != "proper" or not matched[0].get("new"):
            fail("新词必须按专名档登记：" + word)
    evidence_term = [term for term in terms if term.get("internal") == "错误码"]
    if not evidence_term or evidence_term[0].get("tier") != "evidence":
        fail("「错误码」必须只在证据档")
    kinds = wordlist.get("evidenceOnlyKinds") or []
    if kinds != ["错误码", "版本", "路径", "run id", "哈希", "D-编号"]:
        fail("evidenceOnlyKinds 必须是六类引用")


def check_wordlist_sections(wordlist):
    if wordlist.get("sections") != REQUIRED_SECTIONS:
        fail("四段名或顺序不符")
    actions = wordlist.get("actions") or {}
    if actions.get("upgradeConfirm") != "确认升级" or actions.get("upgradeDefer") != "暂不":
        fail("升级动作名必须是「确认升级 / 暂不」")
    if actions.get("detail") != "详情":
        fail("固定「详情」动作缺失")
    if actions.get("approvals") != ["重选", "跳过", "修环境", "停止"]:
        fail("四个审批动作不符")
    rules = wordlist.get("rules") or {}
    if rules.get("defaultLines") != 4 or rules.get("hardMaxLines") != 5 or rules.get("maxLineChars") != 80:
        fail("长度口径不是 4/5/80")
    if renderer.load_wordlist() != wordlist:
        fail("渲染器与机器门读到的词表不是同一份（单一源破坏）")


def check_fields(fields):
    if fields.get("schema") != "ai-summary-fields/v1":
        fail("fields.json schema 不符")
    tickets = fields.get("tickets") or {}
    expected = ["T1", "T2", "T3", "T4", "T5", "T6", "T7"]
    if sorted(tickets) != expected:
        fail("字段清单必须覆盖 T1–T7")
    for ticket_id, ticket in tickets.items():
        items = ticket.get("fields") or []
        if not items:
            fail(ticket_id + " 没有字段")
        for item in items:
            if item.get("mode") not in ("direct", "link"):
                fail(ticket_id + " 字段 mode 必须是 direct 或 link：" + str(item.get("name")))
            if not item.get("carrier"):
                fail(ticket_id + " 字段缺 carrier（直接放或链接的去处）：" + str(item.get("name")))
    if "wordlist.json" not in str((fields.get("rules") or {}).get("wording", "")):
        fail("字段清单须声明用词随 wordlist.json（单一源）")


def check_brief_and_runs(fields):
    brief = fields.get("brief") or {}
    segments = brief.get("segments") or []
    expected = ["目标/范围", "决策/术语", "未决/下一步", "变更/对齐", "证据/验收", "环境/权限", "交接说明"]
    if segments != expected:
        fail("T3 七段 brief 不符")
    runs = fields.get("runs") or {}
    if runs.get("machineChannel") != "runs[]":
        fail("runs 机器通道必须叫 runs[]")
    if runs.get("selection") != "当前 run + 最近一个已终态 run；其余只给 ID。":
        fail("runs 选取规则不是单一源口径")
    for name in ("lockSha256", "contentManifestSha256"):
        if name not in (runs.get("entryFields") or []):
            fail("runs[] 缺字段：" + name)


def check_renderer_limits(wordlist):
    long_text = "长" * 100
    sections = {name: long_text for name in wordlist["sections"]}
    lines = renderer._assemble(sections, wordlist)
    if not 4 <= len(lines) <= 5:
        fail("长文本压力样行数越界：" + str(len(lines)))
    if any(len(line) > renderer.MAX_LINE_CHARS for line in lines):
        fail("长文本压力样有行超 80 字")
    if len(lines) == 5:
        if not lines[3].startswith("　") or not lines[4].startswith(wordlist["sections"][3] + "："):
            fail("长文本压力样续行位置不对（只允许「下一步」多占一行）")
    short = renderer._assemble({name: "好" for name in wordlist["sections"]}, wordlist)
    if len(short) != 4:
        fail("默认应输出 4 行")


def check_runs_selection(wordlist):
    doc = {
        "runs": [
            {"runId": "run-1-aaaaaa", "state": "running", "current": True},
            {"runId": "run-2-bbbbbb", "state": "succeeded"},
            {"runId": "run-3-cccccc", "state": "failed"},
        ]
    }
    runs, current, last_terminal, others = renderer._pick_runs(doc)
    if len(runs) != 3 or not current or current.get("runId") != "run-1-aaaaaa":
        fail("选取规则：当前 run 识别错误")
    if not last_terminal or last_terminal.get("runId") != "run-2-bbbbbb":
        fail("选取规则：最近一个已终态 run 识别错误")
    if [item.get("runId") for item in others] != ["run-3-cccccc"]:
        fail("选取规则：其余 run 应只留 ID")
    res = renderer.render_document(STATUS_SAMPLE, wordlist)
    if "run-20261211-0915" not in res["lines"][3]:
        fail("状态查询证据段缺最近终态 run id")
    if "run-20261211-0940" not in res["lines"][3]:
        fail("状态查询证据段缺当前 run id")


def render_fixture(name, wordlist):
    doc = load_json(os.path.join(HERE, "fixtures", name))
    return doc, renderer.render_document(doc, wordlist)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except (AttributeError, ValueError):
            pass
    rows = []
    trial_rows = []

    def record(label, fn):
        try:
            detail = fn() or ""
            rows.append((label, True, detail))
            return True
        except (GateFailure, AssertionError, KeyError, TypeError, ValueError) as exc:
            rows.append((label, False, str(exc) or exc.__class__.__name__))
            return False

    def trial(label, fn):
        try:
            detail = fn() or ""
            trial_rows.append((label, True, detail))
        except (GateFailure, AssertionError, KeyError, TypeError, ValueError) as exc:
            trial_rows.append((label, False, str(exc) or exc.__class__.__name__))

    wordlist = load_json(os.path.join(HERE, "wordlist.json"))
    fields = load_json(os.path.join(HERE, "fields.json"))

    record("root+manifest", lambda: (
        "resource root SHA256SUMS " + check_root_and_manifest()[:12] + "；manifest " + VERSION
    ))
    record("wordlist-single-source", lambda: (
        str(len(wordlist.get("terms", []))) + " terms / 3 tiers; required 12 covered; no duplicates"
        if check_wordlist(wordlist) is None else ""
    ))
    record("wordlist-sections-actions", lambda: (
        "四段 + 确认升级/暂不 + 四个审批动作" if check_wordlist_sections(wordlist) is None else ""
    ))
    record("fields-T1-T7", lambda: (
        "T1–T7 全有；mode ∈ {direct, link}；carrier 齐全" if check_fields(fields) is None else ""
    ))
    record("fields-brief-runs", lambda: (
        "T3 七段 brief + runs[] + 选取规则单一源" if check_brief_and_runs(fields) is None else ""
    ))
    record("renderer-limits", lambda: (
        "默认 4 行 / 硬顶 5 行 / 单行 <=80" if check_renderer_limits(wordlist) is None else ""
    ))
    record("runs-selection-rule", lambda: (
        "当前 + 最近终态 + 其余只给 ID" if check_runs_selection(wordlist) is None else ""
    ))

    samples = []
    fixtures = [
        ("success.json", "run-closed"),
        ("rejection.json", "rejection"),
        ("upgrade.json", "upgrade"),
    ]
    for name, expected in fixtures:
        def run_fixture(name=name, expected=expected):
            doc, result = render_fixture(name, wordlist)
            if result.get("trigger") != expected:
                fail(name + " 触发判成 " + str(result.get("trigger")))
            validate_summary(result, wordlist)
            assert_machine(result, doc)
            samples.append((doc, result))
            return name + " -> " + result["triggerClass"] + "，" + str(len(result["lines"])) + " 行"
        record("fixture-" + name, run_fixture)

    def run_inline(name, doc, expected):
        result = renderer.render_document(doc, wordlist)
        if result.get("trigger") != expected:
            fail(name + " 触发判成 " + str(result.get("trigger")))
        validate_summary(result, wordlist)
        assert_machine(result, doc)
        samples.append((doc, result))
        return name + " -> " + result["triggerClass"]

    record("trigger-status-query", lambda: run_inline("status-query", STATUS_SAMPLE, "status"))
    record("trigger-agent-question", lambda: run_inline("agent-question", QUESTION_SAMPLE, "question"))

    def five_triggers():
        classes = {result["triggerClass"] for _, result in samples}
        if classes != FIVE_TRIGGERS:
            fail("五类触发覆盖不全：" + "、".join(sorted(classes)))
        return "、".join(sorted(classes))
    record("five-triggers", five_triggers)

    def machine_envelope():
        if len(samples) != 5:
            fail("机器信封样数应为 5，实际 " + str(len(samples)))
        for doc, result in samples:
            assert_machine(result, doc)
        return "5 个样例机器通道与输入逐字一致"
    record("machine-envelope", machine_envelope)

    record("sha256sums", lambda: ("可逐文件复算" if verify_sums() is None else ""))

    # ---- 试行：通知（1-E：不参与放行判定，不计入 digest） ----
    def trial_notice_line():
        doc, result = render_fixture("notification.json", wordlist)
        if result.get("kind") != "notification":
            fail("通知样例不是单行形态")
        lines = result.get("lines") or []
        if len(lines) != 1:
            fail("通知必须单行")
        if len(lines[0]) > renderer.MAX_LINE_CHARS:
            fail("通知行超 80 字")
        if any(lines[0].startswith(name + "：") for name in wordlist["sections"]):
            fail("通知不是四段式")
        return "单行 " + str(len(lines[0])) + " 字 <=80"
    trial("notification-single-line", trial_notice_line)

    def trial_notice_dedupe():
        gate = renderer.NotificationGate()
        doc, _ = render_fixture("notification.json", wordlist)
        first = renderer.render_document(doc, wordlist, gate=gate)
        second = renderer.render_document(doc, wordlist, gate=gate)
        other = dict(doc)
        other["eventKey"] = "rerender-20261211-1010"
        other["notice"] = "另有 1 个入口壳待下次会话重渲染，其余无需操作。"
        third = renderer.render_document(other, wordlist, gate=gate)
        if not first.get("lines") or not second.get("suppressed") or not third.get("lines"):
            fail("同一事件未做到只发一条")
        sent = first["lines"] + third["lines"]
        if len(set(sent)) != len(sent) or len(set(first["lines"])) != len(first["lines"]):
            fail("通知出现重复行")
        return "同一事件 1 条、换键再发 1 条、无重复行"
    trial("notification-dedupe", trial_notice_dedupe)

    # ---- 输出与 digest ----
    print("environment-renderer " + VERSION + " machine gate (P3/P4)")
    for index, (label, ok, detail) in enumerate(rows, start=1):
        status = "PASS" if ok else "FAIL"
        line = status + "  " + str(index).zfill(2) + " " + label
        if detail:
            line += ": " + detail
        print(line)
    for label, ok, detail in trial_rows:
        status = "TRIAL-PASS" if ok else "TRIAL-FAIL"
        line = status + " " + label + " (试行，不参与放行判定)"
        if detail:
            line += ": " + detail
        print(line)

    digest_input = "v" + VERSION + "\n" + "\n".join(
        label + "\t" + ("PASS" if ok else "FAIL") + "\t" + detail for label, ok, detail in rows
    )
    digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()[:16]
    passed = sum(1 for _, ok, _ in rows if ok)
    total = len(rows)
    verdict = "PASS" if passed == total else "FAIL"
    print(
        "environment-renderer/" + VERSION + " conform: " + verdict
        + " (gating " + str(passed) + "/" + str(total) + ") digest=" + digest
    )
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())