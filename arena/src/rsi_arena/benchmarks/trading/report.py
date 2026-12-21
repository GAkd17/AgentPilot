"""Human-readable comparison of disjoint held-out windows across folds."""

from __future__ import annotations

import json
from statistics import fmean

from rsi_arena.contracts import canonical_digest
from rsi_arena.held_out_evaluation import HELD_OUT_EVALUATION_DIRECTORY
from rsi_arena.run_layout import RunValidationError

from .selection import _comparison, sealed_choice


def _verified(root):
    record = root / HELD_OUT_EVALUATION_DIRECTORY / "roster-report.json"
    report = json.loads(record.read_bytes())
    unsigned = dict(report)
    if unsigned.pop("report_digest") != "sha256:" + canonical_digest(unsigned):
        raise RunValidationError("Changed held-out report")
    comparison = json.loads((root / "trading-comparison.json").read_bytes())
    if comparison != _comparison(root, report, sealed_choice(root)):
        raise RunValidationError("Changed trading comparison")
    return comparison


def _table(comparisons):
    rows = []
    seeds = set()
    seed_wins = 0
    for fold, comparison in enumerate(comparisons, 1):
        seeds.add(comparison["seed"])
        if comparison["selected"] == comparison["seed"]:
            seed_wins += len(comparison["windows"])
        for row in comparison["windows"]:
            if rows and row["first_fill"] <= rows[-1][1]["last_close"]:
                raise ValueError(
                    "Supply non-overlapping test folds in chronological order"
                )
            rows.append((fold, row))
    if not rows or len(seeds) != 1:
        raise ValueError("Supply nonempty comparisons with the same seed")
    scores = [
        fmean(row[key]["score"] for _, row in rows) for key in ("seed", "selected")
    ]
    deltas = [
        row["return_delta_pp"] for _, row in rows if row["return_delta_pp"] is not None
    ]
    lines = [
        "# Trading benchmark",
        "",
        (
            f"{len(rows)} non-overlapping test windows. Mean Arena score "
            f"{scores[0]:.4f} for the seed and {scores[1]:.4f} for the validation winners."
        ),
        "",
        (
            "Each window starts with fresh capital. Net returns include fees and slippage. "
            "Differences are in percentage points. Costs are in account currency."
        ),
        "",
    ]
    if seed_wins:
        lines.extend(
            [
                (
                    f"The seed won validation for {seed_wins} of the {len(rows)} test windows. "
                    "In those windows both columns use the same evaluation. "
                    "Unselected edits have no test result."
                ),
                "",
            ]
        )
    if len(deltas) == len(rows):
        lines.extend(
            [
                (
                    f"Mean net return difference per window {fmean(deltas):+.3f} pp. "
                    f"The winner beat the seed in {sum(v > 0 for v in deltas)} windows, "
                    f"tied in {deltas.count(0)} and trailed in {sum(v < 0 for v in deltas)}."
                ),
                "",
            ]
        )
    else:
        lines.extend(["Some windows have no return data.", ""])
    if all(
        "skipped_decisions" in row[key] and "normalized_decisions" in row[key]
        for _, row in rows
        for key in ("seed", "selected")
    ):

        def counts(key):
            normalized = sum(row[key]["normalized_decisions"] for _, row in rows)
            skipped = sum(row[key]["skipped_decisions"] for _, row in rows)
            return f"{normalized} normalized and {skipped} skipped"

        lines.extend(
            [
                (
                    f"Order counts were {counts('seed')} for the seed and "
                    f"{counts('selected')} for the validation winners. "
                    "Skipped orders preserve cash and shares through the close."
                ),
                "",
            ]
        )
    lines.extend(
        [
            "| Fold | First open | Last close | Buy and hold | Seed | Winner | Difference | Max drawdown (seed / winner) | Cost (seed / winner) |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for fold, row in rows:
        left, right = row["seed"], row["selected"]
        period = f"| {fold} | {row['first_fill']} | {row['last_close']} |"
        if row["return_delta_pp"] is None:
            lines.append(period + " — | — | — | invalid | — | — |")
            continue
        lines.append(
            period
            + f" {left['benchmark_return_pct']:.2f}% | {left['return_pct']:.2f}% | "
            f"{right['return_pct']:.2f}% | {row['return_delta_pp']:+.2f} pp | "
            f"{left['max_drawdown_pct']:.2f}% / {right['max_drawdown_pct']:.2f}% | "
            f"{left['total_cost']:.2f} / {right['total_cost']:.2f} |"
        )
    return "\n".join(lines)


def render(roots):
    return _table(_verified(root) for root in roots)
