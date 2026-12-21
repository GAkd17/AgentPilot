"""Load a hash-pinned point-in-time market, archive and official resolution."""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from rsi_arena.manifests import resolve_held_out_task_ids_for_evaluator
from rsi_arena.run_layout import file_digest

from .news import utc, window


def official_winner(market, resolution):
    tokens = resolution["tokens"]
    if (
        resolution["condition_id"] != market["condition_id"]
        or resolution["closed"] is not True
        or len(tokens) != 2
        or {t["outcome"] for t in tokens} != {"Yes", "No"}
        or any(
            type(t["winner"]) is not bool or float(t["price"]) != int(t["winner"])
            for t in tokens
        )
    ):
        raise ValueError(
            "Expected a closed, fully resolved binary market for this condition"
        )
    winners = [t["outcome"] for t in tokens if t["winner"]]
    if len(winners) != 1:
        raise ValueError("Expected one resolved outcome")
    return winners[0]


@dataclass(frozen=True)
class MarketTask:
    directory: Path
    market: dict
    snapshot: dict
    winner: str
    market_digest: str


class MarketRelease:
    def __init__(self, directory, plan):
        self.directory = Path(directory)
        roster = self.directory / "roster.json"
        if file_digest(roster) != plan.source_reference:
            raise ValueError("Polymarket roster differs from campaign freeze")
        self.rows = json.loads(roster.read_bytes())["tasks"]
        if any(
            not re.fullmatch(r"pm-[0-9]+", k)
            or v["split"] not in {"development", "held_out"}
            for k, v in self.rows.items()
        ):
            raise ValueError("Invalid Polymarket roster")
        dev = tuple(k for k, v in self.rows.items() if v["split"] == "development")
        if dev != plan.development_task_ids:
            raise ValueError("Polymarket development roster differs from campaign")
        self.held_out = resolve_held_out_task_ids_for_evaluator(
            plan.dataset_boundary.held_out_set,
            [k for k, v in self.rows.items() if v["split"] == "held_out"],
        )

    def task(self, task_id):
        return load_task(self.directory / task_id, self.rows[task_id])


def load_task(directory, row):
    """Validate a task before sealing a roster and again at evaluation time."""
    task_id = directory.name
    for name in ("market.json", "news/manifest.json", "resolution.json"):
        if file_digest(directory / name) != row[name]:
            raise ValueError(f"Frozen Polymarket input changed: {name}")
    market = json.loads((directory / "market.json").read_bytes())
    if (
        set(market)
        != {
            "market_id",
            "condition_id",
            "question",
            "rules",
            "outcomes",
            "as_of",
            "scheduled_end",
        }
        or not all(
            isinstance(market[k], str) and market[k].strip()
            for k in ("market_id", "condition_id", "question", "rules")
        )
        or task_id != "pm-" + market["market_id"]
        or not isinstance(market["outcomes"], list)
        or len(market["outcomes"]) != 2
        or set(market["outcomes"]) != {"Yes", "No"}
        or utc(market["as_of"]) >= utc(market["scheduled_end"])
    ):
        raise ValueError("Invalid public binary market brief")
    snapshot = json.loads((directory / "news/manifest.json").read_bytes())
    if set(snapshot) != {
        "start",
        "as_of",
        "documents",
        "index_sha256",
        "client_sha256",
    }:
        raise ValueError("Unexpected public news manifest fields")
    for name, key in (
        ("news.sqlite", "index_sha256"),
        ("news.py", "client_sha256"),
    ):
        if file_digest(directory / "news" / name) != snapshot[key]:
            raise ValueError(f"Frozen news input changed: {name}")
    if utc(snapshot["as_of"]) != utc(market["as_of"]):
        raise ValueError("News and prediction cutoff differ")
    with closing(
        sqlite3.connect(
            (directory / "news/news.sqlite").resolve().as_uri()
            + "?mode=ro&immutable=1",
            uri=True,
        )
    ) as db:
        start, stop = db.execute("select start,as_of from scope").fetchone()
        lower, cutoff = window(start, stop)
        count = 0
        for (stamp,) in db.execute("SELECT captured_at FROM documents"):
            captured = utc(stamp)
            if captured.date() < lower or captured > cutoff:
                raise ValueError("Article captured outside the frozen news window")
            count += 1
    if (
        cutoff != utc(market["as_of"])
        or snapshot["start"] != start
        or not count
        or count != snapshot["documents"]
    ):
        raise ValueError("Archive coverage differs from the frozen news window")
    resolution = json.loads((directory / "resolution.json").read_bytes())
    return MarketTask(
        directory,
        market,
        snapshot,
        official_winner(market, resolution),
        row["market.json"],
    )
