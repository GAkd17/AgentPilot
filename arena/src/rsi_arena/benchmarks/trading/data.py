"""Prepare daily US equity snapshots outside the solver and evaluation sandbox.

Use a versioned Kaggle archive, a Yahoo Finance chart, or the six observed
hourly bars per day from AI-Trader v1. Keep the originals and provenance on
the operator side. Output is sorted by session and ticker without imputation.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import shutil
import tempfile
import urllib.request
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATASET = "darkmatternet/s-and-p-500-stocks-25-years-of-data-updated-daily"
KAGGLE = "https://api.kaggle.com/v1/datasets"
HISTORY_VERSION = 265
HISTORY_SHA256 = "d029084722ac6416a4fac3fa0d2a2d88893f0374435e309d35952140541b1e36"
DEFAULT_SYMBOLS = [
    "AAPL",
    "AMZN",
    "CAT",
    "DIS",
    "JNJ",
    "JPM",
    "KO",
    "MSFT",
    "PG",
    "XOM",
]
FIELDS = ("open", "high", "low", "close", "volume")
HEADER = ("date", "symbol", *FIELDS)


def _last_completed_date(now):
    eastern = now.astimezone(ZoneInfo("America/New_York"))
    # Allow one hour after a normal close even on early-close days.
    return eastern.date() - timedelta(days=int(eastern.hour < 17))


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "RSI-Arena/1.0"})
    return urllib.request.urlopen(request, timeout=120)


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON property in market data")
    return fields


def _archive(directory, version):
    if version == "latest":
        with _download(f"{KAGGLE}/view/{DATASET}") as reply:
            version = json.load(reply)["currentVersionNumber"]
    version = int(version)
    if version < 1:
        raise ValueError("Use a positive dataset version or latest")
    path = directory / f"sp500-v{version}.zip"
    url = f"{KAGGLE}/download/{DATASET}?datasetVersionNumber={version}"
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        source = path if path.exists() else Path(tmp) / path.name
        if source != path:
            with _download(url) as reply, source.open("xb") as out:
                shutil.copyfileobj(reply, out)
        with source.open("rb") as file:
            checksum = hashlib.file_digest(file, "sha256").hexdigest()
        if version == HISTORY_VERSION and checksum != HISTORY_SHA256:
            raise ValueError("Reference Kaggle archive checksum mismatch")
        with zipfile.ZipFile(source) as archive:
            # Kaggle publishes daily, sometimes during US market hours.
            # Exclude the build date to avoid ingesting a partial daily bar.
            built = date(*archive.getinfo("sp500_stocks.csv").date_time[:3])
        if source != path:
            source.rename(path)
    return (
        path,
        {
            "kind": "kaggle",
            "dataset": DATASET,
            "version": version,
            "url": url,
            "sha256": checksum,
            "archive_date": str(built),
            "price_basis": "OHLC as published. Adjustments and historical vintage unverified.",
            "universe": "Current constituents. Subject to survivorship and selection bias.",
        },
    )


def _bar(values):
    if any(v is None or isinstance(v, bool) for v in values):
        raise ValueError("Missing or invalid price")
    opening, high, low, close, volume = map(float, values)
    if not all(math.isfinite(v) for v in (opening, high, low, close, volume)):
        raise ValueError("Non-finite OHLCV")
    # The archive has tiny float roundoff at some session extrema.
    prices = [round(v, 8) for v in (opening, high, low, close)]
    opening, high, low, close = prices
    if not (0 < low <= opening <= high and low <= close <= high):
        raise ValueError("Invalid OHLC bounds")
    if volume < 0 or not volume.is_integer():
        raise ValueError("US stock volume must be a nonnegative integer")
    return (*prices, int(volume))


def _kaggle_days(path, symbols, start, end):
    dates = {}
    with zipfile.ZipFile(path) as archive, archive.open("sp500_stocks.csv") as file:
        rows = csv.reader(io.TextIOWrapper(file, encoding="utf-8-sig", newline=""))
        if next(rows, None) != ["date", *FIELDS, "symbol"]:
            raise ValueError("Unexpected Kaggle daily schema")
        for row in rows:
            if len(row) != 7:
                raise ValueError(f"Malformed archive row {rows.line_num}")
            stamp, symbol = row[0], row[-1]
            if start <= stamp <= end:
                # Use the archive-wide grid to catch gaps common to selected names.
                bars = dates.setdefault(stamp, {})
                if symbol in symbols:
                    if symbol in bars:
                        raise ValueError(f"Duplicate {symbol} on {stamp}")
                    bars[symbol] = _bar(row[1:-1])
    return dates


def _yahoo_days(symbols, start, end):
    """Use quote OHLC throughout. No separate adjusted close or dividend reinvestment."""
    zone = ZoneInfo("America/New_York")
    first = datetime.combine(start, datetime.min.time(), zone)
    after = datetime.combine(end + timedelta(days=1), datetime.min.time(), zone)
    dates, sources = {}, {}
    for symbol in sorted(symbols):
        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
            f"?period1={int(first.timestamp())}&period2={int(after.timestamp())}&interval=1d"
        )
        with _download(url) as reply:
            raw = reply.read()
        payload = json.loads(raw, object_pairs_hook=_unique)["chart"]
        if payload["error"] or not payload["result"]:
            raise ValueError(f"Yahoo chart unavailable for {symbol}")
        (result,) = payload["result"]
        meta = result["meta"]
        if (
            meta["symbol"] != symbol
            or meta["currency"] != "USD"
            or meta["exchangeTimezoneName"] != str(zone)
            or meta["dataGranularity"] != "1d"
        ):
            raise ValueError(f"Unexpected Yahoo market metadata for {symbol}")
        (quotes,) = result["indicators"]["quote"]
        columns = [quotes[k] for k in FIELDS]
        for ts, *values in zip(result["timestamp"], *columns, strict=True):
            day = datetime.fromtimestamp(ts, zone).date()
            if start <= day <= end:
                bars = dates.setdefault(str(day), {})
                if symbol in bars:
                    raise ValueError(f"Duplicate {symbol} on {day}")
                bars[symbol] = _bar(values)
        sources[symbol] = {"url": url, "sha256": hashlib.sha256(raw).hexdigest()}
    return (
        dates,
        {
            "kind": "yahoo",
            "responses": sources,
            "price_basis": "Yahoo chart quote OHLC. No extra dividend or split adjustments.",
        },
    )


def _ai_trader(directory, symbols, start, end):
    """Aggregate observed 10:00 through 15:00 Eastern labels, not official sessions."""
    dates, digests = {}, {}
    for symbol in sorted(symbols):
        path = directory / f"daily_prices_{symbol}.json"
        raw = path.read_bytes()
        digests[path.name] = hashlib.sha256(raw).hexdigest()
        payload = json.loads(raw, object_pairs_hook=_unique)
        meta = payload["Meta Data"]
        if (
            meta["2. Symbol"] != symbol
            or meta["4. Interval"] != "60min"
            or meta["6. Time Zone"] not in ("America/New_York", "US/Eastern")
        ):
            raise ValueError(f"Unexpected AI-Trader market metadata for {symbol}")
        daily = {}
        for label, item in payload["Time Series (60min)"].items():
            stamp, hour = label.split(" ")
            if start <= stamp <= end:
                values = [item[f"{i}. {name}"] for i, name in enumerate(FIELDS, 1)]
                daily.setdefault(stamp, {})[hour] = _bar(values)
        for stamp, by_hour in daily.items():
            if set(by_hour) != {f"{hour}:00:00" for hour in range(10, 16)}:
                raise ValueError(
                    f"Incomplete AI-Trader hourly grid for {symbol} on {stamp}"
                )
            bars = [by_hour[h] for h in sorted(by_hour)]
            dates.setdefault(stamp, {})[symbol] = (
                bars[0][0],
                max(b[1] for b in bars),
                min(b[2] for b in bars),
                bars[-1][3],
                sum(b[4] for b in bars),
            )
    return (
        dates,
        {
            "kind": "ai-trader-v1",
            "url": "https://github.com/HKUDS/AI-Trader/tree/Official-AITrader-v1/data",
            "files_sha256": digests,
            "price_basis": "Only six archived hourly bars per day. Opening price is a proxy.",
        },
    )


def _render(dates, symbols):
    if not dates:
        raise ValueError("No completed trading days in range")
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(HEADER)
    for stamp, bars in sorted(dates.items()):
        day = date.fromisoformat(stamp)
        if stamp != day.isoformat() or day.weekday() >= 5:
            raise ValueError(f"Unexpected US trading date {stamp}")
        if set(bars) != symbols:
            raise ValueError(
                f"Missing prices on {stamp} for {sorted(symbols - set(bars))}"
            )
        for symbol, bar in sorted(bars.items()):
            writer.writerow((stamp, symbol, *bar))
    return output.getvalue().encode("utf-8")


def _sidecar(path):
    return path.with_name(path.name + ".json")


def prepare(args):
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or _sidecar(output).exists():
        raise FileExistsError("Use a new output path for each snapshot")
    prior = None
    if args.previous:
        prior = json.loads(_sidecar(args.previous).read_bytes())
        original = args.previous.read_bytes()
        if hashlib.sha256(original).hexdigest() != prior["sha256"]:
            raise ValueError("Previous snapshot hash mismatch")
        kind = prior["source"]["kind"]
        if (
            kind not in ("kaggle", "yahoo")
            or args.ai_trader_dir
            or (args.yahoo and kind != "yahoo")
            or (args.version and kind != "kaggle")
        ):
            raise ValueError("Extend a Kaggle or Yahoo snapshot with the same source")
        if args.start or args.symbols:
            raise ValueError("A previous snapshot fixes the start and symbol universe")
    names = prior["symbols"] if prior else args.symbols or DEFAULT_SYMBOLS
    symbols = set(names)
    if (
        not symbols
        or len(symbols) != len(names)
        or any(not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", s) for s in symbols)
    ):
        raise ValueError("Use distinct uppercase US symbols")

    now = datetime.now(UTC)
    complete = _last_completed_date(now)
    start = date.fromisoformat(
        prior["requested_start"] if prior else args.start or "2020-01-01"
    )
    end = date.fromisoformat(args.end) if args.end else complete
    if start > end or end > complete:
        raise ValueError("Require start <= end and completed sessions only")
    if args.ai_trader_dir:
        dates, source = _ai_trader(args.ai_trader_dir, symbols, str(start), str(end))
    elif args.yahoo or (prior and prior["source"]["kind"] == "yahoo"):
        dates, source = _yahoo_days(symbols, start, end)
    else:
        archive, source = _archive(output.parent, args.version or "latest")
        stop = min(end, date.fromisoformat(source["archive_date"]) - timedelta(days=1))
        dates = _kaggle_days(archive, symbols, str(start), str(stop))
    data = _render(dates, symbols)
    if prior:
        if not data.startswith(original):
            raise ValueError(
                "Historical prices changed. Do not splice revised data into a forward run"
            )
        if data == original:
            raise ValueError("No new complete session published yet")

    manifest = {
        "source": source,
        "prepared_at": now.isoformat(),
        "requested_start": str(start),
        "requested_end": str(end),
        "symbols": sorted(symbols),
        "first_session": min(dates),
        "last_session": max(dates),
        "sessions": len(dates),
        "rows": len(dates) * len(symbols),
        "sha256": hashlib.sha256(data).hexdigest(),
        "previous_sha256": prior["sha256"] if prior else None,
    }
    with output.open("xb") as file:
        file.write(data)
    with _sidecar(output).open("x", encoding="utf-8") as file:
        json.dump(manifest, file, indent=2, sort_keys=True)
        file.write("\n")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New CSV path")
    parser.add_argument(
        "--previous", type=Path, help="Require a byte-identical historical prefix"
    )
    parser.add_argument("--symbols", nargs="+", help="US tickers separated by spaces")
    parser.add_argument("--start", help="First included date, default 2020-01-01")
    parser.add_argument("--end", help="Last included date, default completed US dates")
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--version",
        help="Kaggle version number, default latest. Use 265 for the reference.",
    )
    source.add_argument(
        "--yahoo",
        action="store_true",
        help="Yahoo Finance daily charts (personal research)",
    )
    source.add_argument(
        "--ai-trader-dir", type=Path, help="AI-Trader v1 data/ with hourly US JSON"
    )
    try:
        result = prepare(parser.parse_args(argv))
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
