"""Freeze TigZig RSS headlines for local trading research.

Use --version latest with a new --output for each daily snapshot. Upstream
first_seen_utc records the RSS collector's clock, not the Kaggle release time.
The publishers retain rights to their headlines and snippets.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .data import KAGGLE, _download, _sidecar

DATASET = "amarharolikar/financial-news-headlines-daily"
VERSION = 14
CSV_SHA256 = "82f911739389604ad1731dd785c37e728ece1e49e0f606fff94e7056f785c500"
FIELDS = {
    "id",
    "published_utc",
    "first_seen_utc",
    "title",
    "snippet",
    "url",
    "source",
    "publisher",
    "category",
    "duplicate_of",
}

# Plain short tokens like CAT, KO and PG are ambiguous outside a stock quote.
_QUOTED = re.compile(r"(?:\$|\b(?:NYSE|NASDAQ)\s*:\s*)(CAT|DIS|KO|PG)\b")
_NAMES = {
    "AAPL": r"AAPL|Apple",
    "AMZN": r"AMZN|Amazon",
    "CAT": r"Caterpillar",
    "DIS": r"Disney",
    "JNJ": r"JNJ|J&J|Johnson (?:&|and) Johnson",
    "JPM": r"JPM|J\.?\s*P\.?\s*Morgan(?: Chase)?",
    "KO": r"Coca[- ]Cola",
    "MSFT": r"MSFT|Microsoft",
    "PG": r"P&G|Procter (?:&|and) Gamble",
    "XOM": r"XOM|Exxon(?: ?Mobil)?",
}
_COMPANIES = re.compile(
    r"\b(?:" + "|".join(f"(?P<{s}>{pattern})" for s, pattern in _NAMES.items()) + r")\b"
)
_AMBIGUOUS = {
    "AAPL": re.compile(
        r"\b(?:Big Apple|[Aa]pple (?:cider|pie|juice|orchard|harvest|fruit|growers?)|"
        r"orchards?|growers?|crops?|poor weather)\b"
    ),
    "AMZN": re.compile(
        r"\b(?:rainforest|river|basin|jungle|indigenous|deforestation|"
        r"tribes?|forest|Brazilian Amazon|Amazon (?:fish|barges|region)|"
        r"the Amazon(?!\s+\w)|water crisis in the Amazon)\b",
        re.IGNORECASE,
    ),
}
_MARKET = re.compile(
    r"\b(?:Fed|FOMC|Federal Reserve|S&P 500|Dow Jones|Nasdaq|Wall Street|"
    r"US Treasur(?:y|ies)|Treasury yields?|Brent|WTI|OPEC|"
    r"(?i:crude oil|nonfarm payrolls?|jobless claims|"
    r"U\.?S\.? (?:inflation|jobs|employment|CPI|GDP|PCE|tariffs?|retail sales)))\b"
)


def _tickers(text):
    names = {match.lastgroup for match in _COMPANIES.finditer(text)}
    for symbol, context in _AMBIGUOUS.items():
        if symbol in names and context.search(text) and symbol not in text:
            names.remove(symbol)
    return sorted(names.union(_QUOTED.findall(text)))


def _time(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("Expected a UTC timestamp in YYYY-MM-DDTHH:MM:SSZ format")
    return datetime.fromisoformat(value)


def _normalize(raw, cutoff):
    csv_file = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig", newline="")
    reader = csv.DictReader(csv_file)
    if not FIELDS.issubset(reader.fieldnames or ()):
        raise ValueError("Unexpected Kaggle headline columns")
    skipped = Counter()
    items = {}
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"Malformed headline row {reader.line_num}")
        if row["duplicate_of"].strip():
            skipped["duplicate"] += 1
            continue
        title, summary = row["title"].strip(), row["snippet"].strip()
        key = row["id"].strip()
        source = row["publisher"].strip() or row["source"].strip()
        if not title or not key or not source:
            skipped["missing_metadata"] += 1
            continue
        try:
            published = _time(row["published_utc"])
            seen = _time(row["first_seen_utc"])
        except ValueError:
            skipped["invalid_timestamp"] += 1
            continue
        if max(published, seen) > cutoff:
            skipped["after_cutoff"] += 1
            continue
        tickers = _tickers(title + "\n" + summary)
        if not tickers and not _MARKET.search(title):
            skipped["out_of_scope"] += 1
            continue
        if key in items:
            raise ValueError(f"Duplicate headline ID {key}")
        items[key] = {
            "id": f"tigzig-{key}",
            "published_at": row["published_utc"],
            "available_at": max(row["published_utc"], row["first_seen_utc"]),
            "tickers": tickers,
            "topics": [row["category"]] if row["category"] else [],
            "title": title,
            "summary": summary,
            "content": "",
            "source": source,
            "url": row["url"].strip(),
        }
    if not items:
        raise ValueError("No matching headlines by the requested cutoff")
    return sorted(items.values(), key=lambda a: (a["available_at"], a["id"])), skipped


def prepare(output: Path, version=VERSION, as_of=None):
    manifest = _sidecar(output)
    if output.exists() or manifest.exists():
        raise FileExistsError("Use a new path for each frozen headline snapshot")
    now = datetime.now(UTC).replace(microsecond=0)
    cutoff = min(_time(as_of), now) if as_of is not None else now
    if version == "latest":
        with _download(f"{KAGGLE}/view/{DATASET}") as reply:
            version = json.load(reply)["currentVersionNumber"]
    version = int(version)
    if version < 1:
        raise ValueError("Use a positive dataset version or latest")
    url = (
        f"{KAGGLE}/download/{DATASET}/news_headlines.csv?datasetVersionNumber={version}"
    )
    with _download(url) as reply:
        raw = reply.read()
    checksum = hashlib.sha256(raw).hexdigest()
    if version == VERSION and checksum != CSV_SHA256:
        raise ValueError("Reference headline CSV checksum mismatch")
    items, skipped = _normalize(raw, cutoff)
    data = b"".join(
        (json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n").encode()
        for item in items
    )
    report = {
        "source": {
            "kind": "kaggle-headlines",
            "dataset": DATASET,
            "version": version,
            "url": url,
            "sha256": checksum,
            "attribution": f"Amar Harolikar, TigZig, https://www.kaggle.com/datasets/{DATASET}",
            "scope": "Local research. Publishers retain rights to headlines and summaries.",
        },
        "prepared_at": now.isoformat(),
        "cutoff": cutoff.isoformat(),
        "availability": "Later of published_utc and first_seen_utc at the RSS collector.",
        "first_date": items[0]["available_at"],
        "last_date": items[-1]["available_at"],
        "rows": len(items),
        "counts": dict(Counter(s for item in items for s in item["tickers"])),
        "market_only": sum(not item["tickers"] for item in items),
        "skipped": dict(skipped),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("xb") as file:
        file.write(data)
    with manifest.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2, sort_keys=True)
        file.write("\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=VERSION)
    parser.add_argument(
        "--output", type=Path, default=Path(".local/trading-news/headlines.jsonl")
    )
    parser.add_argument("--as-of", help="Inclusive UTC cutoff, YYYY-MM-DDTHH:MM:SSZ")
    args = parser.parse_args(argv)
    try:
        report = prepare(args.output, args.version, args.as_of)
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
