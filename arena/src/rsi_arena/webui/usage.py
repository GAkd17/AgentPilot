"""Read token counts from an existing Arena run without changing it."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rsi_arena.projection import ArenaProjectionError, open_run_replay


def _token_summary(rows: list[Mapping[str, object]]) -> dict[str, int | None]:
    """Sum each recorded field independently."""

    def count(row: Mapping[str, object], field: str) -> int | None:
        value = row.get(field)
        if field == "cache_read_tokens" and value is None:
            value = row.get("cache_tokens")
        return value if type(value) is int and value >= 0 else None

    def subtotal(field: str) -> int | None:
        known = [n for row in rows if (n := count(row, field)) is not None]
        return sum(known) if known else None

    inputs = subtotal("input_tokens")
    outputs = subtotal("output_tokens")
    # Cache and reasoning fields never contribute twice to the total.
    known = [n for n in (inputs, outputs) if n is not None]
    observed = sum(known) if known else None
    partial = sum(
        count(row, "input_tokens") is None
        or count(row, "output_tokens") is None
        or row.get("token_status") in ("missing", "unverified")
        or row.get("input_token_status") in ("missing", "unverified")
        or row.get("output_token_status") in ("missing", "unverified")
        or row.get("usage_scope") == "observed_lower_bound"
        or row.get("provider_call_status") == "in_flight"
        for row in rows
    )
    return {
        "records": len(rows),
        "partial_records": partial,
        "observed_input_tokens": inputs,
        "observed_output_tokens": outputs,
        "observed_cache_read_tokens": subtotal("cache_read_tokens"),
        "observed_cache_write_tokens": subtotal("cache_write_tokens"),
        "observed_thinking_tokens": subtotal("thinking_tokens"),
        "observed_total_tokens": observed,
        "total_tokens": None if partial else observed,
    }


def token_usage_report(control_root: str | Path) -> dict[str, Any]:
    """Summarize recorded tokens without reopening the run for writing."""
    replay, _, _ = open_run_replay(control_root)
    groups: dict[str, list[Mapping[str, object]]] = {
        "optimizer": [],
        "harness": [],
        "judge": [],
    }
    for row in replay.usage:
        # These are cost-only entries covering the same message records.
        if row.get("usage_scope") in (
            "session_cumulative_cost_delta_leaf",
            "session_cumulative_cost_observation",
        ):
            continue
        # Native coding sessions may use solver-agent for search as well.
        if row.get("spend_kind") == "search":
            groups["optimizer"].append(row)
        elif row.get("role") == "verifier/judge":
            groups["judge"].append(row)
        else:
            groups["harness"].append(row)
    return {
        "run_id": replay.layout.run_id,
        "total": _token_summary([row for rows in groups.values() for row in rows]),
        "by_role": {role: _token_summary(rows) for role, rows in groups.items()},
    }


def _print_table(report: Mapping[str, Any]) -> None:
    print(f"Run {report['run_id']} · observed tokens")
    print(f"{'Role':<12}{'Input':>14}{'Output':>14}{'Total':>14}{'Partial/records':>18}")
    for group, stats in [*report["by_role"].items(), ("total", report["total"])]:
        counts = (stats[f"observed_{key}_tokens"] for key in ("input", "output", "total"))
        values = "".join(f"{n:>14,}" if n is not None else f"{'-':>14}" for n in counts)
        coverage = f"{stats['partial_records']}/{stats['records']}"
        print(f"{group:<12}{values}{coverage:>18}")
    if not report["total"]["records"]:
        print("No token records found. Usage is unknown.")
    elif report["total"]["partial_records"]:
        print("Some records are incomplete. Totals show observed tokens only.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--json", action="store_true", help="include cache and thinking subtotals")
    args = parser.parse_args(argv)
    try:
        report = token_usage_report(args.run_root)
    except ArenaProjectionError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report))
    else:
        _print_table(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
