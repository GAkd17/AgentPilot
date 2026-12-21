"""Open Learning versions and final evaluation use real run-owned Git bundles."""

import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.aime.composition import FrozenAimeBenchmark
from rsi_arena.contracts import TaskRef
from rsi_arena.evaluation_gateway import GatewayRejected
from rsi_arena.experiment import (
    experiment_digest,
    load_experiment_toml,
    read_experiment,
    resolve_experiment,
    write_experiment,
)
from rsi_arena.held_out_evaluation import (
    HeldOutEvaluationError,
    assert_evaluation_resume_allowed,
)
from rsi_arena.held_out_roster import (
    run_held_out_roster,
    run_held_out_roster_for_composition,
)
from rsi_arena.nomination import (
    candidate_count,
    eligible_candidates,
    export_candidate,
    freeze_candidate,
    method_nomination,
    nominate,
    resolve_candidate,
)
from rsi_arena.open_learning import learning_completion
from rsi_arena.product_composition import (
    compose_new_generic_run,
    compose_resumed_generic_run,
)
from rsi_arena.run_layout import RunValidationError, TaskEvaluationOutcome


@pytest.fixture
def run(tmp_path):
    template = tmp_path / "template"
    template.mkdir()
    (template / "policy.py").write_text("seed")
    config = resolve_experiment(
        load_experiment_toml(Path(__file__).parents[1] / "examples/codex-aime.toml")
    )
    root = tmp_path / "run"
    run = compose_new_generic_run(config, run_root=root, workspace_source=template)
    try:
        write_experiment(root, config)
        run.bind_experiment(experiment_digest(config))
        yield run
    finally:
        run.close()


def test_archive_preserves_first_admission_and_nomination_on_resume(run, tmp_path):
    path = run.workspace / "policy.py"
    versions = []
    for name in ("one", "two", "one"):
        path.write_text(name)
        versions.append(freeze_candidate(run.spine, run.workspace))
    assert versions[0] == versions[2] != versions[1]
    assert eligible_candidates(run.spine) == tuple(versions[:2])
    assert nominate(run.spine, versions[1].candidate_id) == versions[1]
    assert not (run.layout.root / "attempts.jsonl").read_bytes()
    assert not (run.layout.root / "candidates.jsonl").read_bytes()
    root = run.control_root
    run.close()
    path.write_text("changed")
    resumed = compose_resumed_generic_run(read_experiment(root), run_root=root)
    try:
        assert (
            method_nomination(resumed.spine) == nominate(resumed.spine) == versions[1]
        )
        assert nominate(resumed.spine, versions[1].candidate_id) == versions[1]
        with pytest.raises(RunValidationError, match="already fixed"):
            nominate(resumed.spine, versions[0].candidate_id)
        with pytest.raises(RunValidationError, match="already fixed"):
            nominate(resumed.spine, candidate_workspace=resumed.workspace)
        exported = export_candidate(
            resumed.spine, versions[1].candidate_id, tmp_path / "export"
        )
        assert (exported / "policy.py").read_text() == "two"
        with pytest.raises(FileExistsError):
            export_candidate(resumed.spine, "seed", exported)
    finally:
        resumed.close()


def test_nomination_checks_workspace_and_artifact_integrity(run, tmp_path):
    with pytest.raises(RunValidationError, match="unknown"):
        nominate(run.spine, "git-tree-sha1:" + "f" * 40)
    with pytest.raises(RunValidationError, match="escaped"):
        nominate(run.spine, candidate_workspace=tmp_path / "template")
    (run.workspace / "policy.py").write_bytes(b"binary\0data")
    with pytest.raises(GatewayRejected):
        nominate(run.spine)
    assert method_nomination(run.spine) is None and not eligible_candidates(run.spine)
    (run.workspace / "policy.py").write_text("winner")
    (run.workspace / ".rsi-arena").mkdir(exist_ok=True)
    (run.workspace / ".rsi-arena/method.txt").write_text("method-only")
    frozen = nominate(run.spine)
    exported = export_candidate(run.spine, frozen.candidate_id, tmp_path / "export")
    assert not (exported / ".rsi-arena").exists()
    run.layout.resolve_store_ref(frozen.store_ref).write_bytes(b"corrupted")
    with pytest.raises(RunValidationError, match="digest mismatch"):
        method_nomination(run.spine)


@pytest.fixture
def calls(monkeypatch):
    calls = Counter()
    scores = {"private-a": (0, 1), "private-b": (None, 0), "private-c": (1, None)}

    class Adapter:
        def evaluate_task(self, candidate, task):
            policy = (candidate.checkout_path / "policy.py").read_text()
            calls[policy, task.task_id] += 1
            if (
                policy == "winner"
                and task.task_id == "private-b"
                and calls[policy, task.task_id] == 1
            ):
                raise KeyboardInterrupt
            score = scores[task.task_id][policy == "winner"]
            return TaskEvaluationOutcome(
                outcome="measured" if score is not None else "inconclusive",
                score=score,
            )

    def adapter(self, *, gateway, layout):
        return Adapter(), tuple(TaskRef(t, benchmark_id="aime") for t in scores)

    monkeypatch.setattr(
        FrozenAimeBenchmark,
        "held_out_task_ids_for_evaluator",
        lambda self: tuple(scores),
    )
    monkeypatch.setattr(FrozenAimeBenchmark, "held_out_evaluation_adapter", adapter)
    return calls


def test_final_evaluation_replays_receipts_and_pairs_only_common_scores(run, calls):
    root = run.control_root
    with pytest.raises(HeldOutEvaluationError, match="not nominated"):
        run_held_out_roster_for_composition(run)
    (run.workspace / "policy.py").write_text("winner")
    winner = nominate(run.spine)
    (run.workspace / "policy.py").write_text("changed")
    run.close()
    with pytest.raises(RunValidationError, match="already fixed"):
        run_held_out_roster(root, candidate_ids=["seed"])
    with pytest.raises(KeyboardInterrupt):
        run_held_out_roster(root)
    with pytest.raises(RunValidationError, match="cannot resume"):
        assert_evaluation_resume_allowed(root)
    assert sum(calls.values()) == 5
    report = run_held_out_roster(root)
    assert run_held_out_roster(root) == report
    assert "private-" not in json.dumps(report)
    assert sum(calls.values()) == 7
    assert calls["winner", "private-b"] == 2
    (candidate,) = report["suites"][0]["candidates"]
    assert candidate["candidate_id"] == winner.candidate_id
    (score,) = candidate["score_vector"]
    assert score["n_paired"] == 1 and score["paired_coverage"] == 1 / 3
    assert score["paired_gain"] == 1
    assert score["paired_seed_score"] == 0
    assert score["paired_candidate_score"] == 1
    assert score["score"] == 0.5
    terminal = next((root / "held-out-evaluation").rglob("*-terminal.json"))
    receipt = terminal.read_bytes()
    terminal.write_text(
        json.dumps({**json.loads(receipt), "provenance": {"changed": True}})
    )
    with pytest.raises(RunValidationError, match="benchmark report changed"):
        run_held_out_roster(root)
    terminal.write_bytes(receipt)
    (root / "held-out-evaluation/roster-report.json").write_text("{}")
    with pytest.raises(RunValidationError, match="changed"):
        run_held_out_roster(root)
    assert sum(calls.values()) == 7


def test_completed_run_rejects_rebinding_to_another_valid_version(run):
    from dataclasses import asdict

    other = freeze_candidate(run.spine, run.workspace)
    (run.workspace / "policy.py").write_text("winner")
    winner = nominate(run.spine)
    decision = learning_completion(
        "judge_finish", selected_checkpoint=winner.snapshot_digest
    )
    (run.layout.root / "results/learning-completion.json").write_text(
        json.dumps(decision)
    )
    assert method_nomination(run.spine) == winner
    path = run.layout.root / "candidates/nomination.json"
    path.write_text(json.dumps(asdict(other)))
    with pytest.raises(RunValidationError, match="disagrees"):
        run_held_out_roster_for_composition(run)
    path.unlink()
    with pytest.raises(RunValidationError, match="missing its nomination"):
        nominate(run.spine, "seed")


def test_nominated_seed_evaluated_once(run, calls):
    seed = resolve_candidate(run.spine, "seed")
    assert seed.tree_sha == run.spine.gateway.root_tree_sha
    assert candidate_count(run.spine) == 0
    assert nominate(run.spine, "seed") == seed
    assert candidate_count(run.spine) == 1
    report = run_held_out_roster_for_composition(run)
    assert sum(calls.values()) == 3
    row = report["suites"][0]["candidates"][0]["score_vector"][0]
    assert row["n_paired"] == 2 and row["paired_gain"] == 0


def test_held_out_rejects_development_overlap(run, calls, monkeypatch):
    nominate(run.spine, "seed")
    task = run.spine.recorder.benchmark_task_ids["aime"][0]
    monkeypatch.setattr(
        FrozenAimeBenchmark, "held_out_task_ids_for_evaluator", lambda self: (task,)
    )
    with pytest.raises(RunValidationError, match="overlaps"):
        run_held_out_roster_for_composition(run)
    assert not calls
    assert not (run.control_root / "held-out-evaluation/roster.json").exists()


def test_trading_freezes_validation_winner_before_test_and_keeps_method_choice(
    run, monkeypatch
):
    from rsi_arena.benchmarks.trading import selection
    from rsi_arena.benchmarks.trading.production import (
        EvaluationWindows,
        FrozenTrading,
        TradingTasks,
    )

    root = run.control_root
    calls = Counter()
    versions = {}
    for policy in ("first", "tie", "nominated"):
        (run.workspace / "policy.py").write_text(policy)
        versions[policy] = freeze_candidate(run.spine, run.workspace)
    nominate(run.spine, versions["nominated"].candidate_id)

    class Trading(EvaluationWindows):
        validate_held_out_selection = FrozenTrading.validate_held_out_selection

        def __init__(self):
            self.plan = SimpleNamespace(freeze_id="trading-validation-test")
            self.release = SimpleNamespace(validation=("validation-window",))
            self.resolved_identity = {"variant": "test"}
            self.control_root = root
            super().__init__(self, ("test-window",))

    def score(self, candidate, task):
        policy = (candidate.checkout_path / "policy.py").read_text()
        calls[task.task_id, policy] += 1
        result = {"first": 1, "tie": 1, "nominated": 0.5, "seed": 0}[policy]
        return TaskEvaluationOutcome(
            outcome="measured",
            score=result,
            provenance={
                "first_fill": "2026-11-16",
                "last_close": "2026-11-17",
                "metrics": {"return_pct": result * 5},
            },
        )

    package = Trading()
    composition = SimpleNamespace(
        spine=run.spine, control_root=root, benchmark_packages={"trading": package}
    )

    @contextmanager
    def open_run(path):
        assert path == root
        yield composition, package

    def run_roster(*, run_root, candidate_ids):
        assert run_root == root
        return run_held_out_roster_for_composition(
            composition, candidate_ids=candidate_ids
        )

    monkeypatch.setattr(TradingTasks, "evaluate_task", score)
    monkeypatch.setattr(selection, "open_run", open_run)
    monkeypatch.setattr(selection, "run_held_out_roster", run_roster)
    with pytest.raises(RunValidationError, match="select before"):
        run_held_out_roster_for_composition(composition)
    choice = selection.select(root)
    assert choice["selected"] == versions["first"].candidate_id
    assert sum(calls.values()) == 4
    with pytest.raises(RunValidationError, match="winner"):
        run_held_out_roster_for_composition(composition)
    report = selection.test_selected(root)
    assert report == selection.test_selected(root)
    assert method_nomination(run.spine) == versions["nominated"]
    assert calls["test-window", "seed"] == calls["test-window", "first"] == 1
    assert sum(calls.values()) == 6
    result = json.loads((root / "trading-comparison.json").read_bytes())
    assert result["windows"][0]["return_delta_pp"] == 5
    (root / "trading-validation/winner.json").write_text("{}")
    with pytest.raises(RunValidationError, match="changed"):
        selection.sealed_choice(root)


def test_attempt_candidate_still_round_trips_through_the_campaign_recorder(run):
    from rsi_arena.manifests import SampleSlot

    recorder = run.spine.recorder
    task = recorder.benchmark_task_ids["aime"][0]
    recorder.start_attempt(
        "old-flow", kind="single", benchmark_slots={"aime": (SampleSlot(0, task),)}
    )
    recorder.transition_attempt("old-flow", "enter")
    gateway = run.spine.gateway
    candidate = gateway.materialize(run.workspace)
    try:
        record = recorder.freeze_git_candidate(
            candidate.checkout_path,
            gateway_commit_sha=candidate.commit_sha,
            tree_sha=candidate.tree_sha,
            gateway_root_commit_sha=candidate.root_commit_sha,
            native_candidate_id="attempt-version",
            role="candidate",
            attempt_id="old-flow",
        )
    finally:
        gateway.release(candidate)
    root = run.control_root
    run.close()
    resumed = compose_resumed_generic_run(read_experiment(root), run_root=root)
    try:
        assert resumed.spine.recorder.candidate_by_id(record.candidate_id) == record
        assert not eligible_candidates(resumed.spine)
    finally:
        resumed.close()
