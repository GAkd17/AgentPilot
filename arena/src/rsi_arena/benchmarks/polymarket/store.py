"""One SQLite cache per historical window; publish only archived evidence to Pi."""

import json
import logging
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from rsi_arena.run_layout import file_digest

from . import news

PUBLIC_SCHEMA = """
CREATE TABLE IF NOT EXISTS scope (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), start TEXT NOT NULL, as_of TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    doc_id INTEGER PRIMARY KEY, url TEXT NOT NULL, captured_at TEXT NOT NULL,
    archive_url TEXT NOT NULL UNIQUE, title TEXT NOT NULL, body TEXT NOT NULL);
"""

CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS lookups (
    url TEXT, start TEXT, as_of TEXT, doc_id INTEGER NOT NULL,
    PRIMARY KEY(url,start,as_of));
CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, doc_ids TEXT NOT NULL);
"""

LOG = logging.getLogger(__name__)


def _cache_window(db):
    scope = db.execute("SELECT start, as_of FROM scope").fetchone()
    if scope is None:
        raise ValueError("news cache has no time window")
    return news.window(*scope)


def open_cache(path, start, as_of):
    lower, upper = news.window(start, as_of)
    scope = (lower.isoformat(), upper.isoformat())
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='articles'").fetchone():
            raise ValueError("a frozen news index cannot be used as a discovery cache")
        db.executescript(PUBLIC_SCHEMA + CACHE_SCHEMA)
        with db:
            db.execute("INSERT OR IGNORE INTO scope VALUES(1,?,?)", scope)
            if tuple(db.execute("SELECT start, as_of FROM scope").fetchone()) != scope:
                raise ValueError("cache belongs to a different news window")
        return db
    except BaseException:
        db.close()
        raise


def article_id(db, url, lower, upper, retrieve):
    dates = (lower.isoformat(), upper.isoformat())
    row = db.execute(
        "SELECT doc_id FROM lookups WHERE url=? AND start=? AND as_of=?", (url, *dates)
    ).fetchone()
    if row:
        return row[0]
    doc = retrieve(url, lower, upper)
    if doc is None:
        return None
    captured = news.utc(doc["captured_at"])
    if captured.date() < lower or captured > upper:
        raise ValueError("archive capture outside the requested window")
    with db:
        db.execute(
            """INSERT INTO documents(url,captured_at,archive_url,title,body)
                      VALUES(?,?,?,?,?) ON CONFLICT(archive_url) DO NOTHING""",
            (
                doc["url"],
                captured.isoformat(),
                doc["archive_url"],
                doc["title"],
                doc["body"],
            ),
        )
        (identifier,) = db.execute(
            "SELECT doc_id FROM documents WHERE archive_url=?", (doc["archive_url"],)
        ).fetchone()
        db.execute(
            "INSERT OR IGNORE INTO lookups VALUES(?,?,?,?)", (url, *dates, identifier)
        )
        return db.execute(
            "SELECT doc_id FROM lookups WHERE url=? AND start=? AND as_of=?",
            (url, *dates),
        ).fetchone()[0]


def discover(
    db,
    query,
    lower,
    upper,
    providers,
    limit,
    resolve,
    retrieve,
    source_errors=(OSError, ValueError, RuntimeError),
):
    start, cutoff = _cache_window(db)
    if lower < start or upper > cutoff or lower > upper.date():
        raise ValueError("requested dates outside the news cache window")
    found = {}
    failures = []
    for provider, candidates in providers.items():
        key = json.dumps([provider, query, lower.isoformat(), upper.isoformat(), limit])
        cached = db.execute(
            "SELECT doc_ids FROM searches WHERE key=?", (key,)
        ).fetchone()
        if cached:
            found.update(dict.fromkeys(json.loads(cached[0])))
            continue
        ids = {}
        complete = True
        try:
            for raw_url in candidates(query, lower, upper, limit):
                try:
                    identifier = article_id(
                        db, resolve(raw_url), lower, upper, retrieve
                    )
                    if identifier is not None:
                        ids[identifier] = None
                except source_errors as exc:
                    complete = False
                    LOG.warning(
                        "%s article lookup failed (%s)", provider, type(exc).__name__
                    )
        except source_errors as exc:
            complete = False
            LOG.warning("%s discovery failed (%s)", provider, type(exc).__name__)
        if complete:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO searches VALUES(?,?)",
                    (key, json.dumps(list(ids))),
                )
                ids = dict.fromkeys(
                    json.loads(
                        db.execute(
                            "SELECT doc_ids FROM searches WHERE key=?", (key,)
                        ).fetchone()[0]
                    )
                )
        else:
            failures.append(provider)
        found.update(ids)
    if failures and not found:
        raise RuntimeError(
            "incomplete news search, retry later (" + ", ".join(failures) + ")"
        )
    results = []
    for identifier in found:
        row = db.execute(
            """SELECT doc_id,url,captured_at,archive_url,title,
                            substr(body,1,240) AS snippet FROM documents WHERE doc_id=?""",
            (identifier,),
        ).fetchone()
        results.append(dict(row))
    return results


def _snapshot_rows(db, start, cutoff):
    # Recheck the cache at export. A solver can read every row of the mounted DB.
    for doc_id, url, stamp, archive_url, title, body in db.execute(
        "SELECT doc_id,url,captured_at,archive_url,title,body FROM documents ORDER BY doc_id"
    ):
        captured = news.utc(stamp)
        if captured.date() < start or captured > cutoff:
            raise ValueError("archive capture outside the news cache window")
        yield doc_id, url, captured.isoformat(), archive_url, title, body


def freeze(cache: Path, output: Path):
    if output.exists():
        raise FileExistsError(f"snapshot destination already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        bundle = Path(tmp) / "news"
        bundle.mkdir()
        snapshot = bundle / "news.sqlite"
        with (
            closing(
                sqlite3.connect(cache.resolve().as_uri() + "?mode=ro", uri=True)
            ) as src,
            closing(sqlite3.connect(snapshot)) as dst,
        ):
            src.execute("BEGIN")
            start, cutoff = _cache_window(src)
            scope = (start.isoformat(), cutoff.isoformat())
            dst.executescript(PUBLIC_SCHEMA)
            dst.execute("INSERT INTO scope VALUES(1,?,?)", scope)
            dst.executemany(
                "INSERT INTO documents VALUES(?,?,?,?,?,?)",
                _snapshot_rows(src, start, cutoff),
            )
            dst.execute("""CREATE VIRTUAL TABLE articles USING fts5(
                title,body,content='documents',content_rowid='doc_id')""")
            dst.execute("INSERT INTO articles(articles) VALUES('rebuild')")
            (count,) = dst.execute("SELECT count(*) FROM documents").fetchone()
            dst.commit()
        shutil.copyfile(news.__file__, bundle / "news.py")
        receipt = {
            "start": scope[0],
            "as_of": scope[1],
            "documents": count,
            "index_sha256": file_digest(snapshot),
            "client_sha256": file_digest(bundle / "news.py"),
        }
        (bundle / "manifest.json").write_text(json.dumps(receipt, indent=2) + "\n")
        bundle.rename(output)
    return receipt
