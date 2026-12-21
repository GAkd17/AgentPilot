"""Operator commands for historical and prospective trading evaluations."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .engine import DEFAULT_RULES, observation
from .release import Release, prepare


def inspect_news(args):
    """Run the exact solver tool on an operator-selected decision snapshot."""
    release = Release(args.release)
    if release.news is None:
        raise ValueError("Expected a Trading-News release")
    start = min(release.starts.values()) - 1
    positions = {day["date"]: i for i, day in enumerate(release.days) if i >= start}
    if args.as_of not in positions:
        raise ValueError("Choose an in-range trading close")
    bars = release.history(positions[args.as_of] + 1)
    visible = observation(bars, None, release.rules)
    visible["news"] = release.news.info(args.as_of)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        release.news.materialize(root, visible)
        command = [sys.executable, "-I", "-S", str(root / "news_tools.py"), *args.tool]
        run = subprocess.run(command, capture_output=True, text=True, check=False)
        if run.returncode:
            raise ValueError(run.stderr.strip())
        print(run.stdout, end="")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rsi-arena-trading")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser(
        "prepare", help="freeze a CSV and render an Arena experiment"
    )
    build.add_argument("--csv", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument(
        "--windows",
        nargs=3,
        metavar=("TRAIN", "VALIDATE", "TEST"),
        type=int,
        default=[4, 2, 2],
    )
    build.add_argument(
        "--folds", type=int, default=1, help="advance each fold by one test split"
    )
    build.add_argument("--lookback", type=int, default=20)
    build.add_argument("--horizon", type=int, default=20)
    build.add_argument("--check-calendar", action="store_true")
    build.add_argument(
        "--news",
        type=Path,
        nargs="+",
        default=[],
        help="Enable Trading-News using frozen news JSONL files",
    )
    build.add_argument(
        "--pi-runtime", type=Path, help="use Pi with the Open Learning Judge"
    )
    build.add_argument("--judge-model", help="Codex Judge model for the Pi experiment")
    build.add_argument(
        "--judge-base-url",
        help="Responses API base URL. Enables optimizer network access and JUDGE_API_KEY",
    )
    for field, default in DEFAULT_RULES.items():
        build.add_argument("--" + field.replace("_", "-"), type=float, default=default)
    for name, help_text in [
        ("select", "rank frozen candidates using private validation episodes"),
        ("test", "compare the validation winner and the seed on sealed test episodes"),
        ("paper", "settle pending forecasts and issue the next paired paper decisions"),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--run-root", type=Path, required=True)
        if name == "paper":
            cmd.add_argument("--csv", type=Path, required=True)
            cmd.add_argument(
                "--news",
                type=Path,
                nargs="+",
                default=[],
                help="New news snapshots for a Trading-News paper run",
            )
    summary = commands.add_parser(
        "report", help="print a Markdown table of paired test windows"
    )
    summary.add_argument("--run-root", type=Path, nargs="+", required=True)
    inspect = commands.add_parser(
        "inspect", help="inspect one frozen Trading-News snapshot"
    )
    inspect.add_argument("--release", type=Path, required=True)
    inspect.add_argument("--as-of", required=True)
    inspect.add_argument(
        "tool", nargs=argparse.REMAINDER, help="news tool and its arguments"
    )
    args = parser.parse_args(argv)
    if args.command == "inspect":
        try:
            inspect_news(args)
        except ValueError as exc:
            parser.error(str(exc))
        return
    if args.command == "report":
        from .report import render

        print(render(args.run_root))
        return
    if args.command == "prepare":
        if args.folds < 1:
            parser.error("Positive --folds required")
        result = []
        for i in range(args.folds):
            directory = (
                args.output if args.folds == 1 else args.output / f"fold-{i + 1:03d}"
            )
            release = prepare(
                args.csv,
                directory,
                windows=args.windows,
                lookback=args.lookback,
                horizon=args.horizon,
                rules={k: getattr(args, k) for k in DEFAULT_RULES},
                pi_runtime=args.pi_runtime,
                judge_model=args.judge_model,
                judge_base_url=args.judge_base_url,
                check_calendar=args.check_calendar,
                skip_last=(args.folds - 1 - i) * args.windows[-1] * args.horizon,
                news_files=args.news,
            )
            result.append(
                {
                    "release": release.digest,
                    "periods": release.periods(),
                    "experiment": str(directory / "experiment.toml"),
                    **(
                        {"news_coverage": str(directory / "news-coverage.json")}
                        if args.news
                        else {}
                    ),
                }
            )
    elif args.command == "paper":
        from .paper import advance

        result = advance(args.run_root.resolve(), args.csv, news_files=args.news)
    else:
        from .selection import select, test_selected

        result = (select if args.command == "select" else test_selected)(
            args.run_root.resolve()
        )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
