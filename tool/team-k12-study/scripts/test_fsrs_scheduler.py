#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the deterministic FSRS-6.3.5 K12 queue scheduler (Python 3.9+, zero third-party deps)."""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fsrs_scheduler as S  # noqa: E402
from fsrs import Card, Rating, Scheduler, State  # noqa: E402
from fsrs.scheduler import DEFAULT_PARAMETERS  # noqa: E402

CLI = SCRIPTS_DIR / "fsrs_scheduler.py"
T0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _run_cli(*args: str):
    proc = subprocess.run(
        [sys.executable, "-B", str(CLI), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    doc = json.loads(proc.stdout) if proc.stdout.strip() else None
    return proc.returncode, doc


def _scheduler() -> Scheduler:
    return Scheduler(enable_fuzzing=False)


def _fresh_card(card_id: int, due: datetime = T0) -> Card:
    return Card(card_id=card_id, due=due)


def test_init_card_and_json_roundtrip(tmp_path: Path):
    queue = tmp_path / "queue.json"
    rc, doc = _run_cli(
        "init-card", "--id", "c1", "--topic", "二次函数顶点式", "--source", "concept",
        "--queue", str(queue), "--at", _iso(T0),
    )
    assert rc == 0 and doc["ok"] is True
    card = doc["card"]
    assert card["id"] == "c1"
    assert card["source"] == "concept"
    assert card["state"] == "learning"
    assert card["step"] == 0
    assert card["difficulty"] is None and card["stability"] is None
    assert card["retrievability"] == 0.0
    assert card["due"] == _iso(T0)
    assert card["lastReview"] is None
    assert card["ratingHistory"] == []
    assert isinstance(card["cardId"], int)

    loaded = S.load_queue(queue)
    assert loaded["schema"] == "ai-k12-fsrs-queue/v2"
    assert S.SCHEMA == "ai-k12-fsrs-queue/v2"
    assert loaded["algorithm"] == "FSRS-6.3.5"
    assert loaded["desiredRetention"] == 0.9
    assert loaded["enableFuzzing"] is False
    assert len(loaded["cards"]) == 1
    assert loaded["cards"][0] == card
    assert len(loaded["parameters"]) == 21

    required = {
        "id", "topic", "source", "cardId", "state", "step", "difficulty",
        "stability", "retrievability", "due", "lastReview", "ratingHistory",
    }
    assert required <= set(loaded["cards"][0].keys())


def test_all_four_sources_including_memorization(tmp_path: Path):
    assert S.SOURCES == ("mistake", "concept", "feynman", "memorization")
    for idx, source in enumerate(S.SOURCES):
        queue = tmp_path / f"{source}.json"
        rc, doc = _run_cli(
            "init-card", "--id", f"card-{idx}", "--topic", f"topic-{source}",
            "--source", source, "--queue", str(queue), "--at", _iso(T0),
        )
        assert rc == 0 and doc["ok"] is True
        assert doc["card"]["source"] == source
        assert doc["card"]["state"] == "learning"
        loaded = S.load_queue(queue)
        assert loaded["cards"][0]["source"] == source

    # Invalid source is rejected by both the API and the CLI.
    with pytest.raises(S.StudySchedulerError) as exc:
        S.init_card(tmp_path / "bad.json", "bad", "topic", "anki", at=_iso(T0))
    assert exc.value.code == "INVALID_REQUEST"

    proc = subprocess.run(
        [sys.executable, "-B", str(CLI), "init-card", "--id", "bad", "--topic", "topic",
         "--source", "unknown", "--queue", str(tmp_path / "cli-bad.json"), "--at", _iso(T0)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 2

    # A K12 memorization card flows through review/due exactly like other sources.
    queue = tmp_path / "mem-review.json"
    S.init_card(queue, "mem-1", "《岳阳楼记》先天下之忧而忧", "memorization", at=_iso(T0))
    out = S.review_card(queue, "mem-1", "good", _iso(T0))
    assert out["card"]["state"] == "learning"
    assert out["card"]["ratingHistory"] == [{"rating": "good", "at": _iso(T0)}]
    due = S.due_cards(queue, _iso(T0 + timedelta(days=1)))
    assert due["dueCount"] == 1
    assert due["returnedCount"] == 1
    assert [c["id"] for c in due["cards"]] == ["mem-1"]
    assert due["cards"][0]["source"] == "memorization"
    assert due["cards"][0]["cardId"] == S.deterministic_card_id("mem-1")
    assert due["totalCards"] == 1


def test_rejects_legacy_queue_schema(tmp_path: Path):
    queue = tmp_path / "legacy.json"
    queue.write_text(json.dumps({
        "schema": "ai-fsrs-queue/v2",
        "algorithm": "FSRS-6.3.5",
        "desiredRetention": 0.9,
        "enableFuzzing": False,
        "cards": [],
    }), encoding="utf-8")
    rc, doc = _run_cli("due", "--queue", str(queue), "--at", _iso(T0))
    assert rc == 1 and doc["error"]["code"] == "QUEUE_INVALID"


def _valid_queue_doc():
    return {
        "schema": "ai-k12-fsrs-queue/v2",
        "algorithm": "FSRS-6.3.5",
        "desiredRetention": 0.9,
        "enableFuzzing": False,
        "parameters": list(DEFAULT_PARAMETERS),
        "cards": [
            {
                "id": "c1",
                "topic": "二次函数顶点式",
                "source": "concept",
                "cardId": 123,
                "state": "learning",
                "step": 0,
                "difficulty": None,
                "stability": None,
                "retrievability": 0.0,
                "due": _iso(T0),
                "lastReview": None,
                "ratingHistory": [],
            }
        ],
    }


def test_queue_doc_validation_rejects_weak_fields(tmp_path: Path):
    base = _valid_queue_doc()
    S._validate_queue_doc(base)

    def rejected(mutator, detail_part: str):
        bad = json.loads(json.dumps(base))
        mutator(bad)
        with pytest.raises(S.StudySchedulerError) as exc:
            S._validate_queue_doc(bad)
        assert exc.value.code == "QUEUE_INVALID"
        assert detail_part in exc.value.detail

    rejected(lambda d: d.update({"desiredRetention": 0}), "desiredRetention")
    rejected(lambda d: d.update({"desiredRetention": 1}), "desiredRetention")
    rejected(lambda d: d.update({"desiredRetention": 1.2}), "desiredRetention")
    rejected(lambda d: d.update({"desiredRetention": True}), "desiredRetention")
    rejected(lambda d: d.update({"enableFuzzing": True}), "enableFuzzing")
    rejected(lambda d: d.update({"enableFuzzing": 0}), "enableFuzzing")
    rejected(lambda d: d.pop("parameters"), "parameters")
    rejected(lambda d: d.update({"parameters": [1.0] * 20}), "parameters")
    rejected(lambda d: d.update({"parameters": [1.0] * 20 + ["x"]}), "parameters")
    rejected(lambda d: d["cards"][0].update({"cardId": -1}), "cardId")
    rejected(lambda d: d["cards"][0].update({"cardId": "123"}), "cardId")
    rejected(lambda d: d["cards"][0].update({"state": "graduated"}), "state")
    rejected(lambda d: d["cards"][0].update({"state": "learning "}), "state")
    rejected(lambda d: d["cards"][0].pop("state"), "state")
    rejected(lambda d: d["cards"][0].update({"topic": ""}), "topic")
    rejected(lambda d: d["cards"][0].update({"topic": "\u200b"}), "topic")
    rejected(lambda d: d["cards"][0].update({"topic": "\u200b \ufeff\u3000"}), "topic")
    rejected(lambda d: d["cards"][0].update({"topic": 123}), "topic")
    rejected(lambda d: d["cards"][0].pop("topic"), "topic")
    rejected(lambda d: d["cards"][0].update({"source": "anki"}), "source")
    rejected(lambda d: d["cards"][0].update({"due": "not-a-date"}), "due")
    rejected(lambda d: d["cards"][0].update({"due": "2026-01-01T00:00:00"}), "due")
    rejected(lambda d: d["cards"][0].update({"due": "2026-01-01T00:00:00+08:00"}), "due")
    rejected(lambda d: d["cards"][0].update({"lastReview": "2026-01-01"}), "lastReview")
    rejected(lambda d: d["cards"][0].pop("lastReview"), "lastReview")
    rejected(lambda d: d["cards"][0].update({"ratingHistory": [{"rating": "good", "at": "nope"}]}), "at")
    rejected(lambda d: d["cards"][0].update({"ratingHistory": [{"rating": "perfect", "at": _iso(T0)}]}), "rating")
    rejected(lambda d: d["cards"][0].update({"ratingHistory": "bad"}), "ratingHistory")

    # CLI surfaces the same fail-closed rejection for a tampered queue file.
    queue = tmp_path / "tampered.json"
    tampered = json.loads(json.dumps(base))
    tampered["cards"][0]["source"] = "unknown-source"
    queue.write_text(json.dumps(tampered), encoding="utf-8")
    rc, doc = _run_cli("due", "--queue", str(queue), "--at", _iso(T0))
    assert rc == 1 and doc["ok"] is False and doc["error"]["code"] == "QUEUE_INVALID"


def test_again_hard_good_easy_first_review_transitions(tmp_path: Path):
    expected = {
        "again": ("learning", 0, DEFAULT_PARAMETERS[0], timedelta(minutes=1)),
        "hard": ("learning", 0, DEFAULT_PARAMETERS[1], timedelta(minutes=5, seconds=30)),
        "good": ("learning", 1, DEFAULT_PARAMETERS[2], timedelta(minutes=10)),
    }
    for rating, (state_name, step, stability, interval) in expected.items():
        queue = tmp_path / f"{rating}.json"
        S.init_card(queue, "c1", "topic", "concept", at=_iso(T0))
        out = S.review_card(queue, "c1", rating, _iso(T0))
        card = out["card"]
        assert card["state"] == state_name
        assert card["step"] == step
        assert card["stability"] == pytest.approx(stability, abs=1e-6)
        assert card["difficulty"] is not None and 1.0 <= card["difficulty"] <= 10.0
        assert S.parse_utc(card["due"]) == T0 + interval
        assert card["lastReview"] == _iso(T0)
        assert [h["rating"] for h in card["ratingHistory"]] == [rating]

    queue = tmp_path / "easy.json"
    S.init_card(queue, "c1", "topic", "memorization", at=_iso(T0))
    card = S.review_card(queue, "c1", "easy", _iso(T0))["card"]
    assert card["state"] == "review"
    assert card["step"] is None
    assert card["stability"] == pytest.approx(DEFAULT_PARAMETERS[3], abs=1e-6)
    assert S.parse_utc(card["due"]) > T0 + timedelta(days=7)


def test_two_good_reviews_promote_and_cli_review(tmp_path: Path):
    queue = tmp_path / "two-good.json"
    S.init_card(queue, "c1", "topic", "feynman", at=_iso(T0))
    first = S.review_card(queue, "c1", "good", _iso(T0))["card"]
    assert first["state"] == "learning" and first["step"] == 1
    second = S.review_card(queue, "c1", "good", _iso(T0 + timedelta(minutes=10)))["card"]
    assert second["state"] == "review" and second["step"] is None
    assert second["ratingHistory"] == [
        {"rating": "good", "at": _iso(T0)},
        {"rating": "good", "at": _iso(T0 + timedelta(minutes=10))},
    ]
    assert S.parse_utc(second["due"]) > T0 + timedelta(days=1)

    queue_cli = tmp_path / "cli.json"
    queue_cli.write_bytes(queue.read_bytes())
    rc, doc = _run_cli(
        "review", "--queue", str(queue_cli), "--card-id", "c1",
        "--rating", "hard", "--at", _iso(T0 + timedelta(days=3)),
    )
    assert rc == 0 and doc["ok"] is True
    assert doc["card"]["state"] == "review"
    assert doc["card"]["ratingHistory"][-1]["rating"] == "hard"


def test_dsr_stability_growth_and_again_relearning():
    scheduler = _scheduler()

    base_good, _ = scheduler.review_card(_fresh_card(1), Rating.Good, review_datetime=T0)
    base_good, _ = scheduler.review_card(
        base_good, Rating.Good, review_datetime=T0 + timedelta(minutes=10)
    )
    assert base_good.state == State.Review
    s_before = base_good.stability
    good_after, _ = scheduler.review_card(
        base_good, Rating.Good, review_datetime=T0 + timedelta(days=5)
    )
    easy_after, _ = scheduler.review_card(
        base_good, Rating.Easy, review_datetime=T0 + timedelta(days=5)
    )
    assert good_after.stability > s_before
    assert easy_after.stability > good_after.stability
    assert good_after.difficulty < base_good.difficulty
    assert good_after.due > T0 + timedelta(days=5)

    again_after, log = scheduler.review_card(
        base_good, Rating.Again, review_datetime=T0 + timedelta(days=5)
    )
    assert again_after.state == State.Relearning
    assert again_after.step == 0
    assert again_after.due == T0 + timedelta(days=5, minutes=10)
    assert log.rating == Rating.Again

    relearn_done, _ = scheduler.review_card(
        again_after, Rating.Good, review_datetime=again_after.due
    )
    assert relearn_done.state == State.Review
    assert relearn_done.step is None


def test_retrievability_drops_over_time():
    scheduler = _scheduler()
    card, _ = scheduler.review_card(_fresh_card(1), Rating.Easy, review_datetime=T0)
    assert card.stability is not None
    r0 = scheduler.get_card_retrievability(card, T0)
    r10 = scheduler.get_card_retrievability(card, T0 + timedelta(days=10))
    r20 = scheduler.get_card_retrievability(card, T0 + timedelta(days=20))
    assert r0 == pytest.approx(1.0, abs=1e-9)
    assert 0.0 < r20 < r10 < r0
    assert 0.0 <= r20 <= 1.0


def test_due_ordering_lowest_retrievability_first_and_limit(tmp_path: Path):
    queue = tmp_path / "due.json"
    S.init_card(queue, "a", "topic-a", "concept", at=_iso(T0))
    S.init_card(queue, "b", "topic-b", "memorization", at=_iso(T0))
    S.review_card(queue, "a", "easy", _iso(T0))
    S.review_card(queue, "b", "good", _iso(T0))
    S.review_card(queue, "b", "good", _iso(T0 + timedelta(minutes=10)))

    query_at = T0 + timedelta(days=30)
    rc, doc = _run_cli("due", "--queue", str(queue), "--at", _iso(query_at))
    assert rc == 0 and doc["ok"] is True
    assert doc["dueCount"] == 2 and doc["returnedCount"] == 2
    ids = [card["id"] for card in doc["cards"]]
    assert ids == ["b", "a"]
    assert doc["cards"][0]["retrievability"] < doc["cards"][1]["retrievability"]
    assert 0.0 <= doc["cards"][0]["retrievability"] <= 1.0

    rc2, doc2 = _run_cli("due", "--queue", str(queue), "--at", _iso(query_at), "--limit", "1")
    assert rc2 == 0
    assert doc2["dueCount"] == 2 and doc2["returnedCount"] == 1
    assert [card["id"] for card in doc2["cards"]] == ["b"]


def test_review_preserves_existing_cards_and_atomic_output(tmp_path: Path):
    queue = tmp_path / "preserve.json"
    S.init_card(queue, "c1", "t1", "concept", at=_iso(T0))
    S.init_card(queue, "c2", "t2", "memorization", at=_iso(T0))
    before = json.loads(queue.read_text(encoding="utf-8"))
    other_before = json.loads(json.dumps(before["cards"][1]))

    out_path = tmp_path / "preserve.out.json"
    S.review_card(queue, "c1", "good", _iso(T0), out_path=out_path)
    after = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(after["cards"]) == 2
    assert after["cards"][1] == other_before
    assert after["cards"][0]["ratingHistory"][0]["rating"] == "good"
    assert json.loads(queue.read_text(encoding="utf-8")) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["preserve.json", "preserve.out.json"]


def test_cli_determinism_and_structured_errors(tmp_path: Path):
    def build(name: str) -> Path:
        q = tmp_path / name
        S.init_card(q, "c1", "topic", "memorization", at=_iso(T0))
        S.review_card(q, "c1", "good", _iso(T0))
        S.review_card(q, "c1", "good", _iso(T0 + timedelta(minutes=10)))
        S.review_card(q, "c1", "hard", _iso(T0 + timedelta(days=3)))
        return q

    q1 = build("det1.json")
    q2 = build("det2.json")
    d1 = json.loads(q1.read_text(encoding="utf-8"))
    d2 = json.loads(q2.read_text(encoding="utf-8"))
    assert d1 == d2

    rc_dup, dup = _run_cli(
        "init-card", "--id", "c1", "--topic", "x", "--source", "concept",
        "--queue", str(q1), "--at", _iso(T0),
    )
    assert rc_dup == 1 and dup["error"]["code"] == "CARD_EXISTS"

    rc_missing, missing = _run_cli(
        "review", "--queue", str(q1), "--card-id", "nope",
        "--rating", "good", "--at", _iso(T0),
    )
    assert rc_missing == 1 and missing["error"]["code"] == "CARD_NOT_FOUND"

    rc_rating, bad_rating = _run_cli(
        "review", "--queue", str(q1), "--card-id", "c1",
        "--rating", "perfect", "--at", _iso(T0),
    )
    assert rc_rating == 2

    rc_time, bad_time = _run_cli(
        "due", "--queue", str(q1), "--at", "2026-01-01T00:00:00",
    )
    assert rc_time == 1 and bad_time["error"]["code"] == "INVALID_TIME"

    rc_off, bad_off = _run_cli(
        "due", "--queue", str(q1), "--at", "2026-01-01T00:00:00+08:00",
    )
    assert rc_off == 1 and bad_off["error"]["code"] == "INVALID_TIME"

    rc_limit, bad_limit = _run_cli(
        "due", "--queue", str(q1), "--at", _iso(T0 + timedelta(days=30)), "--limit", "0",
    )
    assert rc_limit == 1 and bad_limit["error"]["code"] == "INVALID_REQUEST"

    with pytest.raises(S.StudySchedulerError) as exc:
        S.init_card(q1, "", "topic", "concept", at=_iso(T0))
    assert exc.value.code == "INVALID_REQUEST"
    with pytest.raises(S.StudySchedulerError) as exc:
        S.init_card(q1, "cf-topic", "\u200b \ufeff\u3000", "concept", at=_iso(T0))
    assert exc.value.code == "INVALID_REQUEST"


def test_python39_syntax_and_zero_third_party_dependencies():
    sources = sorted((SCRIPTS_DIR / "fsrs").glob("*.py")) + [SCRIPTS_DIR / "fsrs_scheduler.py"]
    assert len(sources) >= 7
    for src in sources:
        text = src.read_text(encoding="utf-8")
        ast.parse(text, filename=str(src), feature_version=(3, 9))
        assert "typing_extensions" not in text, src
        if sys.version_info >= (3, 10):
            tree = ast.parse(text, filename=str(src))
            assert not any(isinstance(node, ast.Match) for node in ast.walk(tree)), src
    assert not (SCRIPTS_DIR / "fsrs" / "optimizer.py").exists()
