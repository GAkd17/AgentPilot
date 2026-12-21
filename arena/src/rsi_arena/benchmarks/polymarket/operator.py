"""Host commands for Polymarket news discovery and portable snapshot export."""

import json
import logging
import os
import shutil
import socketserver
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from . import news


def add_commands(commands):
    parser = commands.add_parser(
        "polymarket-news", help="serve and freeze historical news for Pi"
    )
    actions = parser.add_subparsers(dest="action", required=True)
    serve = actions.add_parser("serve", help="serve a task-scoped search/fetch socket")
    serve.add_argument("--cache", required=True, type=Path)
    serve.add_argument(
        "--tools", required=True, type=Path, help="mount this directory read-only in Pi"
    )
    serve.add_argument("--start", required=True, metavar="YYYY-MM-DD")
    serve.add_argument(
        "--as-of", required=True, help="ISO 8601 prediction time with offset"
    )
    serve.add_argument(
        "--limit", type=int, default=10, help="candidates per provider per search"
    )
    serve.add_argument("--mc-collection", action="append", type=int, default=[])
    export = actions.add_parser(
        "freeze", help="publish a standalone offline search/fetch directory"
    )
    export.add_argument("--cache", required=True, type=Path)
    export.add_argument("--output", required=True, type=Path)


@contextmanager
def endpoint(directory, dispatch):
    import fcntl

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (directory / "news.sqlite").exists():
        raise ValueError("--tools points to a frozen snapshot")

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                line = self.rfile.readline(65537)
                if not line.endswith(b"\n") or len(line) > 65536:
                    raise ValueError("invalid news request")
                response = {"result": dispatch(json.loads(line))}
            except (ValueError, RuntimeError, TypeError, KeyError) as exc:
                response = {"error": str(exc)}
            except Exception:
                logging.getLogger(__name__).exception("news request failed")
                response = {"error": "news service unavailable"}
            try:
                self.wfile.write(json.dumps(response).encode() + b"\n")
            except BrokenPipeError:
                pass

    with (directory / ".server.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        socket = directory / "news.sock"
        if socket.is_socket():
            socket.unlink()  # A previous process exited without removing its socket.
        shutil.copyfile(news.__file__, directory / "news.py")
        with (
            news.socket_path(directory) as address,
            socketserver.UnixStreamServer(address, Handler) as server,
        ):
            try:
                yield server
            finally:
                socket.unlink(missing_ok=True)


def serve(args):
    try:
        from . import providers
    except ModuleNotFoundError as exc:
        raise ValueError(
            "install the Polymarket news host requirements before running serve"
        ) from exc
    from .store import discover, open_cache

    start, cutoff = news.window(args.start, args.as_of)
    if not 1 <= args.limit <= 100:
        raise ValueError(
            "--limit must be between 1 and 100 for a date-bounded GNews request"
        )
    if args.cache.resolve().is_relative_to(args.tools.resolve()):
        raise ValueError("keep the operator cache outside Pi's mounted tools directory")
    sources = {"gnews": providers.gnews_candidates}
    key = os.getenv("MC_API_KEY")
    collections = sorted(set(args.mc_collection))
    if key:
        name = "mediacloud:" + ",".join(map(str, collections))
        sources[name] = providers.mediacloud_candidates(key, collections)
    elif collections:
        raise ValueError("--mc-collection requires MC_API_KEY")
    with (
        closing(open_cache(args.cache, start.isoformat(), cutoff.isoformat())) as db,
        providers.archive_client() as archive,
    ):

        def dispatch(request):
            if request["method"] == "fetch":
                return news.fetch(db, request["doc_id"])
            if request["method"] != "search":
                raise ValueError("unknown news method")
            query = request["query"]
            if not isinstance(query, str) or not query.strip():
                raise ValueError("expected a non-empty search query")
            lower, upper = news.window(
                start.isoformat(),
                cutoff.isoformat(),
                request.get("from_date"),
                request.get("to_date"),
            )
            return discover(
                db,
                query.strip(),
                lower,
                upper,
                sources,
                args.limit,
                providers.publisher_url,
                lambda url, lo, hi: providers.archived_article(archive, url, lo, hi),
                providers.SOURCE_ERRORS,
            )

        with endpoint(args.tools, dispatch) as server:
            print(
                json.dumps(
                    {
                        "ready": True,
                        "tools": str(args.tools.resolve()),
                        "as_of": cutoff.isoformat(),
                        "providers": list(sources),
                    }
                ),
                flush=True,
            )
            server.serve_forever()


def run(args):
    if args.action == "freeze":
        from .store import freeze

        try:
            receipt = freeze(args.cache, args.output)
        except sqlite3.Error as exc:
            raise ValueError(f"could not freeze news cache: {exc}") from exc
        print(json.dumps(receipt))
    else:
        serve(args)
    return 0
