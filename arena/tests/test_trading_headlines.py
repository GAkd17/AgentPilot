"""Offline tests of the pinned RSS feed and its point-in-time visibility rule."""

import csv
import hashlib
import io
import json

import pytest
from rsi_arena.benchmarks.trading import headlines
from rsi_arena.benchmarks.trading.data import DEFAULT_SYMBOLS


def _csv(*rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, sorted(headlines.FIELDS))
    writer.writeheader()
    for idx, row in enumerate(rows):
        writer.writerow(
            {
                "id": str(idx),
                "published_utc": "2025-01-01T01:02:03Z",
                "first_seen_utc": "2025-01-01T02:00:00Z",
                "title": "Apple reports quarterly earnings",
                "source": "Example wire",
                **row,
            }
        )
    return output.getvalue().encode()


def test_ticker_tags_and_common_words():
    tags = headlines._tickers(
        "Apple, Amazon, Caterpillar, Walt Disney, J&J, J.P. Morgan Chase, "
        "Coca-Cola, Microsoft, Procter & Gamble and ExxonMobil"
    )
    assert tags == sorted(DEFAULT_SYMBOLS)
    assert headlines._tickers("CAT scan, KO, paying guest (PG), DIS") == []
    assert headlines._tickers("Apple growers and the Amazon rainforest") == []
    assert headlines._tickers("NASDAQ:MSFT $PG NYSE:CAT $KO $DIS") == [
        "CAT",
        "DIS",
        "KO",
        "MSFT",
        "PG",
    ]
    assert headlines._tickers("MSFT, Microsoft, MSFTX, AMZN, AAPL") == [
        "AAPL",
        "AMZN",
        "MSFT",
    ]


def test_visibility_requires_both_timestamps_and_includes_exact_cutoff():
    sample = _csv(
        {"title": "Wall Street awaits FOMC decision"},
        {"published_utc": "2025-01-01T02:01:00Z", "snippet": "Microsoft too."},
        {"first_seen_utc": "2025-01-01T02:01:01Z"},
        {"published_utc": "2025-01-01T02:01:01Z"},
        {"published_utc": "2025-02-30T01:02:03Z"},
        {"first_seen_utc": "2025-01-01T01:30:00"},
        {"duplicate_of": "1"},
        {"title": "Local sports roundup"},
    )
    cutoff = headlines._time("2025-01-01T02:01:00Z")
    (market, company), skipped = headlines._normalize(sample, cutoff)
    assert market["tickers"] == []
    assert market["available_at"] == "2025-01-01T02:00:00Z"
    assert company["available_at"] == company["published_at"] == "2025-01-01T02:01:00Z"
    assert company["tickers"] == ["AAPL", "MSFT"]
    assert company["summary"] == "Microsoft too."
    assert company["content"] == ""
    assert skipped == {
        "after_cutoff": 2,
        "invalid_timestamp": 2,
        "duplicate": 1,
        "out_of_scope": 1,
    }


def test_latest_pins_download_and_preserves_manifest(tmp_path, monkeypatch):
    raw = _csv({"first_seen_utc": "2025-01-02T01:00:00Z"}, {})
    requests = []

    def download(url):
        requests.append(url)
        if "/view/" in url:
            return io.BytesIO(b'{"currentVersionNumber":37}')
        return io.BytesIO(raw)

    monkeypatch.setattr(headlines, "_download", download)
    output = tmp_path / "feed.jsonl"
    headlines.main(["--output", str(output), "--version", "latest"])
    report = json.loads((tmp_path / "feed.jsonl.json").read_bytes())
    assert requests[1].endswith("/news_headlines.csv?datasetVersionNumber=37")
    assert report["source"]["version"] == 37
    assert report["source"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert [json.loads(line)["id"] for line in output.read_bytes().splitlines()] == [
        "tigzig-1",
        "tigzig-0",
    ]
    with pytest.raises(FileExistsError):
        headlines.prepare(output)
    with pytest.raises(ValueError, match="checksum"):
        headlines.prepare(tmp_path / "bad.jsonl")
    assert not (tmp_path / "bad.jsonl").exists()
    assert requests[-1].endswith("datasetVersionNumber=14")


def test_rejects_changed_schema_and_ambiguous_ids():
    cutoff = headlines._time("2025-01-02T00:00:00Z")
    with pytest.raises(ValueError, match="columns"):
        headlines._normalize(b"id,title\n1,Apple\n", cutoff)
    with pytest.raises(ValueError, match="Duplicate"):
        headlines._normalize(_csv({"id": "2"}, {"id": "2"}), cutoff)
