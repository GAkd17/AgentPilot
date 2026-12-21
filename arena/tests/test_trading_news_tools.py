"""The exact same snapshot is read by the Python library and the Pi CLI."""

import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from rsi_arena.benchmarks.trading import news_tools as tools

CUTOFF = "2026-03-31T20:00:00Z"


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    folder = tmp_path / "snapshot #1"
    folder.mkdir()
    monkeypatch.setattr(tools, "_ROOT", folder)
    bar = {"open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}
    obs = {
        "news": {"cutoff": CUTOFF, "max_days": 30},
        "symbols": ["AAPL", "MSFT"],
        "as_of": "2026-03-31",
        "history": [
            {"date": date, "bars": {"AAPL": bar, "MSFT": {**bar, "volume": 150}}}
            for date in ("2026-03-30", "2026-03-31", "2026-04-01")
        ],
    }
    (folder / "observation.json").write_text(json.dumps(obs))
    with closing(sqlite3.connect(folder / "visible.sqlite")) as db:
        db.executescript(
            """
            CREATE TABLE articles(id TEXT PRIMARY KEY, published_at TEXT, available_at TEXT,
                tickers TEXT, title TEXT, summary TEXT, content TEXT, source TEXT, url TEXT, topics TEXT);
            CREATE VIRTUAL TABLE search_index USING fts5(title, summary, content, topics);
        """
        )

        def add(key, available, tickers, title, summary=None, content=None, topics=()):
            db.execute(
                "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    "2026-02-28",
                    available,
                    json.dumps(tickers),
                    title,
                    summary,
                    content,
                    "Fixture",
                    "https://example.invalid",
                    json.dumps(topics),
                ),
            )

        add("future", "2026-03-31T20:00:01Z", ["AAPL"], "Future earnings")
        add(
            "a",
            CUTOFF,
            ["MSFT", "AAPL"],
            "Earnings",
            "Demand " * 100,
            "Profit expanded",
        )
        add("b", CUTOFF, ["aapl"], "Hardware outlook")
        add("m", "2026-03-30T20:00:01Z", [], "Macro", topics=["interest rates"])
        add("week", "2026-03-24T20:00:00Z", ["AAPLX"], "Slower earnings")
        add("past", "2026-03-01T20:00:00Z", ["AAPL"], "Old earnings")
        db.execute(
            "INSERT INTO search_index(rowid,title,summary,content,topics) "
            "SELECT rowid,title,summary,content,topics FROM articles"
        )
        db.commit()
    return folder


def ids(rows):
    return [r["id"] for r in rows]


def test_windows_use_availability_and_tiebreak_on_id(snapshot):
    assert ids(tools.search_news()) == ["a", "b", "m"]
    assert ids(tools.search_news(days=30)) == ["a", "b", "m", "week"]
    assert ids(tools.get_market_news(days=1, top_k=2)) == ["a", "b"]
    assert tools.read_news("week")["published_at"] == "2026-02-28"
    for article_id in ("future", "past", "missing", "' OR 1=1 --"):
        with pytest.raises(ValueError, match="Unknown article"):
            tools.read_news(article_id)


def test_tags_text_exact_tickers_and_bounded_previews(snapshot):
    for keyword in ("earnings", "demand", "Profit", 'Profit "expanded"'):
        assert ids(tools.search_news(keyword, ["MSFT", "IBM"])) == ["a"]
    assert ids(tools.search_news(tickers="aapl", days=30)) == ["a", "b"]
    assert ids(tools.get_market_news("interest rates")) == ["m"]
    assert tools.search_news("!!!") == []
    assert tools.search_news(tickers=["AAPL') OR 1=1 --"]) == []
    preview = tools.search_news("profit")[0]
    assert len(preview["summary"]) == 400 and "content" not in preview
    assert preview["tickers"] == ["MSFT", "AAPL"]
    article = tools.read_news(preview["id"])
    assert article["content"] == "Profit expanded"
    assert article["summary"] == "Demand " * 100
    assert tools.read_news("b")["content"] == tools.read_news("b")["summary"] == ""


@pytest.mark.parametrize(
    "options",
    [
        {"top_k": 0},
        {"top_k": 51},
        {"days": 31},
        {"days": 0},
        {"days": True},
    ],
)
def test_reject_invalid_limits(snapshot, options):
    with pytest.raises(ValueError):
        tools.search_news(**options)


def test_visible_sessions_only(snapshot):
    rows = tools.get_price_history("msft", 5)
    assert [row["date"] for row in rows] == ["2026-03-30", "2026-03-31"]
    assert rows[-1]["volume"] == 150
    assert tools.get_price_history("MSFT", 1) == rows[-1:]
    with pytest.raises(ValueError):
        tools.get_price_history("XXX", 1)
    with pytest.raises(ValueError):
        tools.get_price_history("MSFT", -1)


def test_standalone_cli(snapshot):
    program = snapshot / "news_tools.py"
    shutil.copyfile(Path(tools.__file__), program)

    def invoke(*argv, check=True):
        return subprocess.run(
            [sys.executable, "-I", "-S", str(program), *argv],
            capture_output=True,
            text=True,
            check=check,
        )

    results = invoke("search_news", "--query", "profit", "--tickers", "AAPL", "MSFT")
    assert json.loads(results.stdout) == tools.search_news("profit", ["AAPL", "MSFT"])
    assert json.loads(invoke("read_news", "b").stdout) == tools.read_news("b")
    assert ids(json.loads(invoke("get_market_news", "--topic", "rates").stdout)) == [
        "m"
    ]
    history = invoke("get_price_history", "AAPL", "--days", "1")
    assert json.loads(history.stdout) == tools.get_price_history("AAPL", 1)
    error = invoke("read_news", "future", check=False)
    assert error.returncode == 1 and "Unknown article" in error.stderr
    assert not error.stdout and "Traceback" not in error.stderr
    (snapshot / "visible.sqlite").unlink()
    with pytest.raises(sqlite3.OperationalError):
        tools.search_news()
    assert not (snapshot / "visible.sqlite").exists()
