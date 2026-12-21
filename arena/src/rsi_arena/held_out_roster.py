"""Freeze all final comparisons before opening the first held-out task."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from .contracts import canonical_digest
from .experiment import experiment_digest, read_experiment
from .held_out_evaluation import (
    HELD_OUT_EVALUATION_DIRECTORY,
    HeldOutBenchmarkPackage,
    HeldOutEvaluationError,
    _authorization_payload,
    _campaign_report,
    _evaluation_snapshot,
    _held_out_lock,
    _json_object,
    _report,
    _task_attempts,
    _write_once,
    evaluate_frozen_selection,
)
from .nomination import method_nomination, resolve_candidate
from .run_layout import RunValidationError, _segment


def _roster(archive, requested, suites):
    if archive.recorder.has_incomplete_campaign_evaluations:
        raise HeldOutEvaluationError("attempt evaluation is still in progress")
    nominated = method_nomination(archive)
    if nominated is None:
        raise HeldOutEvaluationError("method has not nominated a final candidate")
    candidates = [nominated]
    if requested is not None:
        if (
            not isinstance(requested, Sequence)
            or isinstance(requested, (str, bytes))
            or not requested
            or any(not isinstance(value, str) or not value for value in requested)
        ):
            raise ValueError("candidate_ids must be a nonempty list of IDs")
        candidates = [resolve_candidate(archive, value) for value in requested]
        if len({candidate.tree_sha for candidate in candidates}) != len(candidates):
            raise ValueError("candidate_ids select the same frozen tree twice")

    def snapshot(candidate):
        return {
            "candidate_id": candidate.candidate_id,
            "snapshot_digest": candidate.snapshot_digest,
            **_evaluation_snapshot(archive, candidate),
        }

    frozen_suites = []
    for name, packages in suites.items():
        if not isinstance(name, str) or not name or not packages:
            raise ValueError("each held-out suite needs a name and benchmarks")
        benchmarks = []
        for key, package in packages.items():
            _segment(key, "benchmark")
            if key != package.benchmark_id:
                raise ValueError("held-out package has a different benchmark ID")
            validate = getattr(package, "validate_held_out_selection", None)
            if validate is not None:
                validate(tuple(c.snapshot_digest for c in candidates))
            elif name == "held-out" and candidates != [nominated]:
                raise RunValidationError("final nomination is already fixed")
            tasks = package.held_out_task_ids_for_evaluator()
            if not tasks:
                raise HeldOutEvaluationError(
                    f"benchmark {key!r} has no held-out occurrences"
                )
            development_ids = archive.recorder.benchmark_task_ids.get(key)
            if development_ids is not None:
                membership = getattr(
                    package, "private_held_out_ids_for_evaluator", None
                )
                private_ids = membership() if membership is not None else tasks
                if set(development_ids).intersection(private_ids):
                    raise RunValidationError(
                        f"held-out suite overlaps the source development pool for {key!r}"
                    )
            benchmarks.append(
                {
                    "benchmark_id": key,
                    "freeze_id": package.plan.freeze_id,
                    "package_digest": "sha256:"
                    + canonical_digest(dict(package.resolved_identity)),
                    "task_ids": list(tasks),
                }
            )
        frozen_suites.append({"name": name, "benchmarks": benchmarks})
    if not frozen_suites:
        raise ValueError("held-out evaluation requires at least one suite")
    payload = {
        "schema": "rsi-arena-held-out-roster",
        "source_run_id": archive.layout.run_id,
        "campaign_id": archive.layout.campaign,
        "nomination": nominated.snapshot_digest,
        "seed": snapshot(resolve_candidate(archive, "seed")),
        "candidates": [snapshot(candidate) for candidate in candidates],
        "suites": frozen_suites,
    }
    return {**payload, "roster_digest": "sha256:" + canonical_digest(payload)}


def _cells(root, roster, suite_index):
    # Seed is a shared control for this suite. A nomination of the seed also
    # reuses its physical report and token receipts.
    trees = {}
    for snapshot in [roster["seed"], *roster["candidates"]]:
        trees.setdefault(snapshot["tree_sha"], snapshot)
    for index, (tree, snapshot) in enumerate(trees.items()):
        selection = {
            "roster_digest": roster["roster_digest"],
            "suite": roster["suites"][suite_index]["name"],
            "candidate_id": snapshot["candidate_id"],
            "attempt_id": None,
            "candidate_snapshot_digest": snapshot["snapshot_digest"],
            "evaluation_snapshot_ref": snapshot["ref"],
            "evaluation_snapshot_tree_sha": tree,
            "evaluation_snapshot_pinned_ref": snapshot["pinned_ref"],
            "aggregate_policy": None,
        }
        selection["selection_digest"] = "sha256:" + canonical_digest(selection)
        yield tree, root / "suites" / str(suite_index) / str(index), selection


def _paired(seed, candidate):
    pairs = []
    for left, right in zip(
        seed["task_terminals"], candidate["task_terminals"], strict=True
    ):
        if (left["sample_index"], left["task_id"]) != (
            right["sample_index"],
            right["task_id"],
        ):
            raise RunValidationError(
                "held-out comparison has different task occurrences"
            )
        if left["outcome"] == right["outcome"] == "measured":
            pairs.append((left["score"], right["score"]))
    size = len(pairs)
    return {
        "n_paired": size,
        "paired_coverage": size / seed["n_expected"],
        "paired_seed_score": sum(left for left, _ in pairs) / size if size else None,
        "paired_candidate_score": (
            sum(right for _, right in pairs) / size if size else None
        ),
        "paired_gain": (
            sum(right - left for left, right in pairs) / size if size else None
        ),
    }


def _suite_summary(roster, suite, reports):
    seed = reports[roster["seed"]["tree_sha"]]
    candidates = []
    for candidate in roster["candidates"]:
        report = reports[candidate["tree_sha"]]
        scores = [
            {**score, **_paired(left, right)}
            for score, left, right in zip(
                report["score_vector"],
                seed["benchmark_results"],
                report["benchmark_results"],
                strict=True,
            )
        ]
        candidates.append(
            {"candidate_id": candidate["candidate_id"], "score_vector": scores}
        )
    return {
        "name": suite["name"],
        "seed": {
            "candidate_id": roster["seed"]["candidate_id"],
            "score_vector": seed["score_vector"],
        },
        "candidates": candidates,
    }


def _summary(roster, suites):
    payload = {
        "schema": "rsi-arena-held-out-roster-report",
        "roster_digest": roster["roster_digest"],
        "suites": suites,
    }
    return {**payload, "report_digest": "sha256:" + canonical_digest(payload)}


def _read_cell_report(directory, selection, benchmarks):
    """Reconstruct a finished report from the bound task receipts without reruns."""
    children = []
    for benchmark in benchmarks:
        benchmark_id, tasks = benchmark["benchmark_id"], benchmark["task_ids"]
        root = directory / "benchmarks" / benchmark_id
        expected = _authorization_payload(
            selection, benchmark["freeze_id"], benchmark_id, tasks
        )
        if (
            _json_object(root / "authorization.json", "held-out authorization")
            != expected
        ):
            raise RunValidationError("held-out task authorization changed")
        outcomes = []
        for index, task in enumerate(tasks):
            attempts = _task_attempts(
                root / "task-attempts",
                selection=selection,
                benchmark_id=benchmark_id,
                task_id=task,
                index=index,
            )
            if len(attempts) != 1 or attempts[0][1] is None:
                raise RunValidationError("held-out report has no unique task receipt")
            outcomes.append(attempts[0][1])
        child = _report(selection, benchmark_id, outcomes)
        if _json_object(root / "report.json", "benchmark report") != child:
            raise RunValidationError("held-out benchmark report changed")
        children.append(child)
    report = _campaign_report(selection, children)
    if _json_object(directory / "report.json", "candidate report") != report:
        raise RunValidationError("held-out candidate report changed")
    return report


def evaluate_roster(
    archive,
    root: Path,
    *,
    candidate_ids: Sequence[str] | None,
    suites: Mapping[str, Mapping[str, HeldOutBenchmarkPackage]],
) -> Mapping[str, object]:
    """Freeze the suite and all versions before evaluating the first task."""
    with _held_out_lock(root):
        if (root / "selection.json").exists():
            raise RunValidationError("held-out selection already frozen")
        roster = _roster(archive, candidate_ids, suites)
        _write_once(root / "roster.json", roster, "frozen held-out roster")
        summaries = []
        report_path = root / "roster-report.json"
        for index, suite in enumerate(roster["suites"]):
            packages = suites[suite["name"]]
            task_ids = {
                entry["benchmark_id"]: entry["task_ids"]
                for entry in suite["benchmarks"]
            }
            reports = {}
            for tree, directory, selection in _cells(root, roster, index):
                if report_path.exists() or (directory / "report.json").exists():
                    report = _read_cell_report(
                        directory, selection, suite["benchmarks"]
                    )
                else:
                    report = evaluate_frozen_selection(
                        archive, directory, selection, packages, task_ids
                    )
                reports[tree] = report
            summaries.append(_suite_summary(roster, suite, reports))
        report = _summary(roster, summaries)
        _write_once(report_path, report, "held-out roster report")
        return report


def run_held_out_roster_for_composition(
    composition: object, *, candidate_ids: Sequence[str] | None = None
) -> Mapping[str, object]:
    return evaluate_roster(
        composition.spine,
        Path(composition.control_root) / HELD_OUT_EVALUATION_DIRECTORY,
        candidate_ids=candidate_ids,
        suites={"held-out": composition.benchmark_packages},
    )


def run_held_out_roster(
    run_root: Path, *, candidate_ids: Sequence[str] | None = None
) -> Mapping[str, object]:
    """Operator entrypoint for comparing the selected candidate with the seed."""
    from .product_composition import compose_resumed_generic_run

    resolved = read_experiment(run_root)
    composition = compose_resumed_generic_run(resolved, run_root=run_root)
    try:
        composition.bind_experiment(experiment_digest(resolved))
        return run_held_out_roster_for_composition(
            composition, candidate_ids=candidate_ids
        )
    finally:
        composition.close()
