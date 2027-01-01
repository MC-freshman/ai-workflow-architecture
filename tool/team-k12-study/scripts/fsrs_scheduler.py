#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic FSRS-6.3.5 spaced-repetition queue CLI (Python 3.9+, zero third-party deps).

Adapted from py-fsrs (MIT) for the team-k12-study learning loop. The FSRS optimizer is
intentionally excluded; the official FSRS-6.3.5 21-parameter DSR scheduler is kept.

Subcommands:
  init-card --id <id> --topic <topic> --source <mistake|concept|feynman|memorization>
  review --queue <fsrs-queue.json> --card-id <id> --rating <again|hard|good|easy>
         --at <ISO8601-UTC> [--out <path>]
  due --queue <fsrs-queue.json> --at <ISO8601-UTC> [--limit N]

JSON output is one document on stdout. Fuzzing is disabled for deterministic output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from fsrs import Card, Rating, Scheduler, State  # noqa: E402
from fsrs.scheduler import DEFAULT_PARAMETERS  # noqa: E402

SCHEMA = "ai-k12-fsrs-queue/v2"
ALGORITHM = "FSRS-6.3.5"
DEFAULT_QUEUE_NAME = "fsrs-queue.json"
DEFAULT_DESIRED_RETENTION = 0.9
SOURCES = ("mistake", "concept", "feynman", "memorization")
RATINGS = ("again", "hard", "good", "easy")

RATING_MAP = {
    "again": Rating.Again,
    "hard": Rating.Hard,
    "good": Rating.Good,
    "easy": Rating.Easy,
}
STATE_TO_NAME = {
    State.Learning: "learning",
    State.Review: "review",
    State.Relearning: "relearning",
}
NAME_TO_STATE = {v: k for k, v in STATE_TO_NAME.items()}
CF_WS_RE = re.compile(r"[\s\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


def _has_visible_text(value: Any) -> bool:
    """True only for strings that keep at least one non-whitespace, non-Cf character."""
    return isinstance(value, str) and bool(CF_WS_RE.sub("", value))


class StudySchedulerError(ValueError):
    """Structured runtime error reported as JSON with a stable code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_utc(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp that is explicitly UTC (Z or +00:00)."""
    if not isinstance(raw, str) or not raw.strip():
        raise StudySchedulerError("INVALID_TIME", "timestamp must be a non-empty ISO-8601 UTC string")
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise StudySchedulerError("INVALID_TIME", "unparseable ISO-8601 timestamp: %s" % raw) from exc
    if dt.tzinfo is None:
        raise StudySchedulerError("INVALID_TIME", "timestamp must be timezone-aware UTC: %s" % raw)
    if dt.utcoffset() != timedelta(0):
        raise StudySchedulerError("INVALID_TIME", "timestamp must be UTC (offset +00:00): %s" % raw)
    return dt.astimezone(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def deterministic_card_id(card_key: str) -> int:
    """Stable 48-bit integer id derived from the string card id (no time collisions)."""
    digest = hashlib.sha256(card_key.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def new_queue_doc() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "algorithm": ALGORITHM,
        "desiredRetention": DEFAULT_DESIRED_RETENTION,
        "enableFuzzing": False,
        "parameters": list(DEFAULT_PARAMETERS),
        "cards": [],
    }


def _validate_queue_doc(doc: Any) -> Dict[str, Any]:
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise StudySchedulerError("QUEUE_INVALID", "queue schema must be %s" % SCHEMA)
    if not isinstance(doc.get("cards"), list):
        raise StudySchedulerError("QUEUE_INVALID", "queue.cards must be an array")
    if doc.get("algorithm") != ALGORITHM:
        raise StudySchedulerError("QUEUE_INVALID", "queue.algorithm must be %s" % ALGORITHM)
    desired = doc.get("desiredRetention")
    if (
        not isinstance(desired, (int, float))
        or isinstance(desired, bool)
        or not math.isfinite(float(desired))
        or not (0.0 < float(desired) < 1.0)
    ):
        raise StudySchedulerError("QUEUE_INVALID", "queue.desiredRetention must be a number with 0 < r < 1")
    if doc.get("enableFuzzing") is not False:
        raise StudySchedulerError("QUEUE_INVALID", "queue.enableFuzzing must be false")
    params = doc.get("parameters")
    if not isinstance(params, list) or len(params) != 21:
        raise StudySchedulerError("QUEUE_INVALID", "queue.parameters must be an array of 21 numbers")
    for idx, value in enumerate(params):
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
        ):
            raise StudySchedulerError("QUEUE_INVALID", "queue.parameters[%d] must be a finite number" % idx)
    for idx, rec in enumerate(doc["cards"]):
        if not isinstance(rec, dict):
            raise StudySchedulerError("QUEUE_INVALID", "queue.cards[%d] must be an object" % idx)
        source = rec.get("source")
        if source not in SOURCES:
            raise StudySchedulerError(
                "QUEUE_INVALID",
                "queue.cards[%d].source must be one of %s" % (idx, (SOURCES,)),
            )
        topic = rec.get("topic")
        if not _has_visible_text(topic):
            raise StudySchedulerError(
                "QUEUE_INVALID",
                "queue.cards[%d].topic must be a string with non-whitespace visible characters" % idx,
            )
        state = rec.get("state")
        if not isinstance(state, str) or state not in NAME_TO_STATE:
            raise StudySchedulerError(
                "QUEUE_INVALID",
                "queue.cards[%d].state must be one of %s" % (idx, tuple(sorted(NAME_TO_STATE))),
            )
        card_id = rec.get("cardId")
        if not isinstance(card_id, int) or isinstance(card_id, bool) or card_id < 0:
            raise StudySchedulerError("QUEUE_INVALID", "queue.cards[%d].cardId must be an integer >= 0" % idx)
        try:
            parse_utc(str(rec.get("due")))
        except StudySchedulerError as exc:
            raise StudySchedulerError(
                "QUEUE_INVALID",
                "queue.cards[%d].due is not a valid UTC timestamp: %s" % (idx, exc.detail),
            ) from exc
        last_review = rec.get("lastReview")
        if "lastReview" not in rec:
            raise StudySchedulerError("QUEUE_INVALID", "queue.cards[%d].lastReview is required (null or UTC timestamp)" % idx)
        if last_review is not None:
            try:
                parse_utc(str(last_review))
            except StudySchedulerError as exc:
                raise StudySchedulerError(
                    "QUEUE_INVALID",
                    "queue.cards[%d].lastReview is not a valid UTC timestamp: %s" % (idx, exc.detail),
                ) from exc
        history = rec.get("ratingHistory")
        if not isinstance(history, list):
            raise StudySchedulerError("QUEUE_INVALID", "queue.cards[%d].ratingHistory must be an array" % idx)
        for hidx, row in enumerate(history):
            if not isinstance(row, dict):
                raise StudySchedulerError(
                    "QUEUE_INVALID", "queue.cards[%d].ratingHistory[%d] must be an object" % (idx, hidx)
                )
            if row.get("rating") not in RATINGS:
                raise StudySchedulerError(
                    "QUEUE_INVALID",
                    "queue.cards[%d].ratingHistory[%d].rating must be one of %s" % (idx, hidx, (RATINGS,)),
                )
            try:
                parse_utc(str(row.get("at")))
            except StudySchedulerError as exc:
                raise StudySchedulerError(
                    "QUEUE_INVALID",
                    "queue.cards[%d].ratingHistory[%d].at is not a valid UTC timestamp: %s" % (idx, hidx, exc.detail),
                ) from exc
    return doc


def load_queue(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise StudySchedulerError("QUEUE_NOT_FOUND", "queue file does not exist: %s" % path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
        return _validate_queue_doc(json.loads(raw))
    except StudySchedulerError:
        raise
    except ValueError as exc:
        raise StudySchedulerError("QUEUE_INVALID", "queue JSON unreadable: %s" % exc) from exc


def atomic_write_json(path: Path, doc: Dict[str, Any]) -> None:
    """Write JSON atomically (temp file in the same directory, then os.replace)."""
    parent = path.parent if str(path.parent) else Path(".")
    parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _make_scheduler(doc: Dict[str, Any]) -> Scheduler:
    params = doc.get("parameters") or list(DEFAULT_PARAMETERS)
    return Scheduler(
        parameters=tuple(float(x) for x in params),
        desired_retention=float(doc.get("desiredRetention", DEFAULT_DESIRED_RETENTION)),
        enable_fuzzing=False,
    )


def _card_record_to_fsrs(rec: Dict[str, Any]) -> Card:
    return Card(
        card_id=int(rec["cardId"]),
        state=NAME_TO_STATE[str(rec["state"])],
        step=rec.get("step"),
        stability=rec.get("stability"),
        difficulty=rec.get("difficulty"),
        due=parse_utc(str(rec["due"])),
        last_review=parse_utc(str(rec["lastReview"])) if rec.get("lastReview") else None,
    )


def _find_card(doc: Dict[str, Any], card_id: str) -> Tuple[int, Dict[str, Any]]:
    for idx, rec in enumerate(doc["cards"]):
        if isinstance(rec, dict) and rec.get("id") == card_id:
            return idx, rec
    raise StudySchedulerError("CARD_NOT_FOUND", "card id not found in queue: %s" % card_id)


def init_card(
    queue_path: Path,
    card_id: str,
    topic: str,
    source: str,
    at: Optional[str] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if not _has_visible_text(card_id):
        raise StudySchedulerError("INVALID_REQUEST", "--id must be non-empty")
    if not _has_visible_text(topic):
        raise StudySchedulerError("INVALID_REQUEST", "--topic must be non-empty")
    if source not in SOURCES:
        raise StudySchedulerError("INVALID_REQUEST", "--source must be one of %s" % (SOURCES,))
    created_at = parse_utc(at) if at else datetime.now(timezone.utc)
    if queue_path.is_file():
        doc = load_queue(queue_path)
    else:
        doc = new_queue_doc()
    if any(isinstance(c, dict) and c.get("id") == card_id for c in doc["cards"]):
        raise StudySchedulerError("CARD_EXISTS", "card id already exists in queue: %s" % card_id)
    record = {
        "id": card_id,
        "topic": topic.strip(),
        "source": source,
        "cardId": deterministic_card_id(card_id),
        "state": "learning",
        "step": 0,
        "difficulty": None,
        "stability": None,
        "retrievability": 0.0,
        "due": iso_utc(created_at),
        "lastReview": None,
        "ratingHistory": [],
    }
    doc["cards"].append(record)
    target = out_path or queue_path
    atomic_write_json(target, doc)
    return {
        "ok": True,
        "action": "init-card",
        "queue": str(target),
        "card": record,
    }


def review_card(
    queue_path: Path,
    card_id: str,
    rating: str,
    at: str,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if rating not in RATINGS:
        raise StudySchedulerError("INVALID_REQUEST", "--rating must be one of %s" % (RATINGS,))
    review_at = parse_utc(at)
    doc = load_queue(queue_path)
    idx, rec = _find_card(doc, card_id)
    scheduler = _make_scheduler(doc)
    try:
        fsrs_card = _card_record_to_fsrs(rec)
    except (KeyError, ValueError) as exc:
        raise StudySchedulerError("CARD_INVALID", "card record cannot be reconstructed: %s" % exc) from exc
    pre_retrievability = float(scheduler.get_card_retrievability(fsrs_card, review_at))
    reviewed, review_log = scheduler.review_card(
        fsrs_card, RATING_MAP[rating], review_datetime=review_at
    )
    updated = dict(rec)
    updated["state"] = STATE_TO_NAME[reviewed.state]
    updated["step"] = reviewed.step
    updated["difficulty"] = None if reviewed.difficulty is None else round(float(reviewed.difficulty), 6)
    updated["stability"] = None if reviewed.stability is None else round(float(reviewed.stability), 6)
    updated["retrievability"] = round(pre_retrievability, 6)
    updated["due"] = iso_utc(reviewed.due)
    updated["lastReview"] = iso_utc(reviewed.last_review)
    history = list(rec.get("ratingHistory") or [])
    history.append({"rating": rating, "at": iso_utc(review_at)})
    updated["ratingHistory"] = history
    doc["cards"][idx] = updated
    target = out_path or queue_path
    atomic_write_json(target, doc)
    return {
        "ok": True,
        "action": "review",
        "queue": str(target),
        "card": updated,
        "rating": rating,
        "reviewLog": review_log.to_dict(),
        "retrievabilityAtReview": round(pre_retrievability, 6),
        "nextDue": updated["due"],
    }


def due_cards(
    queue_path: Path,
    at: str,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    if limit is not None and limit <= 0:
        raise StudySchedulerError("INVALID_REQUEST", "--limit must be a positive integer")
    query_at = parse_utc(at)
    doc = load_queue(queue_path)
    scheduler = _make_scheduler(doc)
    rows: List[Tuple[float, datetime, str, Dict[str, Any]]] = []
    for rec in doc["cards"]:
        if not isinstance(rec, dict):
            raise StudySchedulerError("QUEUE_INVALID", "card entry must be an object")
        try:
            fsrs_card = _card_record_to_fsrs(rec)
        except (KeyError, ValueError) as exc:
            raise StudySchedulerError("CARD_INVALID", "card record cannot be reconstructed: %s" % exc) from exc
        if fsrs_card.last_review is None or fsrs_card.stability is None:
            current_r = 0.0
        else:
            current_r = float(scheduler.get_card_retrievability(fsrs_card, query_at))
        if fsrs_card.due <= query_at:
            rows.append((
                current_r,
                fsrs_card.due,
                str(rec.get("id")),
                {
                    "id": rec.get("id"),
                    "topic": rec.get("topic"),
                    "source": rec.get("source"),
                    "cardId": rec.get("cardId"),
                    "state": rec.get("state"),
                    "due": rec.get("due"),
                    "lastReview": rec.get("lastReview"),
                    "difficulty": rec.get("difficulty"),
                    "stability": rec.get("stability"),
                    "retrievability": round(current_r, 6),
                },
            ))
    rows.sort(key=lambda item: (item[0], item[1], item[2]))
    due_count = len(rows)
    if limit is not None:
        rows = rows[:limit]
    return {
        "ok": True,
        "action": "due",
        "queue": str(queue_path),
        "at": iso_utc(query_at),
        "totalCards": len(doc["cards"]),
        "dueCount": due_count,
        "returnedCount": len(rows),
        "cards": [item[3] for item in rows],
    }


def _emit(doc: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic FSRS-6.3.5 K12 study queue scheduler")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-card", help="add a new card to the queue")
    p_init.add_argument("--id", required=True, dest="card_id")
    p_init.add_argument("--topic", required=True)
    p_init.add_argument("--source", required=True, choices=SOURCES)
    p_init.add_argument("--queue", default=DEFAULT_QUEUE_NAME)
    p_init.add_argument("--out", default=None)
    p_init.add_argument("--at", default=None, help="optional UTC ISO-8601 creation time")

    p_review = sub.add_parser("review", help="review a card and update D/S/R/due")
    p_review.add_argument("--queue", required=True)
    p_review.add_argument("--card-id", required=True, dest="card_id")
    p_review.add_argument("--rating", required=True, choices=RATINGS)
    p_review.add_argument("--at", required=True)
    p_review.add_argument("--out", default=None)

    p_due = sub.add_parser("due", help="list due cards sorted by lowest retrievability")
    p_due.add_argument("--queue", required=True)
    p_due.add_argument("--at", required=True)
    p_due.add_argument("--limit", type=int, default=None)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init-card":
            result = init_card(
                queue_path=Path(args.queue),
                card_id=args.card_id,
                topic=args.topic,
                source=args.source,
                at=args.at,
                out_path=Path(args.out) if args.out else None,
            )
        elif args.command == "review":
            result = review_card(
                queue_path=Path(args.queue),
                card_id=args.card_id,
                rating=args.rating,
                at=args.at,
                out_path=Path(args.out) if args.out else None,
            )
        elif args.command == "due":
            result = due_cards(
                queue_path=Path(args.queue), at=args.at, limit=args.limit
            )
        else:
            raise StudySchedulerError("INVALID_REQUEST", "unknown command: %s" % args.command)
    except StudySchedulerError as exc:
        _emit({"ok": False, "error": {"code": exc.code, "detail": exc.detail}})
        return 1
    except (OSError, ValueError) as exc:
        _emit({"ok": False, "error": {"code": "INTERNAL_ERROR", "detail": str(exc)}})
        return 1
    _emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
