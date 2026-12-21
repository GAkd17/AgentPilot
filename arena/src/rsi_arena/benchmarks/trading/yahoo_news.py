"""Freeze ticker-linked Yahoo headlines from a pinned Defeat Beta archive.

Only the required metadata columns are read. Historical report dates have day
precision. We withhold the entire following Eastern day before admitting an
item. This is a research proxy, not evidence of point-in-time publication.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import urllib.request
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .data import DEFAULT_SYMBOLS

DATASET = "defeatbeta/yahoo-finance-data"
REVISION = "167e1d2cc70c3ff38f6443522997485ceb71c4ff"
FILE = "data/US/stock_news.parquet"
URL = f"https://huggingface.co/datasets/{DATASET}"
COLUMNS = ["uuid", "symbol", "title", "publisher", "report_date", "link"]


def _request(url, **headers):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "RSI-Arena/1.0",
            "Accept-Encoding": "identity",
            **headers,
        },
    )
    return urllib.request.urlopen(request, timeout=60)


def _source(revision):
    if revision == "latest":
        # Resolve once. Pin all subsequent metadata and byte range requests.
        with _request(f"https://huggingface.co/api/datasets/{DATASET}") as reply:
            revision = json.load(reply)["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Pin the full Hugging Face commit hash")
    api = (
        f"https://huggingface.co/api/datasets/{DATASET}/revision/{revision}?blobs=true"
    )
    with _request(api) as reply:
        metadata = json.load(reply)
    if metadata["sha"] != revision or metadata["cardData"].get("license") != "odc-by":
        raise ValueError("Unexpected revision or dataset license")
    (entry,) = [item for item in metadata["siblings"] if item["rfilename"] == FILE]
    return {
        "kind": "yahoo-news",
        "dataset": DATASET,
        "revision": revision,
        "snapshot_time": metadata["lastModified"],
        "url": f"{URL}/resolve/{revision}/{FILE}",
        "file_bytes": entry["size"],
        "file_sha256_reported_by_hub": entry["lfs"]["sha256"],
        "attribution": f"Defeat Beta, Yahoo Finance Data, {URL}/tree/{revision}",
        "license": "odc-by",
        "license_url": "https://opendatacommons.org/licenses/by/1-0/",
        "scope": "Research metadata only. Article rights remain with their publishers.",
    }


class _RangeReader(io.RawIOBase):
    """Let Arrow seek over HTTPS without downloading the article bodies."""

    def __init__(self, source):
        self.size = source["file_bytes"]
        self.url = source["url"]
        self.position = 0
        self.ranges = []

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        target = (0, self.position, self.size)[whence] + offset
        if not 0 <= target <= self.size:
            raise ValueError("Invalid Parquet seek")
        self.position = target
        return target

    def tell(self):
        return self.position

    def read(self, size=-1):
        start = self.position
        size = min(size, self.size - start)
        if not 0 <= size <= 16 * 1024**2:
            raise ValueError("Unexpected Parquet metadata request size")
        if not size:
            return b""
        region = f"{start}-{start + size - 1}"
        with _request(self.url, Range=f"bytes={region}") as reply:
            if (
                reply.status != 206
                or reply.headers.get("Content-Range") != f"bytes {region}/{self.size}"
            ):
                raise ValueError("News server did not return the requested byte range")
            data = reply.read(size + 1)
        if len(data) != size:
            raise ValueError("Incomplete Parquet range")
        self.position += size
        self.ranges.append(
            {"start": start, "size": size, "sha256": hashlib.sha256(data).hexdigest()}
        )
        return data


def _rows(file, symbols):
    import pyarrow.parquet as pq

    parquet = pq.ParquetFile(file, pre_buffer=True)
    column = parquet.schema.names.index("symbol")
    # Filter on the original case-sensitive Parquet statistics. The source
    # contains both lower- and uppercase symbols. Recheck every selected row.
    keys = symbols.union(s.lower() for s in symbols)
    for index in range(parquet.num_row_groups):
        stats = parquet.metadata.row_group(index).column(column).statistics
        if (
            stats
            and stats.has_min_max
            and not any(stats.min <= s <= stats.max for s in keys)
        ):
            continue
        table = parquet.read_row_group(index, columns=COLUMNS, use_threads=False)
        for row in table.to_pylist():
            if (row["symbol"] or "").upper() in symbols:
                yield row


def _normalize(rows):
    articles = {}
    missing = 0
    zone = ZoneInfo("America/New_York")
    for row in rows:
        title = (row["title"] or "").strip()
        if not title or not row["report_date"] or not row["uuid"]:
            missing += 1
            continue
        day = date.fromisoformat(row["report_date"])
        allowed = datetime.combine(day + timedelta(days=2), time.min, zone)
        key = "yahoo-" + row["uuid"]
        item = {
            "id": key,
            "published_at": day.isoformat(),
            "available_at": allowed.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "tickers": [row["symbol"].upper()],
            "title": title,
            "summary": "",
            "content": "",
            "source": row["publisher"] or "Yahoo Finance",
            "url": row["link"] or "",
        }
        # Multiple ticker tags for the same article are one item. If a tag
        # carries a later date, delay the entire item until that date's cutoff.
        prior = articles.get(key)
        if prior:
            tickers = sorted(set(prior["tickers"] + item["tickers"]))
            if prior["published_at"] >= item["published_at"]:
                item = prior
            item["tickers"] = tickers
        articles[key] = item
    return (
        sorted(articles.values(), key=lambda a: (a["available_at"], a["id"])),
        missing,
    )


def prepare(output: Path, symbols=DEFAULT_SYMBOLS, revision=REVISION):
    manifest = output.with_name(output.name + ".json")
    if output.exists() or manifest.exists():
        raise FileExistsError("Use a new path for each frozen news archive")
    selected = set(symbols)
    if not selected or any(
        not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", s) for s in selected
    ):
        raise ValueError("Provide uppercase stock symbols")
    source = _source(revision)
    with _RangeReader(source) as stream:
        items, missing = _normalize(_rows(stream, selected))
    counts = Counter(ticker for item in items for ticker in item["tickers"])
    if selected - counts.keys():
        raise ValueError(f"No news for {sorted(selected - counts.keys())}")
    data = b"".join(
        (json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n").encode()
        for item in items
    )
    report = {
        "source": source,
        "columns": COLUMNS,
        "prepared_at": datetime.now(UTC).isoformat(),
        "availability": "Midnight America/New_York two calendar days after report_date. "
        "No intraday timestamp or historical capture guarantee.",
        "first_date": items[0]["published_at"],
        "last_date": items[-1]["published_at"],
        "rows": len(items),
        "skipped_missing_date_title_or_uuid": missing,
        "counts": dict(counts),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes_fetched": sum(r["size"] for r in stream.ranges),
        "ranges": stream.ranges,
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
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--revision",
        default=REVISION,
        help="Full Hugging Face commit hash or latest for an update",
    )
    parser.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    args = parser.parse_args(argv)
    try:
        report = prepare(args.output, args.symbols, args.revision)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        parser.error(str(exc))
    print(
        json.dumps({k: v for k, v in report.items() if k != "ranges"}, sort_keys=True)
    )


if __name__ == "__main__":
    main()
