"""Public stock news import with an offline Parquet file and ranged HTTP fixture."""

import hashlib
import io
import json
import re

import pytest
from rsi_arena.benchmarks.trading import news
from rsi_arena.benchmarks.trading import yahoo_news as yahoo


def _row(story, symbol, day, title="Headline"):
    return {
        "uuid": story,
        "symbol": symbol,
        "report_date": day,
        "title": title,
        "publisher": "Wire",
        "link": "https://example.org/" + story,
        "news": "Full body must never be stored in a headline snapshot",
    }


class Reply(io.BytesIO):
    def __init__(self, body, status=200, region=None):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Range": region}


def test_range_projection_and_ticker_deduplication(tmp_path, monkeypatch):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    rows = [
        _row("b", "AAPL", "2026-10-31"),
        _row("a", "AAPL", "2026-03-07"),
        _row("a", "msft", "2026-03-07"),
        _row("d", "msft", "2026-03-06", ""),
        _row("c", "ZZZ", "2026-01-15"),
    ]
    file = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), file, row_group_size=2)
    data = file.getvalue()
    revision = "a" * 40
    metadata = {
        "sha": revision,
        "lastModified": "2026-12-21T00:00:00Z",
        "cardData": {"license": "odc-by"},
        "siblings": [
            {
                "rfilename": yahoo.FILE,
                "size": len(data),
                "lfs": {"sha256": hashlib.sha256(data).hexdigest()},
            }
        ],
    }

    def fetch(url, **headers):
        assert revision in url
        if "Range" not in headers:
            return Reply(json.dumps(metadata).encode())
        assert url == f"{yahoo.URL}/resolve/{revision}/{yahoo.FILE}"
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"])
        first, last = map(int, match.groups())
        return Reply(data[first : last + 1], 206, f"bytes {first}-{last}/{len(data)}")

    monkeypatch.setattr(yahoo, "_request", fetch)
    output = tmp_path / "headlines.jsonl"
    yahoo.main(
        ["--output", str(output), "--revision", revision, "--symbols", "MSFT", "AAPL"]
    )
    items, _ = news.read_feeds([output], {"AAPL", "MSFT"})
    assert [r["id"] for r in items] == ["yahoo-a", "yahoo-b"]
    assert items[0]["tickers"] == ["AAPL", "MSFT"]
    assert items[0]["published_at"] == "2026-03-07"
    assert items[0]["available_at"] == "2026-03-09T04:00:00Z"
    assert items[1]["available_at"] == "2026-11-02T05:00:00Z"
    assert all(r["summary"] == r["content"] == "" for r in items)
    assert "Full body" not in output.read_text()
    report = json.loads((tmp_path / "headlines.jsonl.json").read_bytes())
    assert report["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert report["source"]["revision"] == revision
    assert report["source"]["license"] == "odc-by"
    assert report["counts"] == {"MSFT": 1, "AAPL": 2}
    assert report["skipped_missing_date_title_or_uuid"] == 1
    assert report["bytes_fetched"] > 0
    for r in report["ranges"]:
        part = data[r["start"] : r["start"] + r["size"]]
        assert r["sha256"] == hashlib.sha256(part).hexdigest()
    with pytest.raises(FileExistsError):
        yahoo.prepare(output)
    with pytest.raises(ValueError, match="No news"):
        yahoo.prepare(tmp_path / "unknown", ["XYZ"], revision)


def test_conflicting_tag_dates_cannot_advance_availability():
    original = _row("id", "AAPL", "2026-03-10", "first")
    later = _row("id", "AMZN", "2026-03-11", "update")
    for pair in ([original, later], [later, original]):
        items, missing = yahoo._normalize(pair)
        assert missing == 0
        assert len(items) == 1
        assert items[0]["title"] == "update"
        assert items[0]["tickers"] == ["AAPL", "AMZN"]
        assert items[0]["available_at"] == "2026-03-13T04:00:00Z"


def test_requires_fixed_revision_and_metadata(monkeypatch):
    with pytest.raises(ValueError, match="commit"):
        yahoo._source("main")
    payload = {"sha": yahoo.REVISION, "cardData": {"license": "unknown"}}
    monkeypatch.setattr(
        yahoo, "_request", lambda _: Reply(json.dumps(payload).encode())
    )
    with pytest.raises(ValueError, match="license"):
        yahoo._source(yahoo.REVISION)


def test_latest_is_pinned_before_fetching_metadata(monkeypatch):
    requested = []

    def request(url):
        requested.append(url)
        return Reply(
            json.dumps(
                {
                    "sha": yahoo.REVISION,
                    "cardData": {"license": "odc-by"},
                    "lastModified": "2026-12-21T00:00:00Z",
                    "siblings": [
                        {
                            "rfilename": yahoo.FILE,
                            "size": 1000,
                            "lfs": {"sha256": "a" * 64},
                        }
                    ],
                }
            ).encode()
        )

    monkeypatch.setattr(yahoo, "_request", request)
    source = yahoo._source("latest")
    assert yahoo.REVISION in requested[1] and yahoo.REVISION in source["url"]


@pytest.mark.parametrize(
    "response",
    [
        Reply(b"ab", 200, "bytes 5-6/10"),
        Reply(b"ab", 206, "bytes 0-1/10"),
        Reply(b"a", 206, "bytes 5-6/10"),
    ],
)
def test_refuses_ignored_incorrect_and_partial_range(response, monkeypatch):
    stream = yahoo._RangeReader({"url": "https://example.org/", "file_bytes": 10})
    monkeypatch.setattr(yahoo, "_request", lambda *a, **kw: response)
    stream.seek(-5, 2)
    with pytest.raises(ValueError):
        stream.read(2)
    assert stream.ranges == []
