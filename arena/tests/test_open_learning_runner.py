"""Durable solver receipts, bounded feedback and immutable final selection."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from rsi_arena.cli import main
from rsi_arena.client import ArenaClient, ArenaRequestError
from rsi_arena.development import DevelopmentArtifact, DevelopmentExecution
from rsi_arena.experiment import (
    ExperimentDocumentError,
    experiment_digest,
    load_experiment_toml,
    read_experiment,
    resolve_experiment,
    write_experiment,
)
from rsi_arena.nomination import method_nomination
from rsi_arena.open_learning_runner import stop_open_learning
from rsi_arena.product_composition import (
    compose_new_generic_run,
    compose_resumed_generic_run,
)


@pytest.fixture
def source():
    experiment = load_experiment_toml(
        Path(__file__).parents[1] / "examples/codex-aime.toml"
    )
    experiment["baseline"]["config"] = {"profile": "open_learning"}
    experiment["arena"].update(candidate_cap=1, rollout_cap=1, token_cap=8)
    return experiment


@pytest.fixture
def run(tmp_path, source):
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "policy.py").write_text("first")
    config = resolve_experiment(source)
    root = tmp_path / "run"
    with closing(
        compose_new_generic_run(config, run_root=root, workspace_source=seed)
    ) as composition:
        write_experiment(root, config)
        composition.bind_experiment(experiment_digest(config))
        yield composition


def _client(run):
    return ArenaClient.from_service(
        run.arena_runner, client_state_dir=run.control_root / "test-client"
    )


def _execution(task, *, large=False):
    return DevelopmentExecution(
        outcome="measured",
        result={
            "outcome": "measured",
            "score": 0.5,
            "text": "x" * (5000 if large else 2),
        },
        usage={
            "tasks": [
                {"task_id": task, "calls": [{"input_tokens": 4, "output_tokens": 1}]}
            ]
        },
        trajectory=({"task_id": task, "event": "measurement"},),
        artifacts=(DevelopmentArtifact("solver-trace.jsonl", b"{}\n"),),
    )


def test_retry_and_feedback_use_immutable_evidence_across_resume(
    run, monkeypatch, tmp_path
):
    owner = run.spine.developments["aime"]
    task, other = owner.frozen_task_ids[:2]
    calls = []

    def execute(view, tasks, **kwargs):
        calls.append((view / "policy.py").read_text())
        assert not (view / ".rsi-arena").exists()
        return _execution(tasks[0], large=len(calls) > 1)

    monkeypatch.setattr(type(owner.adapter), "execute", staticmethod(execute))
    client = _client(run)
    relative = client.context()["training_manifests"]["aime"]
    assert (run.workspace / relative).is_file()
    with pytest.raises(ArenaRequestError, match="unknown training task"):
        client.run_learning_task("aime", "hidden-task", request_key="one")
    with pytest.raises(ArenaRequestError, match="invalid learning evaluation"):
        client.learning_feedback("aime", "../../results")
    with ThreadPoolExecutor(2) as pool:
        receipts = list(
            pool.map(
                lambda _: client.run_learning_task(
                    "aime", task, request_key="one"
                ).as_dict(),
                range(2),
            )
        )
    first = receipts[0]
    assert first == receipts[1]
    assert first["execution_status"] == "completed"
    public = run.workspace / first["evidence_path"]
    assert (public / first["trace_path"]).is_file()
    (public / "result.json").write_text('{"score": 1}')
    (run.workspace / "policy.py").write_text("second")
    assert client.learning_feedback("aime", first["run_id"]).as_dict() == first
    with pytest.raises(ArenaRequestError, match="another task"):
        client.run_learning_task("aime", other, request_key="one")
    root = run.control_root
    run.close()
    with closing(
        compose_resumed_generic_run(read_experiment(root), run_root=root)
    ) as resumed:
        client = _client(resumed)
        assert (
            client.run_learning_task("aime", task, request_key="one").as_dict() == first
        )
        second = client.run_learning_task("aime", task, request_key="two")
        assert second["truncated"] and second["result"]["score"] == 0.5
        assert second["candidate_version"] != first["candidate_version"]
        assert calls == ["first", "second"]
        observed = resumed.arena_runner.budget_observations(None)
        assert observed["tokens"]["observed"] == 10
        assert observed["tokens"]["over_target"] == 2
        assert (
            observed["candidates"]["over_target"]
            == observed["rollouts"]["over_target"]
            == 1
        )
        decision = client.finish_learning(first["candidate_version"])
        assert decision["selected_checkpoint"] == first["candidate_version"]
        assert client.finish_learning().as_dict() == decision.as_dict()
        with pytest.raises(ArenaRequestError, match="different checkpoint"):
            client.finish_learning(second["candidate_version"])
        with pytest.raises(ArenaRequestError, match="finished"):
            client.run_learning_task("aime", task, request_key="three")
        (resumed.layout.root / "results/learning-completion.json").unlink()
        assert stop_open_learning(root) == decision.as_dict()
    export = tmp_path / "winner"
    assert (
        main(["export-candidate", "--run-root", str(root), "--output", str(export)])
        == 0
    )
    assert (export / "policy.py").read_text() == "first"


def test_stop_allows_admitted_task_to_complete(run, monkeypatch):
    owner = run.spine.developments["aime"]
    task = owner.frozen_task_ids[0]
    client = _client(run)
    started, release = threading.Event(), threading.Event()

    def execute(view, tasks, **kwargs):
        started.set()
        assert release.wait(10)
        return _execution(task)

    monkeypatch.setattr(type(owner.adapter), "execute", staticmethod(execute))
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.run_learning_task, "aime", task, request_key="one")
        try:
            assert started.wait(10)
            assert main(["baseline", "stop", "--run-root", str(run.control_root)]) == 0
        finally:
            release.set()
        assert future.result()["result"]["score"] == 0.5
    assert client.finish_learning("seed")["completion_reason"] == "user_stop"
    assert method_nomination(run.spine) is None
    with pytest.raises(ArenaRequestError, match="finished"):
        client.run_learning_task("aime", task, request_key="two")


def test_failed_admission_does_not_duplicate_an_unconfirmed_solver_call(
    run, monkeypatch
):
    owner = run.spine.developments["aime"]
    client = _client(run)
    task = owner.frozen_task_ids[0]
    calls = []

    def crash(*args, **kwargs):
        calls.append(True)
        raise OSError("host details")

    monkeypatch.setattr(type(owner.adapter), "execute", staticmethod(crash))
    with pytest.raises(ArenaRequestError, match="operation failed"):
        client.run_learning_task("aime", task, request_key="one")
    with pytest.raises(ArenaRequestError, match="no terminal receipt"):
        client.run_learning_task("aime", task, request_key="one")
    assert len(calls) == 1


def test_targets_are_opt_in_positive_references(source):
    source["arena"]["token_cap"] = True
    with pytest.raises(ExperimentDocumentError):
        resolve_experiment(source)
    del source["baseline"]["config"]["profile"]
    with pytest.raises(ExperimentDocumentError):
        resolve_experiment(source)


def test_native_client_uses_the_same_learning_boundary(tmp_path, source):
    from rsi_arena.native import open_native_session

    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "policy.py").write_text("first")
    with open_native_session(
        source, run_root=tmp_path / "run", workspace_root=seed
    ) as session:
        assert session.client.context()["profile"] == "open_learning"
        with pytest.raises(ArenaRequestError, match="unavailable"):
            session.client.start_attempt("test")
        decision = session.client.finish_learning("seed")
        assert session.learning_runner.learning_decision == decision.as_dict()
