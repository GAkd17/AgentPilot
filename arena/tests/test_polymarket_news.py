import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from subprocess import check_output
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.polymarket import news
from rsi_arena.benchmarks.polymarket.store import discover, freeze, open_cache
from rsi_arena.cli import main

START = "2026-10-28"
CUTOFF = "2026-11-02T23:59:59Z"
LOWER, UPPER = news.window(START, CUTOFF)


def document(url, start, cutoff):
    return {
        "url": url,
        "archive_url": "https://archive.test/capture/" + url,
        "captured_at": UPPER.isoformat(),
        "title": "Historical Senate poll",
        "body": "Contemporaneous polling in North Carolina.",
    }


def test_news_commands_are_host_only():
    with pytest.raises(SystemExit) as error:
        main(["polymarket-news", "--help"], client_only=True)
    assert error.value.code == 2


def test_repeated_search_freeze_and_new_offline_query(tmp_path):
    cache = tmp_path / "operator.sqlite"
    bundle = tmp_path / "frozen"
    calls = []

    def candidates(*_):
        calls.append("search")
        return ["google-placeholder", "publisher"]

    def retrieve(*args):
        calls.append("archive")
        return document(*args)

    with closing(open_cache(cache, START, CUTOFF)) as db:

        def search():
            return discover(
                db,
                "Senate",
                LOWER,
                UPPER,
                {"fixture": candidates},
                4,
                lambda _: "https://publisher.test/polls",
                retrieve,
            )

        first = search()
        assert first == search()
        assert len(first) == 1 and calls == ["search", "archive"]
        expected = news.fetch(db, first[0]["doc_id"])
        assert first[0]["snippet"] == expected["body"]
        with pytest.raises(ValueError, match="different news window"):
            open_cache(cache, START, "2026-12-30T23:59:59Z")
    assert (
        main(
            [
                "polymarket-news",
                "freeze",
                "--cache",
                str(cache),
                "--output",
                str(bundle),
            ]
        )
        == 0
    )
    receipt = json.loads((bundle / "manifest.json").read_text())
    assert receipt["documents"] == 1
    assert (
        receipt["index_sha256"]
        == "sha256:" + hashlib.sha256((bundle / "news.sqlite").read_bytes()).hexdigest()
    )
    client = [sys.executable, "-I", "-S", str(bundle / "news.py")]
    # An offline solver can invent a query which the operator never submitted.
    (hit,) = json.loads(check_output([*client, "search", "North Carolina?"]))
    assert hit["doc_id"] == expected["doc_id"]
    assert json.loads(check_output([*client, "fetch", str(hit["doc_id"])])) == expected
    assert (
        json.loads(check_output([*client, "search", "poll", "--to-date", "2026-11-01"]))
        == []
    )
    with closing(sqlite3.connect(bundle / "news.sqlite")) as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name IN ('searches','lookups')"
        ).fetchall()
    with pytest.raises(FileExistsError):
        freeze(cache, bundle)
    with pytest.raises(ValueError, match="frozen"):
        open_cache(bundle / "news.sqlite", START, CUTOFF)


def test_partial_failure_is_retried_and_future_capture_never_stored(tmp_path):
    url = "https://example.test/archive"
    remaining = ["timeout", "future", "ok"]

    def get(*args):
        state = remaining.pop(0)
        if state == "timeout":
            raise TimeoutError()
        if state == "future":
            return {**document(*args), "captured_at": "2026-11-03T00:00:00Z"}
        return document(*args)

    with closing(open_cache(tmp_path / "db", START, CUTOFF)) as db:

        def search():
            return discover(
                db, "news", LOWER, UPPER, {"source": lambda *_: [url]}, 4, str, get
            )

        for _ in range(2):
            with pytest.raises(RuntimeError, match="retry"):
                search()
            assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
        assert search()[0]["url"] == url
        assert search()[0]["title"] == "Historical Senate poll"
        assert not remaining


def test_task_owns_date_bounds():
    assert news.window(START, CUTOFF, "2020-01-01", "2030-01-01") == (LOWER, UPPER)
    assert news.window(START, "2026-11-03T07:59:59+08:00") == (LOWER, UPPER)
    with pytest.raises(ValueError, match="intersect"):
        news.window(START, CUTOFF, "2026-11-04")
    with pytest.raises(ValueError, match="offset"):
        news.window(START, "2026-11-02")


def test_discovery_cannot_expand_the_cache_window(tmp_path):
    with (
        closing(open_cache(tmp_path / "cache", START, CUTOFF)) as db,
        pytest.raises(ValueError, match="cache window"),
    ):
        discover(db, "news", LOWER, UPPER + timedelta(seconds=1), {}, 1, str, document)


@pytest.mark.parametrize("stamp", ["2026-10-27T23:59:59Z", "2026-11-03T08:00:00+08:00"])
def test_freeze_rejects_out_of_window_rows_even_if_the_cache_was_edited(
    tmp_path, stamp
):
    cache, bundle = tmp_path / "cache", tmp_path / "frozen"
    with closing(open_cache(cache, START, CUTOFF)) as db:
        db.execute(
            "INSERT INTO documents VALUES(1, 'url', ?, 'archive', 'title', 'body')",
            (stamp,),
        )
        db.commit()
    with pytest.raises(ValueError, match="cache window"):
        freeze(cache, bundle)
    assert not bundle.exists()


def test_gnews_and_mediacloud_only_discover_urls(monkeypatch):
    providers = pytest.importorskip("rsi_arena.benchmarks.polymarket.providers")
    seen = {}

    def fake_mc(key):
        assert key == "fixture-key"

        def story_list(query, start, end, **kwargs):
            seen.update(kwargs)
            return (
                [
                    {
                        "url": "https://past.test",
                        "title": "UNVERIFIED",
                        "publish_date": start,
                    },
                    {"url": "https://future.test", "publish_date": date(2026, 11, 3)},
                ],
                None,
            )

        return SimpleNamespace(story_list=story_list)

    monkeypatch.setattr(providers, "SearchApi", fake_mc)
    mc = providers.mediacloud_candidates("fixture-key", [123])
    assert list(mc("Senate", LOWER, UPPER, 4)) == ["https://past.test"]
    assert seen == {"collection_ids": [123], "page_size": 4}

    def fake_google(**kwargs):
        assert kwargs["max_results"] == 4 and kwargs["end_date"] == (2026, 11, 3)
        return SimpleNamespace(
            get_news=lambda _: [
                {
                    "url": "too early",
                    "published date": "Wed, 28 Oct 2026 00:01:00 +0800",
                },
                {"url": "start", "published date": "Tue, 27 Oct 2026 20:00:00 -0400"},
                {"url": "before", "published date": "Mon, 02 Nov 2026 23:59:59 GMT"},
                {"url": "after", "published date": "Tue, 03 Nov 2026 00:00:00 GMT"},
            ]
        )

    monkeypatch.setattr(providers, "GNews", fake_google)
    assert list(providers.gnews_candidates("Senate", LOWER, UPPER, 4)) == [
        "start",
        "before",
    ]


def test_archive_uses_exact_pre_cutoff_snapshot(monkeypatch):
    providers = pytest.importorskip("rsi_arena.benchmarks.polymarket.providers")
    old = datetime(2026, 11, 1, tzinfo=UTC)
    future = datetime(2026, 11, 3, tzinfo=UTC)
    records = [
        SimpleNamespace(timestamp=stamp, original="https://article.test")
        for stamp in (old, UPPER, future)
    ]

    def replay(record, **kwargs):
        assert record.timestamp <= UPPER
        assert kwargs == {"exact": True, "follow_redirects": False}
        return SimpleNamespace(
            status_code=200,
            timestamp=future if record.timestamp == UPPER else old,
            memento_url="verified",
            content=b"old bytes",
        )

    client = SimpleNamespace(search=lambda *a, **k: records, get_memento=replay)
    monkeypatch.setattr(
        providers,
        "bare_extraction",
        lambda *a, **k: SimpleNamespace(title="old", text="old body"),
    )
    doc = providers.archived_article(client, "https://article.test", LOWER, UPPER)
    assert doc["captured_at"] == old.isoformat() and doc["body"] == "old body"


def test_solver_client_socket_and_server_restart(tmp_path):
    from threading import Thread

    from rsi_arena.benchmarks.polymarket.operator import endpoint

    tools = tmp_path / ("long-directory-" * 8) / "tools"
    calls = []

    def dispatch(request):
        calls.append(request)
        if request["method"] == "fetch":
            raise ValueError("unknown doc_id")
        return [{"doc_id": 7}]

    for _ in range(2):
        with endpoint(tools, dispatch) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                cli = [sys.executable, "-I", str(tools / "news.py")]
                assert json.loads(check_output([*cli, "search", "a new query"])) == [
                    {"doc_id": 7}
                ]
                with pytest.raises(ValueError, match="unknown doc_id"):
                    news.request(tools, {"method": "fetch", "doc_id": 1})
            finally:
                server.shutdown()
                worker.join()
        assert not (tools / "news.sock").exists()
    assert [c["method"] for c in calls] == ["search", "fetch"] * 2


def test_secondary_provider_deduplicates_and_survives_first_provider_error(tmp_path):
    def broken(*args):
        raise TimeoutError()

    def working(*args):
        return ["article"]

    with closing(open_cache(tmp_path / "cache", START, CUTOFF)) as db:

        def search(primary):
            return discover(
                db,
                "election",
                LOWER,
                UPPER,
                {"gnews": primary, "mc": working},
                4,
                str,
                document,
            )

        initial = search(broken)
        assert len(initial) == 1
        assert search(working) == initial
        assert db.execute("SELECT count(*) FROM searches").fetchone()[0] == 2


def test_playback_error_tries_older_capture_and_is_retryable_when_all_fail(monkeypatch):
    providers = pytest.importorskip("rsi_arena.benchmarks.polymarket.providers")
    old = datetime(2026, 11, 1, tzinfo=UTC)
    archive_url = "https://example.test/poll"
    records = [SimpleNamespace(timestamp=t, original=archive_url) for t in (UPPER, old)]

    def replay(record, **kwargs):
        if record.timestamp == UPPER:
            raise providers.MementoPlaybackError("playback temporarily unavailable")
        return SimpleNamespace(
            status_code=200, timestamp=old, memento_url=archive_url, content=b"body"
        )

    def search(*args, **kwargs):
        return records

    archive = SimpleNamespace(search=search, get_memento=replay)
    monkeypatch.setattr(
        providers,
        "bare_extraction",
        lambda *a, **k: SimpleNamespace(title="poll", text="body"),
    )
    assert (
        providers.archived_article(archive, archive_url, LOWER, UPPER)["captured_at"]
        == old.isoformat()
    )
    records.pop()
    with pytest.raises(providers.MementoPlaybackError):
        providers.archived_article(archive, archive_url, LOWER, UPPER)
