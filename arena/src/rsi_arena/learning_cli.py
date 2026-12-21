"""Run-scoped CLI installed only for an Open Learning optimizer."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .client import ArenaClient, ArenaClientError, ArenaRequestError, ArenaResult


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rsi-arena")
    commands = parser.add_subparsers(dest="command", required=True)

    context = commands.add_parser("context", help="show the learning session")

    run = commands.add_parser("run", help="run the solver on one training task")
    run.add_argument("benchmark_id", metavar="BENCHMARK")
    run.add_argument("task_id", metavar="TASK_ID")
    run.add_argument(
        "--request-key", required=True, metavar="KEY", help="reuse this key on retry"
    )

    feedback = commands.add_parser("feedback", help="read a training run's feedback")
    feedback.add_argument("benchmark_id", metavar="BENCHMARK")
    feedback.add_argument("run_id", metavar="RUN_ID")

    finish = commands.add_parser("finish", help="end learning and select a solver")
    finish.add_argument("checkpoint", nargs="?", help="defaults to the working tree")

    for command in (context, run, feedback, finish):
        command.add_argument("--json", action="store_true", help="emit compact JSON")
    return parser


def _dispatch(args: argparse.Namespace) -> ArenaResult:
    client = ArenaClient.from_environment()
    if args.command == "context":
        return client.context()
    if args.command == "run":
        return client.run_learning_task(
            args.benchmark_id, args.task_id, request_key=args.request_key
        )
    if args.command == "feedback":
        return client.learning_feedback(args.benchmark_id, args.run_id)
    if args.command == "finish":
        return client.finish_learning(args.checkpoint)
    raise ValueError("unsupported command")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        payload = _dispatch(args).as_dict()
        code = 0
    except ArenaRequestError as exc:
        payload = {
            "status": exc.status,
            "error": {"kind": exc.kind, "summary": exc.summary},
        }
        code = 2
    except (ArenaClientError, ValueError) as exc:
        payload = {
            "status": "ERROR",
            "error": {"kind": "client_error", "summary": str(exc)},
        }
        code = 2
    print(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":") if args.json else None,
            indent=None if args.json else 2,
            ensure_ascii=False,
        )
    )
    return code
