"""Offline provider fixtures, session cutoffs and immutable snapshot extension."""

import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime

import pytest
from rsi_arena.benchmarks.trading import data


def _archive(tmp_path, version, lines):
    path = tmp_path / f"sp500-v{version}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("sp500_stocks.csv", (2025, 1, 6, 18, 30, 0))
        archive.writestr(info, "date,open,high,low,close,volume,symbol\n" + lines)
    return path


SAMPLE = "2025-01-02,20,21,19,20,200.0,MSFT\n2025-01-02,10,12,9,11,100.0,AAPL\n"
EXTRA = "2025-01-03,20,22,19,21,100.0,MSFT\n2025-01-03,10,12,9,11,200.0,AAPL\n"


def test_archive_ordering_digest_and_build_day_embargo(tmp_path):
    path = _archive(tmp_path, 1, SAMPLE + "2025-01-06,20,21,19,20,200.0,MSFT\n")
    result = tmp_path / "one.csv"
    args = ["--version", "1", "--symbols", "MSFT", "AAPL", "--output", str(result)]
    data.main(args)
    assert result.read_text().splitlines() == [
        "date,symbol,open,high,low,close,volume",
        "2025-01-02,AAPL,10.0,12.0,9.0,11.0,100",
        "2025-01-02,MSFT,20.0,21.0,19.0,20.0,200",
    ]
    manifest = json.loads((tmp_path / "one.csv.json").read_bytes())
    assert manifest["source"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest["sha256"] == hashlib.sha256(result.read_bytes()).hexdigest()
    assert manifest["source"]["version"] == 1
    assert manifest["last_session"] == "2025-01-02"
    with pytest.raises(SystemExit):
        data.main(args)


def test_archive_bad_grid_and_bad_pin(tmp_path):
    path = _archive(tmp_path, data.HISTORY_VERSION, SAMPLE + EXTRA.splitlines()[0])
    with pytest.raises(ValueError, match="checksum"):
        data._archive(tmp_path, data.HISTORY_VERSION)
    with pytest.raises(ValueError, match="Missing"):
        syms = {"MSFT", "AAPL"}
        data._render(data._kaggle_days(path, syms, "2025", "2026"), syms)
    duplicate = _archive(tmp_path, 1, SAMPLE * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        data._kaggle_days(duplicate, {"AAPL"}, "2025", "2026")


def test_extend_requires_new_sessions_and_unchanged_prefix(tmp_path, monkeypatch):
    _archive(tmp_path, 1, SAMPLE)
    first = tmp_path / "early.csv"
    data.main(["--version", "1", "--symbols", "MSFT", "AAPL", "--output", str(first)])
    second = tmp_path / "late.csv"
    extend = ["--previous", str(first), "--output", str(second)]
    with pytest.raises(SystemExit):
        data.main(["--version", "1", *extend])
    _archive(tmp_path, 2, SAMPLE.replace("200.0", "201.0") + EXTRA)
    with pytest.raises(SystemExit):
        data.main(["--version", "2", *extend])
    assert not second.exists()
    _archive(tmp_path, 3, SAMPLE + EXTRA)
    monkeypatch.setattr(
        data, "_download", lambda _: io.BytesIO(b'{"currentVersionNumber":3}')
    )
    data.main(extend)
    assert second.read_bytes().startswith(first.read_bytes())
    manifest = json.loads((tmp_path / "late.csv.json").read_bytes())
    assert manifest["sessions"] == 2
    assert manifest["previous_sha256"] == hashlib.sha256(first.read_bytes()).hexdigest()


def test_yahoo_window_uses_new_york_session_and_quote_ohlc(tmp_path, monkeypatch):
    result = {
        "meta": {
            "symbol": "AAPL",
            "currency": "USD",
            "exchangeTimezoneName": "America/New_York",
            "dataGranularity": "1d",
        },
        "timestamp": [
            int(datetime(2025, 1, d, 14, 30, tzinfo=UTC).timestamp()) for d in (2, 3)
        ],
        "indicators": {
            "quote": [
                {
                    "open": [10, 100],
                    "high": [12, 120],
                    "low": [8, 80],
                    "close": [11, 110],
                    "volume": [1000, 1500],
                }
            ],
            "adjclose": [{"adjclose": [999, 999]}],
        },
    }
    raw = json.dumps({"chart": {"error": None, "result": [result]}}).encode()
    monkeypatch.setattr(data, "_download", lambda _: io.BytesIO(raw))
    first = tmp_path / "first.csv"
    data.main(
        [
            "--yahoo",
            "--symbols",
            "AAPL",
            "--start",
            "2025-01-02",
            "--end",
            "2025-01-02",
            "--output",
            str(first),
        ]
    )
    assert first.read_text().splitlines()[1:] == [
        "2025-01-02,AAPL,10.0,12.0,8.0,11.0,1000"
    ]
    second = tmp_path / "second.csv"
    data.main(
        ["--previous", str(first), "--end", "2025-01-03", "--output", str(second)]
    )
    assert second.read_bytes().startswith(first.read_bytes())
    assert "2025-01-03,AAPL" in second.read_text()
    assert json.loads(data._sidecar(second).read_bytes())["source"]["kind"] == "yahoo"


@pytest.mark.parametrize("month,utc_hour", [(1, 22), (7, 21)])
def test_only_completed_us_bars(month, utc_hour):
    before = datetime(2025, month, 15, utc_hour - 1, 59, tzinfo=UTC)
    assert data._last_completed_date(before) == date(2025, month, 14)
    assert data._last_completed_date(before.replace(hour=utc_hour)) == date(
        2025, month, 15
    )


def test_observed_hourly_bars_are_aggregated_only_when_complete(tmp_path):
    hours = {
        f"2025-10-01 {hour}:00:00": {
            "1. open": str(hour),
            "2. high": "17",
            "3. low": "9",
            "4. close": str(hour + 1),
            "5. volume": "12",
        }
        for hour in reversed(range(10, 16))
    }
    payload = {
        "Meta Data": {
            "2. Symbol": "AAPL",
            "4. Interval": "60min",
            "6. Time Zone": "US/Eastern",
        },
        "Time Series (60min)": hours,
    }
    path = tmp_path / "daily_prices_AAPL.json"
    path.write_text(json.dumps(payload))
    args = tmp_path, {"AAPL"}, "2025", "2026"
    dates, source = data._ai_trader(*args)
    assert dates["2025-10-01"]["AAPL"] == (10, 17, 9, 16, 72)
    assert (
        source["files_sha256"][path.name]
        == hashlib.sha256(path.read_bytes()).hexdigest()
    )
    hours.popitem()
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="Incomplete"):
        data._ai_trader(*args)


@pytest.mark.parametrize(
    "bad",
    [
        ("nan", 2, 1, 2, 3),
        (1, 2, 1, 3, 3),
        (1, 2, 1, 1, -1),
        (1, 2, 1, 1, 0.5),
        (None, 2, 1, 1, 3),
        (1, 2, 1, 1, True),
    ],
)
def test_invalid_prices_and_volumes_rejected(bad):
    with pytest.raises(ValueError):
        data._bar(bad)


def test_duplicate_source_keys_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        json.loads('{"x":1,"x":2}', object_pairs_hook=data._unique)


def test_previous_snapshot_checked_before_download(tmp_path, monkeypatch):
    previous = tmp_path / "previous.csv"
    previous.write_bytes(b"edited")
    data._sidecar(previous).write_text('{"sha256":"different"}')
    monkeypatch.setattr(data, "_download", lambda _: pytest.fail("unexpected download"))
    with pytest.raises(SystemExit):
        data.main(["--previous", str(previous), "--output", str(tmp_path / "new.csv")])
