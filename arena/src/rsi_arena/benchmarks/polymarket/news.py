"""Pi's standalone, standard-library search/fetch client for live discovery or frozen news."""

import argparse
import json
import os
import re
import socket
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, time
from pathlib import Path


def utc(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("as-of requires a UTC offset")
    return stamp.astimezone(UTC)


def window(start, as_of, from_date=None, to_date=None):
    lower = date.fromisoformat(start)
    upper = utc(as_of)
    if from_date:
        lower = max(lower, date.fromisoformat(from_date))
    if to_date:
        day_end = datetime.combine(date.fromisoformat(to_date), time.max, UTC)
        upper = min(upper, day_end)
    if lower > upper.date():
        raise ValueError("requested dates do not intersect the task window")
    return lower, upper


def fetch(db, doc_id):
    if type(doc_id) is not int:
        raise ValueError("fetch needs an integer doc_id")
    row = db.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
    if row is None:
        raise ValueError("unknown doc_id in this news corpus")
    return dict(row)


def frozen_search(db, query, lower, upper):
    # Quote tokens as literals so natural-language punctuation is accepted by FTS5.
    terms = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
    if not terms:
        return []
    match = " OR ".join(f'"{term}"' for term in terms)
    rows = db.execute(
        """
        SELECT d.doc_id, d.title, d.url, d.captured_at, d.archive_url,
               snippet(articles,1,'','',' … ',36) AS snippet
        FROM articles JOIN documents d ON d.doc_id=articles.rowid
        WHERE articles MATCH ? AND d.captured_at BETWEEN ? AND ?
        ORDER BY bm25(articles,3,1), d.doc_id LIMIT 12
        """,
        (match, lower.isoformat(), upper.isoformat()),
    )
    return [dict(row) for row in rows]


@contextmanager
def socket_path(directory):
    # Linux limits sockaddr_un paths to 108 bytes. Arena run roots can be much longer.
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        yield f"/proc/self/fd/{fd}/news.sock"
    finally:
        os.close(fd)


def request(tools, command):
    snapshot = tools / "news.sqlite"
    if snapshot.is_file():
        with closing(
            sqlite3.connect(
                snapshot.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
            )
        ) as db:
            db.row_factory = sqlite3.Row
            if command["method"] == "fetch":
                return fetch(db, command["doc_id"])
            start, as_of = db.execute("SELECT start, as_of FROM scope").fetchone()
            lower, upper = window(
                start, as_of, command.get("from_date"), command.get("to_date")
            )
            return frozen_search(db, command["query"], lower, upper)
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn,
        socket_path(tools) as path,
    ):
        conn.connect(path)
        conn.sendall(json.dumps(command).encode() + b"\n")
        with conn.makefile("rb") as stream:
            response = json.load(stream)
    if "error" in response:
        raise ValueError(response["error"])
    return response["result"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="method", required=True)
    search = commands.add_parser("search")
    search.add_argument("query")
    search.add_argument("--from-date")
    search.add_argument("--to-date")
    commands.add_parser("fetch").add_argument("doc_id", type=int)
    try:
        result = request(Path(__file__).resolve().parent, vars(parser.parse_args(argv)))
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"news: {exc}\n")


if __name__ == "__main__":
    main()
