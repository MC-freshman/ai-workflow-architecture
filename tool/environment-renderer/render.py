#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""environment-renderer / render.py — 环境环人话渲染器（P3）。

输入（统一错误信封 JSON 或事件 JSON，三种 schemaVersion 族）：
  - `ai-run-error/v2`、`ai-run-error/v2.1`   → 拒绝摘要（T4 失败处理）
  - `ai-run-event/v1.1`、`ai-run-event/v1.2` → run 关闭摘要（成功 / 失败）
  - `ai-summary-event/v1`（event 字段）：
      `upgrade-available`   升级提示（确认升级 / 暂不）
      `status-query`        状态查询
      `agent-question`      agent 追问（转四段，禁止原样透传）
      `environment-notice`  环境变化通知（试行，单行，不是四段式）

输出两条通道并行，不改输入：
  - 人话通道：四段式摘要（发生了什么 / 为什么 / 下一步 / 证据），中文；默认 4 行，
    硬顶 5 行（只有「下一步」可多占一行），单行 ≤80 字；证据段只放引用。
  - 机器通道：机器信封原样保留。render_document()["machine"] 与输入是同一对象；
    CLI 的 --machine / --both 按原文件字节回显。

只用 Python 3.9 标准库，不新增依赖。
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORDLIST_FILE = os.path.join(HERE, "wordlist.json")

MAX_LINE_CHARS = 80
MAX_SUMMARY_LINES = 5
SPILL_SECTION = "下一步"

TRIGGER_CLASS = {
    "run-closed": "run-关闭",
    "rejection": "拒绝",
    "upgrade": "升级提示",
    "status": "状态查询",
    "question": "agent-追问",
    "notice": "通知",
}

EVENT_TRIGGERS = {
    "upgrade-available": "upgrade",
    "status-query": "status",
    "agent-question": "question",
    "environment-notice": "notice",
}

TERMINAL_STATES = ("succeeded", "failed", "stopped", "blocked")


class RenderError(Exception):
    """输入既不是错误信封也不是已登记事件。"""


# --------------------------------------------------------------------------- #
# 词表（单一源）
# --------------------------------------------------------------------------- #

_WORDLIST = None


def load_wordlist(path=WORDLIST_FILE):
    global _WORDLIST
    if _WORDLIST is None:
        with open(path, "r", encoding="utf-8") as handle:
            _WORDLIST = json.load(handle)
    return _WORDLIST


def _user_word(wordlist, internal, fallback):
    for term in wordlist.get("terms", []):
        if term.get("internal") == internal:
            return term.get("user") or fallback
    return fallback


# --------------------------------------------------------------------------- #
# 输入分类
# --------------------------------------------------------------------------- #

def classify(doc):
    """把输入判成六种触发之一；判不了就 RenderError。"""
    if not isinstance(doc, dict):
        raise RenderError("输入不是 JSON 对象。")
    version = doc.get("schemaVersion")
    if isinstance(version, str) and version.startswith("ai-run-error"):
        return "rejection"
    if isinstance(version, str) and version.startswith("ai-run-event"):
        return "run-closed"
    event = doc.get("event")
    if event in EVENT_TRIGGERS:
        return EVENT_TRIGGERS[event]
    raise RenderError("未知输入：既不是错误信封，也不是已登记事件。")


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #

def _clip(text, limit):
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _basename(ref):
    return str(ref).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _evidence(refs, wordlist):
    """证据段只放引用：拼到 80 字以内，放不下先丢低优先级（末尾）项。"""
    name = wordlist["sections"][3]
    budget = MAX_LINE_CHARS - len(name) - 1
    refs = [str(item) for item in refs if item]
    if not refs:
        return wordlist["rules"]["emptySectionText"], []
    current = list(refs)
    while len(current) > 1 and len(" · ".join(current)) > budget:
        current.pop()
    text = " · ".join(current)
    if len(text) > budget:
        text = _clip(text, budget)
        current = [text]
    return text, current


def _assemble(sections, wordlist):
    """四段名固定、顺序固定；默认 4 行、硬顶 5 行、单行 ≤80 字。"""
    lines = []
    for name in wordlist["sections"]:
        text = sections.get(name) or wordlist["rules"]["emptySectionText"]
        line = name + "：" + text
        if len(line) <= MAX_LINE_CHARS:
            lines.append(line)
            continue
        if name == SPILL_SECTION and len(lines) + 2 <= MAX_SUMMARY_LINES:
            head = line[:MAX_LINE_CHARS]
            rest = "　" + line[MAX_LINE_CHARS:]
            if len(rest) > MAX_LINE_CHARS:
                rest = rest[: MAX_LINE_CHARS - 1] + "…"
            lines.append(head)
            lines.append(rest)
        else:
            lines.append(_clip(line, MAX_LINE_CHARS))
    if len(lines) > MAX_SUMMARY_LINES:  # 防御：正常到不了这里
        lines = lines[: MAX_SUMMARY_LINES - 1] + [_clip(lines[MAX_SUMMARY_LINES - 1], MAX_LINE_CHARS)]
    return lines


# --------------------------------------------------------------------------- #
# 四段内容（每种触发一套）
# --------------------------------------------------------------------------- #

def _sections_rejection(doc, wordlist):
    code = doc.get("code") or ""
    reason = doc.get("reason") or ""
    phase = doc.get("phase") or ""
    if phase in ("request", "config", "contract", "resolve", "capability", "prepare"):
        happened = "这次运行被拦在准备阶段，还没开始跑。"
    else:
        happened = "这次请求被拒，没有产生新的运行。"

    why = wordlist.get("reasonText", {}).get(reason)
    if not why:
        why = wordlist.get("codeText", {}).get(code) or "环境侧条件不满足。"
    nxt = wordlist.get("reasonNext", {}).get(reason) or "可以重选、跳过、修环境或停止（默认停）。"

    refs = []
    if code:
        refs.append("错误码 " + code)
    if doc.get("diagnosticRef"):
        refs.append("诊断 " + str(doc["diagnosticRef"]))
    refs.append("run " + str(doc["runId"]) if doc.get("runId") else "run 未创建")
    return {"发生了什么": happened, "为什么": why, "下一步": nxt, "_refs": refs}


def _sections_run_closed(doc, wordlist):
    extra = doc.get("x-summary") or {}
    etype = doc.get("type") or ""
    ok = etype == "succeeded" or doc.get("status") == "succeeded"
    workflow = extra.get("workflowName") or "选定的流程"
    if ok:
        gates = extra.get("gates")
        happened = workflow + "已跑完" + ("，" + str(gates) + "。" if gates else "，整体成功。")
        why = "所有阶段都按钉住的版本执行完毕，没有触发拦截。"
        nxt = extra.get("nextStep") or "可以开始下一阶段；需要细看就说「详情」。"
    else:
        stop_word = "失败" if etype == "failed" else "中途停止"
        happened = workflow + "没有跑完，停在了" + stop_word + "状态。"
        why = extra.get("reason") or "执行过程中出了问题，详细经过都记在运行记录里。"
        nxt = extra.get("nextStep") or "可以先看详情再决定重跑、修环境或停止（默认停）。"

    refs = [doc.get("runId") or ""]
    if extra.get("detailRef"):
        refs.append("详情 " + _basename(extra["detailRef"]))
    if extra.get("productRef"):
        refs.append("产物 " + _basename(extra["productRef"]))
    return {"发生了什么": happened, "为什么": why, "下一步": nxt, "_refs": refs}


def _sections_upgrade(doc, wordlist):
    actions = wordlist["actions"]
    if doc.get("shellId"):
        shell = str(doc["shellId"])
        status = str(doc.get("currentVersion") or "未记录")
        return {"发生了什么": shell + " 入口有 " + str(doc.get("changeCount", 0)) + " 项待核对。",
                "为什么": "当前校验结果为 " + status + "，预览未写入文件。",
                "下一步": "查看差异并单独授权该壳。覆盖本地修改和移除遮蔽项须分别确认。",
                "_refs": ["bridge.py upgrade-check --shell " + shell]}
    happened = "仓库有比当前钉住更新的版本可用。"
    why = "本项目钉住的版本不是仓库最新；升级是可选的，不会自动发生。"
    nxt = actions["upgradeConfirm"] + " / " + actions["upgradeDefer"] + "；同一会话只提一次，暂不后下次打开再提。"
    refs = []
    current = doc.get("currentVersion")
    latest = doc.get("latestVersion")
    if current or latest:
        refs.append("当前 " + str(current or "未记录") + " → " + str(latest or "未记录"))
    if doc.get("changelogRef"):
        refs.append("变更清单 " + str(doc["changelogRef"]))
    if doc.get("rollbackPoint"):
        refs.append("回滚点 " + str(doc["rollbackPoint"]))
    return {"发生了什么": happened, "为什么": why, "下一步": nxt, "_refs": refs}


def _pick_runs(doc):
    """选取规则（1-A §2）：当前 run + 最近一个已终态 run，其余只给 ID。"""
    runs = [item for item in (doc.get("runs") or []) if isinstance(item, dict)]
    current = next((item for item in runs if item.get("current")), None)
    terminal = [item for item in runs if item.get("state") in TERMINAL_STATES and not item.get("current")]
    last_terminal = terminal[0] if terminal else None
    others = [
        item for item in runs
        if item is not current and item is not last_terminal
    ]
    return runs, current, last_terminal, others


def _sections_status(doc, wordlist):
    runs, current, last_terminal, others = _pick_runs(doc)
    running = [item for item in runs if item.get("state") == "running"]
    unknown = [item for item in runs if item.get("state") == "unknown"]

    if running:
        happened = "本项目当前有 " + str(len(running)) + " 个任务在跑"
        if last_terminal:
            happened += "；最近一个已结束的任务" + ("成功。" if last_terminal.get("state") == "succeeded" else "没有成功。")
        else:
            happened += "。"
    elif last_terminal:
        happened = "本项目当前没有在跑的任务；最近一个已结束的任务" + (
            "成功。" if last_terminal.get("state") == "succeeded" else "没有成功。"
        )
    elif unknown:
        # D：有运行记录但记录里没有终态——说“终态未知”，不说“没有任务”，也不冒充成功。
        happened = ("本项目没有在跑的任务，但有 " + str(len(unknown))
                    + " 条运行记录、终态未知，不能判断是否完成。")
    else:
        happened = "本项目当前没有在跑的任务，也没有已结束的任务。"

    if unknown and not running and not last_terminal:
        why = "没有新的拒绝或升级提示；运行记录缺终态摘要，只按未知处理。"
    else:
        why = "没有新的拒绝或升级提示；状态与项目记录一致。"
    nxt = doc.get("nextStep") or "需要细看哪个任务，就说「详情」加编号。"

    refs = []
    if doc.get("projectId"):
        refs.append("项目 " + str(doc["projectId"]))
    if doc.get("stateRev") is not None:
        refs.append("状态版本 " + str(doc["stateRev"]))
    if current:
        refs.append("当前 " + str(current.get("runId") or ""))
    if last_terminal:
        refs.append("最近终态 " + str(last_terminal.get("runId") or ""))
    if unknown:
        refs.append("终态未知 " + str(unknown[0].get("runId") or ""))
        if len(unknown) > 1:
            refs.append("其余未知 " + str(len(unknown) - 1) + " 个见详情")
    elif others:
        refs.append("其余 " + str(len(others)) + " 个见详情")
    return {"发生了什么": happened, "为什么": why, "下一步": nxt, "_refs": refs}


def _sections_question(doc, wordlist):
    topic = doc.get("topic") or "运行下一步怎么走"
    pending = doc.get("pendingDecision")
    happened = "Agent 把一个问题转成了这次确认：" + str(topic) + "。"
    why = ("它等你拍板：" + str(pending) + "，不会自己猜。") if pending else "它在等你拍板，不会自己猜。"
    nxt = " / ".join(wordlist["actions"]["approvals"]) + "。默认停止，跳过时仅记为未验证。"
    refs = []
    if doc.get("runId"):
        refs.append(str(doc["runId"]))
    if doc.get("detailRef"):
        refs.append("详情 " + _basename(doc["detailRef"]))
    return {"发生了什么": happened, "为什么": why, "下一步": nxt, "_refs": refs}


_SECTION_BUILDERS = {
    "rejection": _sections_rejection,
    "run-closed": _sections_run_closed,
    "upgrade": _sections_upgrade,
    "status": _sections_status,
    "question": _sections_question,
}


# --------------------------------------------------------------------------- #
# 通知（试行形态：单行 ≤80 字，不是四段式）
# --------------------------------------------------------------------------- #

class NotificationGate:
    """同一事件只发一条。key = eventKey；缺省用 event + 详情引用兜底。"""

    def __init__(self):
        self._sent = set()

    def admit(self, doc):
        key = doc.get("eventKey")
        if not key:
            key = str(doc.get("event")) + "|" + str(doc.get("detailRef") or doc.get("notice") or "")
        if key in self._sent:
            return False
        self._sent.add(key)
        return True


def notice_line(doc, wordlist):
    text = doc.get("notice") or "环境有变化，已自动对齐，无需操作。"
    return _clip("环境变化：" + str(text), MAX_LINE_CHARS)


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #

def render_document(doc, wordlist=None, gate=None):
    """把输入渲染成 摘要 / 通知；机器通道原样挂在结果里。"""
    wordlist = wordlist or load_wordlist()
    trigger = classify(doc)

    if trigger == "notice":
        admitted = True if gate is None else gate.admit(doc)
        lines = [notice_line(doc, wordlist)] if admitted else []
        return {
            "kind": "notification",
            "trigger": "environment-notice",
            "triggerClass": TRIGGER_CLASS["notice"],
            "lines": lines,
            "suppressed": not admitted,
            "machine": doc,
        }

    sections = _SECTION_BUILDERS[trigger](doc, wordlist)
    evidence, used_refs = _evidence(sections.pop("_refs", []), wordlist)
    sections[wordlist["sections"][3]] = evidence
    lines = _assemble(sections, wordlist)
    return {
        "kind": "summary",
        "trigger": trigger,
        "triggerClass": TRIGGER_CLASS[trigger],
        "lines": lines,
        "evidenceRefs": used_refs,
        "suppressed": False,
        "machine": doc,
    }


def _ensure_utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    _ensure_utf8_console()
    parser = argparse.ArgumentParser(
        description="环境环人话渲染器：错误信封 / 事件 → 四段摘要或单行通知（机器通道原样保留）"
    )
    parser.add_argument("--input", required=True, help="信封或事件 JSON 文件路径")
    parser.add_argument("--machine", action="store_true", help="只输出机器通道（按原文件字节回显）")
    parser.add_argument("--both", action="store_true", help="先人话通道，再原字节回显机器通道")
    args = parser.parse_args(argv)

    try:
        with open(args.input, "rb") as handle:
            raw_bytes = handle.read()
        doc = json.loads(raw_bytes.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        sys.stderr.write("RENDER_FAILED: " + str(exc) + "\n")
        return 2

    if args.machine:
        sys.stdout.flush()
        sys.stdout.buffer.write(raw_bytes)
        sys.stdout.buffer.flush()
        return 0

    try:
        result = render_document(doc, gate=NotificationGate())
    except RenderError as exc:
        sys.stderr.write("RENDER_FAILED: " + str(exc) + "\n")
        return 2

    if result["kind"] == "notification" and result["suppressed"]:
        sys.stderr.write("NOTICE_SUPPRESSED: 同一事件只发一条。\n")
        return 0

    sys.stdout.write("\n".join(result["lines"]) + "\n")
    if args.both:
        sys.stdout.write("--- machine ---\n")
        sys.stdout.flush()
        sys.stdout.buffer.write(raw_bytes)
        if not raw_bytes.endswith(b"\n"):
            sys.stdout.buffer.write(b"\n")
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())