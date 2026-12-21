"""Select by later, private validation windows before opening any test outcomes."""

from contextlib import contextmanager
from pathlib import Path

from rsi_arena.contracts import canonical_digest
from rsi_arena.experiment import experiment_digest, read_experiment
from rsi_arena.held_out_evaluation import (
    HELD_OUT_EVALUATION_DIRECTORY,
    _json_object,
    _task_attempts,
    _write_once,
)
from rsi_arena.held_out_roster import _cells, evaluate_roster, run_held_out_roster
from rsi_arena.nomination import eligible_candidates, method_nomination
from rsi_arena.product_composition import compose_resumed_generic_run
from rsi_arena.run_layout import RunValidationError

from .production import EvaluationWindows

VALIDATION = "trading-validation"


@contextmanager
def open_run(root: Path):
    source = read_experiment(root)
    run = compose_resumed_generic_run(source, run_root=root)
    try:
        run.bind_experiment(experiment_digest(source))
        if set(run.benchmark_packages) != {"trading"}:
            raise ValueError("Expected a single trading benchmark")
        if method_nomination(run.spine) is None:
            raise ValueError("Finish development before validation")
        yield run, run.benchmark_packages["trading"]
    finally:
        run.close()


def _pick(report):
    (suite,) = report["suites"]
    scores = {}
    # Prefer the seed in a tie, then the earliest frozen version.
    for row in [suite["seed"], *suite["candidates"]]:
        (score,) = row["score_vector"]
        if score["n_conclusive"] != score["n_expected"] or score["score"] is None:
            raise RunValidationError(
                "Incomplete validation. Refusing to select on partial scores"
            )
        scores[row["candidate_id"]] = score["score"]
    return {
        "validation_digest": report["report_digest"],
        "seed": suite["seed"]["candidate_id"],
        "selected": max(scores, key=scores.get),
        "scores": scores,
    }


def select(root: Path):
    # Use a separate private evaluation directory. The normal Arena roster
    # remains unopened until the winner has been finalized.
    directory = root / VALIDATION
    with open_run(root) as (run, package):
        candidates = ["seed"] + [
            c.snapshot_digest
            for c in eligible_candidates(run.spine)
            if c.tree_sha != run.spine.gateway.root_tree_sha
        ]
        report = evaluate_roster(
            run.spine,
            directory,
            candidate_ids=candidates,
            suites={
                "validation": {
                    "trading": EvaluationWindows(package, package.release.validation)
                }
            },
        )
        choice = _pick(report)
        _write_once(directory / "winner.json", choice, "trading validation selection")
        return choice


def sealed_choice(root: Path):
    directory = root / VALIDATION
    path = directory / "winner.json"
    if not path.is_file():
        raise RunValidationError("Run trading select before opening held-out windows")
    report = _json_object(directory / "roster-report.json", "trading validation report")
    unsigned = dict(report)
    signature = unsigned.pop("report_digest", None)
    choice = _json_object(path, "trading validation winner")
    if signature != "sha256:" + canonical_digest(unsigned) or choice != _pick(report):
        raise RunValidationError("Trading validation result changed")
    return choice


def winner(root: Path):
    path = root / VALIDATION / "winner.json"
    if not path.exists():
        raise ValueError("Run select first to freeze the validation winner")
    # Replay checks the sealed roster, candidate identities and report digests.
    return select(root)


def _comparison(root, report, choice):
    """Join the two sets of trading receipts without pooling independent accounts."""
    folder = root / HELD_OUT_EVALUATION_DIRECTORY
    roster = _json_object(folder / "roster.json", "trading roster")
    if roster["roster_digest"] != report["roster_digest"]:
        raise RunValidationError("Unexpected trading roster")
    rows = {}
    for _, directory, identity in _cells(folder, roster, 0):
        cell = _json_object(directory / "report.json", "trading report")
        (benchmark,) = cell["benchmark_results"]
        policy = identity["candidate_snapshot_digest"]
        for task in benchmark["task_terminals"]:
            key = task["task_id"]
            attempts = _task_attempts(
                directory / "benchmarks/trading/task-attempts",
                selection=identity,
                benchmark_id="trading",
                task_id=key,
                index=task["sample_index"],
            )
            attempt, terminal = attempts[-1]
            if (
                not terminal
                or attempt != task["attempt"]
                or terminal["score"] != task["score"]
            ):
                raise RunValidationError("Trading receipt differs from report")
            details = terminal["provenance"]
            row = rows.setdefault(
                key,
                {
                    "task_id": key,
                    "first_fill": details["first_fill"],
                    "last_close": details["last_close"],
                },
            )
            if any(
                row[field] != details[field] for field in ("first_fill", "last_close")
            ):
                raise RunValidationError(
                    "Trading comparison has different date windows"
                )
            for role in ("seed", "selected"):
                if choice[role] == policy:
                    row[role] = details["metrics"] or {
                        "score": 0.0,
                        "error": terminal["summary"],
                    }
    for row in rows.values():
        left, right = row["seed"], row["selected"]
        row["return_delta_pp"] = (
            right["return_pct"] - left["return_pct"]
            if "return_pct" in left and "return_pct" in right
            else None
        )
    return {
        "report_digest": report["report_digest"],
        "seed": choice["seed"],
        "selected": choice["selected"],
        "windows": list(rows.values()),
    }


def test_selected(root: Path):
    selected = winner(root)
    report = run_held_out_roster(run_root=root, candidate_ids=[selected["selected"]])
    score = report["suites"][0]["candidates"][0]["score_vector"][0]
    if score["paired_coverage"] != 1:
        raise RunValidationError("Incomplete paired test. Inspect held-out receipts")
    _write_once(
        root / "trading-comparison.json",
        _comparison(root, report, selected),
        "paired trading comparison",
    )
    return report
