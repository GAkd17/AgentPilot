"""Paired, prospective US equity decisions. No broker and no backdating flag."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from rsi_arena.contracts import canonical_digest
from rsi_arena.held_out_evaluation import (
    _held_out_lock,
    _restore_selection,
    _write_once,
)
from rsi_arena.nomination import resolve_candidate
from rsi_arena.run_layout import atomic_write_json

from . import engine
from .calendar import decision_window, us_sessions
from .news import News, mounted_news, read_feeds
from .release import digest, parse_bars
from .selection import open_run, winner
from .trial import solver_for


def _now():
    return datetime.now(UTC)


def _decision(run, package, tree, observation, directory, corpus=None):
    """Reissue the exact archived tree, never the current optimizer checkout."""
    snapshot = resolve_candidate(run.spine, tree)
    with TemporaryDirectory(dir=directory) as tmp:
        source = Path(tmp) / "source"
        _restore_selection(
            run,
            {
                "evaluation_snapshot_ref": snapshot.store_ref,
                "evaluation_snapshot_pinned_ref": snapshot.pinned_ref,
                "evaluation_snapshot_tree_sha": snapshot.tree_sha,
            },
            source,
        )
        gateway = run.spine.gateway
        issued = gateway.materialize(source)
        try:
            gateway.validate(issued)
            if issued.tree_sha != snapshot.tree_sha:
                raise ValueError("Paper candidate changed during materialization")
            job = directory / uuid4().hex
            with solver_for(package, issued, job) as solver:
                try:
                    with mounted_news(solver, corpus, observation, job):
                        result = engine.validate_decision(
                            solver.decide(observation), observation["symbols"]
                        )
                finally:
                    atomic_write_json(job / "usage.json", {"calls": solver.calls})
            return {"decision": result, "job": job.name}
        finally:
            gateway.release(issued)


def _require_window(instant, close, opening):
    if not close <= instant < opening:
        raise ValueError(
            "Decisions must be recorded after this close and before the next XNYS open"
        )


def _news_view(directory, release, as_of, files, previous, prior_day, committed):
    """Retain the actual evidence behind each paper order, even after vendor revisions."""
    frozen = release.news
    last = release.days[-1]["date"]
    if as_of == last:
        return frozen
    file = directory / f"news-{as_of}.json"
    if file.exists():
        saved = News(json.loads(file.read_bytes())["rows"])
        if saved.info(as_of)["count"] != len(saved.rows):
            raise ValueError("Invalid archived paper news window")
        return saved
    if committed:
        raise ValueError("Missing archived paper news")
    if not files:
        raise ValueError("Supply --news for the new trading session")
    initial = previous or frozen
    cutoff = initial.info(as_of)["cutoff"]
    earlier = initial.info(prior_day)["cutoff"]
    _, lo, hi = initial._bounds(as_of)
    retained = initial.rows[lo:hi]
    existing = {row["id"] for row in retained}
    incoming, inputs = read_feeds(files, set(release.days[-1]["bars"]))
    additions = [
        r
        for r in incoming
        if earlier < r["available_at"] <= cutoff and r["id"] not in existing
    ]
    combined = News(retained + additions)
    _, lo, hi = combined._bounds(as_of)
    payload = {"inputs": inputs, "rows": combined.rows[lo:hi]}
    _write_once(file, payload, "paper news")
    return News(payload["rows"])


def _book(directory, release, selection, days, provider, decide, *, news_files=()):
    """Replay only previously committed orders, then issue at most one new pair."""
    if len(days) < release.lookback or days[-1]["date"] < release.days[-1]["date"]:
        raise ValueError("Insufficient or stale paper feed")
    if set(days[0]["bars"]) != set(release.days[-1]["bars"]):
        raise ValueError("Paper universe differs from the historical experiment")
    dates = [day["date"] for day in days]
    news_enabled = getattr(release, "news", None) is not None
    if news_files and not news_enabled:
        raise ValueError("Price-only experiments cannot add news during paper trading")
    if dates != us_sessions(dates[0], dates[-1]):
        raise ValueError("Missing or unexpected XNYS session in paper data")
    if _now() < decision_window(dates[-1])[0]:
        raise ValueError("Feed contains a future or unfinished trading day")
    for pattern in ("settled-*.json", "orders-*.json"):
        if any(p.stem.split("-", 1)[1] > dates[-1] for p in directory.glob(pattern)):
            raise ValueError("Cannot roll back the paper feed to an older session")
    series = directory / "series.json"
    first = (
        json.loads(series.read_bytes())["first"] if series.exists() else len(days) - 1
    )
    if first >= len(days):
        raise ValueError("Feed is shorter than the frozen paper history")
    if not series.exists():
        _require_window(_now(), *decision_window(dates[first])[:2])
    config = {
        "release": release.digest,
        "selection": selection,
        "provider": provider,
        "first": first,
        "as_of": dates[first],
        "history": canonical_digest(days[: first + 1]),
    }
    _write_once(series, config, "paper campaign")
    books = dict.fromkeys([selection["seed"], selection["selected"]])
    final = first + release.horizon
    if len(days) > final + 1:
        raise ValueError("Feed extends beyond the fixed paper horizon")
    pending = None
    corpus = None
    status = "complete"
    for i in range(first, min(len(days), final)):
        as_of = dates[i]
        close, opening, target = decision_window(as_of)
        order_file = directory / f"orders-{as_of}.json"
        if not order_file.exists():
            if i != len(days) - 1 or _now() >= opening:
                # Preserve the last settled ledger, never invent a missed prediction.
                status = "missed_decision"
                break
            _require_window(_now(), close, opening)
        receipt = {
            "as_of": as_of,
            "execution_date": target,
            "feed": canonical_digest(days[: i + 1]),
            "campaign": canonical_digest(config),
        }
        if news_enabled:
            prior_day = release.days[-1]["date"] if i == first else dates[i - 1]
            corpus = _news_view(
                directory,
                release,
                as_of,
                news_files,
                corpus,
                prior_day,
                order_file.exists(),
            )
            receipt["news"] = corpus.info(as_of)
        if order_file.exists():
            saved = json.loads(order_file.read_bytes())
            signed = dict(saved)
            if signed.pop("receipt_digest", None) != canonical_digest(signed):
                raise ValueError("Paper receipt digest mismatch")
            if {k: saved[k] for k in receipt} != receipt or set(saved["orders"]) != set(
                books
            ):
                raise ValueError("Changed history or paper decision identity")
            _require_window(
                datetime.fromisoformat(saved["recorded_at"]), close, opening
            )
        else:
            orders = {}
            for tree, state in books.items():
                observation = engine.observation(
                    days[i + 1 - release.lookback : i + 1], state, release.rules
                )
                if news_enabled:
                    observation["news"] = receipt["news"]
                    orders[tree] = decide(tree, observation, corpus)
                else:
                    orders[tree] = decide(tree, observation)
            recorded = _now()
            _require_window(recorded, close, opening)
            saved = {**receipt, "recorded_at": recorded.isoformat(), "orders": orders}
            saved["receipt_digest"] = canonical_digest(saved)
            _write_once(order_file, saved, "paired paper orders")
        if i == len(days) - 1:
            status, pending = "waiting_for_close", target
            break
        if dates[i + 1] != target:
            raise ValueError("Cannot skip the next execution day")
        for tree, state in books.items():
            books[tree] = engine.step(
                state, saved["orders"][tree]["decision"], days[i + 1], release.rules
            )
        _write_once(
            directory / f"settled-{target}.json",
            {
                "orders_digest": canonical_digest(saved),
                "bar": days[i + 1],
                "ledger": {tree: state["ledger"][-1] for tree, state in books.items()},
            },
            "paper settlement",
        )
    summary = {
        "status": status,
        "start_close": dates[first],
        "pending_execution": pending,
        "seed": selection["seed"],
        "selected": selection["selected"],
        "metrics": {
            t: engine.metrics(s, release.rules) if s else None for t, s in books.items()
        },
    }
    atomic_write_json(directory / "summary.json", summary)
    return summary


def advance(root: Path, csv_file: Path, *, news_files=()):
    content = csv_file.read_bytes()
    metadata = json.loads(csv_file.with_name(csv_file.name + ".json").read_bytes())
    if metadata["sha256"] != digest(content).removeprefix("sha256:"):
        raise ValueError("Paper price manifest does not match the daily file")
    kind = metadata["source"]["kind"]
    if kind not in {"yahoo", "kaggle"}:
        raise ValueError("Paper trading requires a supported daily feed")
    days = parse_bars(content)
    choice = winner(root)
    directory = root / "trading-paper"
    with _held_out_lock(directory), open_run(root) as (run, package):
        return _book(
            directory,
            package.release,
            choice,
            days,
            kind,
            lambda tree, obs, corpus=None: _decision(
                run, package, tree, obs, directory, corpus
            ),
            news_files=news_files,
        )
