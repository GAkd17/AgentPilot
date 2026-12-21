"""Point-in-time isolation across releases, sandboxes and future paper sessions."""

import json
import shutil
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.trading import news, news_tools, paper, trial
from rsi_arena.benchmarks.trading.release import Release, prepare

pytest.importorskip("exchange_calendars")


def _row(key, available, **kwargs):
    return {
        "id": key,
        "available_at": available,
        "published_at": available,
        "source": "fixture",
        "title": f"report {key}",
        "tickers": ["AAPL"],
        **kwargs,
    }


def _file(path, *rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def _release(tmp_path):
    csv = tmp_path / "prices.csv"
    csv.write_text(
        "date,symbol,open,high,low,close,volume\n"
        + "".join(
            f"{day},AAPL,10,20,5,13,100\n"
            for day in [
                "2026-11-25",
                "2026-11-27",
                "2026-11-30",
                "2026-12-01",
                "2026-12-02",
                "2026-12-03",
                "2026-12-04",
                "2026-12-07",
            ]
        )
    )
    path = _file(
        tmp_path / "input.jsonl",
        _row("old", "2026-10-28T18:00:00Z"),
        _row("at-close", "2026-11-27T18:00:00Z", content="known"),
        _row("late", "2026-11-27T18:00:00.001Z", content="future-secret"),
        _row("private", "2026-12-04T19:00:00Z", tickers=[]),
        _row("other", "2026-11-26T18:00:00Z", tickers=["MSFT"]),
        _row("cut", "2026-12-07T21:00:01Z"),
    )
    return prepare(
        csv,
        tmp_path / "frozen",
        windows=(1, 1, 1),
        horizon=2,
        lookback=2,
        rules={},
        news_files=[path],
    )


def test_snapshot_excludes_future_text_and_search_statistics(tmp_path, monkeypatch):
    release = _release(tmp_path)
    folder = tmp_path / "frozen"
    assert [r["id"] for r in release.news.rows] == ["at-close", "late", "private"]
    coverage = json.loads((folder / "news-coverage.json").read_bytes())
    assert coverage["articles"] == 3 and coverage["empty_decisions"] == []
    assert coverage["symbols"]["AAPL"]["articles"] == 2
    observation = {"as_of": "2026-11-27"}
    solver = SimpleNamespace()
    with news.mounted_news(solver, release.news, observation, tmp_path):
        root = solver.news_directory
        assert observation["news"]["cutoff"] == "2026-11-27T18:00:00Z"
        assert observation["news"]["count"] == 1
        assert b"future-secret" not in (root / "visible.sqlite").read_bytes()
        monkeypatch.setattr(news_tools, "_ROOT", root)
        assert news_tools.search_news("report")[0]["id"] == "at-close"
        assert news_tools.read_news("at-close")["content"] == "known"
        with pytest.raises(ValueError, match="Unknown"):
            news_tools.read_news("late")
    assert solver.news_directory is None and not root.exists()
    assert release.news.info("2026-11-30")["count"] == 2
    (folder / "news.jsonl").write_bytes(b"")
    with pytest.raises(ValueError, match="Frozen news"):
        Release(folder, release.digest)


@pytest.mark.parametrize(
    "bad",
    [
        _row("naive", "2026-01-01T14:00:00"),
        _row("early", "2026-01-01T14:00:00Z", published_at="2026-01-01T14:00:01Z"),
        _row("early", "2026-01-03T04:59:59Z", published_at="2026-01-01"),
        _row("bad", "2026-01-01T14:00:00Z", tickers="AAPL"),
        _row("bad", "2026-01-01T14:00:00Z", title=" "),
    ],
)
def test_reject_untrusted_timing_or_shape(tmp_path, bad):
    with pytest.raises(ValueError, match="Bad news record"):
        news.read_feeds([_file(tmp_path / "feed", bad)], {"AAPL"})


def test_merge_idempotent_but_reject_conflicts_and_invalid_manifest(tmp_path):
    row = _row("ticker", "2026-01-03T05:00:00Z", published_at="2026-01-01")
    a = _file(tmp_path / "a", row)
    b = _file(tmp_path / "b", row)
    rows, _ = news.read_feeds([a, b], {"AAPL"})
    assert len(rows) == 1
    _file(b, {**row, "title": "revision"})
    with pytest.raises(ValueError, match="Conflicting"):
        news.read_feeds([a, b], {"AAPL"})
    (tmp_path / "a.json").write_text('{"sha256":"wrong"}')
    with pytest.raises(ValueError, match="manifest"):
        news.read_feeds([a], {"AAPL"})


@pytest.mark.skipif(not shutil.which("bwrap"), reason="requires bwrap")
def test_offline_strategy_can_search_but_not_inspect_later_bars_or_articles(tmp_path):
    release = _release(tmp_path)
    (tmp_path / "strategy.py").write_text(
        f"""
from pathlib import Path
from news_tools import search_news, get_price_history
def decide(observation):
    assert not Path({str(tmp_path / "input.jsonl")!r}).exists()
    results = search_news("report")
    assert get_price_history("AAPL", 1)[0]["date"] == observation["as_of"]
    assert len(results) == (1 if observation["as_of"] == "2026-11-27" else 2)
    assert all(row["id"] not in ("cut", "private") for row in results)
    return {{"target_weights": {{}}, "cash_weight": 1, "reason": results[0]["id"]}}
"""
    )
    root = tmp_path / "trial"
    result = trial.run_trial(
        SimpleNamespace(release=release, runtime=None, model="offline-python"),
        SimpleNamespace(checkout_path=tmp_path, tree_sha="abc"),
        release.development[0],
        root,
        lambda task: nullcontext(),
    )
    assert result.result["score"] > 0, result.result
    rows = json.loads((root / "ledger.json").read_bytes())
    assert [r["news"]["count"] for r in rows] == [1, 2]
    assert [r["decision"]["reason"] for r in rows] == ["at-close", "late"]


def test_paper_appends_once_pins_new_views_and_refuses_rewrites(tmp_path, monkeypatch):
    release = _release(tmp_path)
    days = list(release.days)
    clock = ["2026-12-07T22:00:00Z"]
    monkeypatch.setattr(paper, "_now", lambda: datetime.fromisoformat(clock[0]))
    calls = []

    def decide(tree, obs, corpus):
        assert corpus.info(obs["as_of"]) == obs["news"]
        calls.append((tree, obs["news"]["count"]))
        return {"decision": {"cash_weight": 1, "target_weights": {}, "reason": "cash"}}

    def book(*files):
        return paper._book(
            tmp_path,
            release,
            {"seed": "h0", "selected": "h1"},
            days,
            "yahoo",
            decide,
            news_files=files,
        )

    assert book()["pending_execution"] == "2026-12-08"
    assert calls == [("h0", 3), ("h1", 3)]
    days.append({**days[-1], "date": "2026-12-08"})
    clock[0] = "2026-12-08T22:00:00Z"
    with pytest.raises(ValueError, match="Supply --news"):
        book()
    updates = _file(
        tmp_path / "update",
        _row("past", "2026-12-07T18:00:00Z"),
        _row("new", "2026-12-08T21:00:00Z"),
        _row("future", "2026-12-08T21:00:01Z"),
    )
    assert book(updates) == book()
    assert calls[2:] == [("h0", 4), ("h1", 4)]
    path = tmp_path / "news-2026-12-08.json"
    assert [r["id"] for r in json.loads(path.read_bytes())["rows"]] == [
        "at-close",
        "late",
        "private",
        "new",
    ]
    path.write_text(path.read_text().replace("report new", "changed"))
    with pytest.raises(ValueError, match="Changed history"):
        book()


def test_operator_inspects_same_time_gated_tools(tmp_path, capsys):
    from rsi_arena.benchmarks.trading.__main__ import main

    _release(tmp_path)
    inspect = [
        "inspect",
        "--release",
        str(tmp_path / "frozen"),
        "--as-of",
        "2026-11-27",
    ]
    main([*inspect, "search_news", "--tickers", "AAPL"])
    assert [v["id"] for v in json.loads(capsys.readouterr().out)] == ["at-close"]
    main([*inspect, "get_price_history", "AAPL", "--days", "1"])
    assert json.loads(capsys.readouterr().out)[0]["date"] == "2026-11-27"
    with pytest.raises(SystemExit) as failure:
        main([*inspect, "read_news", "late"])
    assert failure.value.code == 2
