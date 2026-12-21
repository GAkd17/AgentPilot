import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.polymarket import production, trial
from rsi_arena.benchmarks.polymarket.release import MarketRelease, official_winner
from rsi_arena.benchmarks.polymarket.store import freeze, open_cache
from rsi_arena.experiment import load_experiment_toml
from rsi_arena.manifests import CampaignFreeze, freeze_held_out_set_for_evaluator
from rsi_arena.product_composition import BENCHMARK_REGISTRY
from rsi_arena.run_layout import RunValidationError, file_digest

CUTOFF = "2026-11-02T23:59:59+00:00"
TASK = "pm-1"


@pytest.fixture
def release(tmp_path):
    directory = tmp_path / TASK
    directory.mkdir()
    market = {
        "market_id": "1",
        "condition_id": "condition",
        "question": "Will it happen?",
        "rules": "Resolves after November 3.",
        "outcomes": ["Yes", "No"],
        "as_of": CUTOFF,
        "scheduled_end": "2026-11-04T00:00:00Z",
    }
    resolution = {
        "condition_id": "condition",
        "closed": True,
        "tokens": [
            {"outcome": "Yes", "winner": False, "price": 0},
            {"outcome": "No", "winner": True, "price": 1},
        ],
    }
    (directory / "market.json").write_text(json.dumps(market))
    (directory / "resolution.json").write_text(json.dumps(resolution))
    dbpath = tmp_path / "operator.sqlite"
    with closing(open_cache(dbpath, "2026-11-01", CUTOFF)) as db:
        db.execute(
            "insert into documents values(1,'url',?,'archive','headline','article')",
            (CUTOFF,),
        )
        db.commit()
    freeze(dbpath, directory / "news")
    row = {
        "split": "development",
        **{
            k: file_digest(directory / k)
            for k in ("market.json", "resolution.json", "news/manifest.json")
        },
    }
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps({"tasks": {TASK: row, "pm-2": {"split": "held_out"}}}))
    plan = SimpleNamespace(
        source_reference=file_digest(roster),
        development_task_ids=(TASK,),
        dataset_boundary=SimpleNamespace(
            held_out_set=freeze_held_out_set_for_evaluator("reserve", ["pm-2"])
        ),
    )
    return MarketRelease(tmp_path, plan)


def test_example_and_development_visibility(release):
    example = load_experiment_toml(
        Path(__file__).parents[1] / "examples/polymarket.toml"
    )
    CampaignFreeze.from_mapping(example["benchmarks"][0]["config"]["campaign_freeze"])
    assert (
        BENCHMARK_REGISTRY["polymarket"].freeze == production.FrozenPolymarket.__name__
    )
    site = SimpleNamespace(release=release, resolved_identity={})
    tasks = production.ForecastTasks(site, [TASK], None, None)
    material = tasks.public_material(TASK)
    assert "official" not in material.task
    assert {a.path for a in material.artifacts} == {
        "news/news.py",
        "news/news.sqlite",
        "news/manifest.json",
    }
    with pytest.raises(RunValidationError):
        tasks.public_material("pm-2")
    (release.directory / TASK / "news/news.sqlite").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        release.task(TASK)


@pytest.mark.parametrize(
    "field, replacement",
    [
        ("condition_id", "other"),
        ("closed", False),
        (
            "tokens",
            [
                {"outcome": "Yes", "winner": True, "price": 0.5},
                {"outcome": "No", "winner": False, "price": 0.5},
            ],
        ),
    ],
)
def test_reject_other_condition_unresolved_or_split_payout(release, field, replacement):
    task = release.task(TASK)
    actual = json.loads((task.directory / "resolution.json").read_bytes())
    with pytest.raises(ValueError):
        official_winner(task.market, {**actual, field: replacement})


@pytest.mark.parametrize(
    "direction,stop,expected",
    [
        ("No", "stop", 1),
        ("Yes", "stop", 0),
        ("Maybe", "stop", 0),
        ("No", "error", None),
    ],
)
def test_binary_grading_and_solver_inputs(
    tmp_path, release, monkeypatch, direction, stop, expected
):
    site = SimpleNamespace(
        release=release,
        image="image",
        npm_cache=None,
        docker_host=None,
        model={"id": "model"},
        timeout=10,
        provider="fixture",
        api_base="http://unused",
    )
    monkeypatch.setattr(trial, "_build", lambda *args: {"candidate_version": "tree"})

    async def run(
        root, site, timeout, ticket, *, prompt, trace, stderr, docker_args, mounts
    ):
        assert "--network=none" in docker_args
        paths = mounts[1::2]
        assert {p.split(":")[-2] for p in paths} == {
            "/market.json",
            "/news/news.sqlite",
            "/news/news.py",
            "/news/manifest.json",
        }
        assert all(p.endswith(":ro") for p in paths)
        (root / "workspace/prediction.json").write_text(
            json.dumps({"prediction": direction})
        )
        trace.write_text(
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "stopReason": stop,
                        "model": "m",
                        "provider": "p",
                    },
                }
            )
            + "\n"
        )
        return 0

    monkeypatch.setattr(trial, "invoke_pi", run)
    result = trial.run_trial(site, None, TASK, tmp_path / "trial")
    assert result.result["score"] == expected
    assert result.result["official"] == "No"
    assert result.outcome == ("inconclusive" if expected is None else "measured")


@pytest.mark.parametrize("field", ["headers", "apiKey", "baseUrl", "api"])
def test_model_metadata_cannot_expose_auth_or_override_relay(field):
    runtime = {"models": [{"id": "model", field: "private"}]}
    with pytest.raises(ValueError, match="public model metadata"):
        production.solver_model(runtime, "model")


@pytest.mark.parametrize("learning", [False, True])
def test_prepare_launch_and_resume_without_exposing_held_out(
    release, tmp_path, monkeypatch, learning
):
    import runpy
    import shutil

    pytest.importorskip("tomli_w")
    from rsi_arena.experiment import read_experiment
    from rsi_arena.launcher import launch_command
    from rsi_arena.product_composition import compose_resumed_generic_run

    prepare = runpy.run_path(
        str(Path(__file__).parents[1] / "examples/polymarket_prepare.py")
    )["prepare"]
    root = release.directory
    roster = root / "roster.json"
    roster.unlink()
    held = root / "pm-2"
    shutil.copytree(root / TASK, held)
    brief = held / "market.json"
    market = json.loads(brief.read_bytes())
    market.update(market_id="2", question="Private held-out question")
    brief.write_text(json.dumps(market))
    runtime = root / "runtime.json"
    (root / "npm-cache").mkdir()
    runtime.write_text(
        json.dumps(
            {
                "models": [{"id": "mock"}],
                "release_dir": ".",
                "npm_cache": "npm-cache",
                "solver_image": "sha256:" + "a" * 64,
                "provider": "fixture",
                "credential_env": "ARENA_TEST_CREDENTIAL",
                "base_url": "https://example.invalid/v1",
            }
        )
    )
    config = root / "generated.toml"
    with pytest.raises(ValueError, match="appears more than once"):
        prepare(runtime, [TASK], ["pm-2"], "mock", config)
    assert not roster.exists() and not config.exists()
    for path in (brief, held / "resolution.json"):
        path.write_text(
            json.dumps({**json.loads(path.read_bytes()), "condition_id": "other"})
        )
    prepare(runtime, [TASK], ["pm-2"], "mock", config, open_learning=learning)
    assert "pm-2" not in config.read_text()
    monkeypatch.setenv("ARENA_TEST_CREDENTIAL", "private-provider-secret")
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "example.js").write_text("console.log('seed')")
    monkeypatch.setattr(trial, "_build", lambda *args: {"candidate_version": "tree"})

    async def simulate(root, *args, trace, **kwargs):
        (root / "workspace/prediction.json").write_text('{"prediction":"No"}')
        trace.write_text(
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "stopReason": "stop",
                        "provider": "fixture",
                        "model": "mock",
                        "usage": {
                            "input": 3,
                            "output": 2,
                            "cacheRead": 1,
                            "cacheWrite": 0,
                        },
                    },
                }
            )
            + "\n"
        )
        return 0

    monkeypatch.setattr(trial, "invoke_pi", simulate)
    run = tmp_path / "run"
    if learning:
        from rsi_arena.baseline_dispatch import launch_baseline

        if not shutil.which("bwrap"):
            pytest.skip("requires bubblewrap")
        judge = tmp_path / "judge"
        judge.write_text(
            """#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
assert "ARENA_TEST_CREDENTIAL" not in os.environ
manifest = Path(json.loads(sys.argv[-1].splitlines()[-1])["polymarket"])
assert json.loads(manifest.read_bytes())["task_ids"] == ["pm-1"]
Path("example.js").write_text("console.log('revised')")
receipt = json.loads(subprocess.check_output(
    ["rsi-arena", "run", "polymarket", "pm-1", "--request-key", "one", "--json"]
))
assert receipt["result"]["score"] == 1
assert (Path(receipt["evidence_path"]) / receipt["manifest_path"]).is_file()
subprocess.run(["rsi-arena", "finish", receipt["candidate_version"]], capture_output=True, check=True)
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 3}}))
"""
        )
        judge.chmod(0o755)
        source = load_experiment_toml(config)
        source["baseline"]["config"].update(
            cli_path=str(judge), max_resumes=0, sandbox_network="offline"
        )
        source["arena"]["held_out_submission"] = "auto"
        result = launch_baseline("codex", source, run_root=run, workspace_root=seed)
        assert result.stop_reason == "judge_finish"
        summary = json.loads(
            (run / "held-out-evaluation/roster-report.json").read_bytes()
        )
        assert (
            summary["suites"][0]["candidates"][0]["score_vector"][0]["paired_coverage"]
            == 1
        )
        assert "Private held-out question" not in json.dumps(summary)
    else:
        completed = launch_command(
            load_experiment_toml(config),
            run_root=run,
            workspace_root=seed,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (completed.stdout, completed.stderr)
        assert json.loads(completed.stdout)["state"] == "TERMINAL"
    assert "private-provider-secret" not in (run / "experiment.json").read_text()
    experiment = read_experiment(run)
    with closing(compose_resumed_generic_run(experiment, run_root=run)) as resumed:
        adapter = resumed.integrations["polymarket"].development_adapter
        assert adapter.frozen_task_ids == (TASK,)
        with pytest.raises(RunValidationError):
            adapter.public_material("pm-2")
        package = resumed.benchmark_packages["polymarket"]
        evaluator, tasks = package.held_out_evaluation_adapter(
            layout=resumed.layout, gateway=adapter.gateway
        )
        assert [task.task_id for task in tasks] == ["pm-2"]
        candidate = adapter.gateway.materialize(seed)
        result = evaluator.evaluate_task(candidate, tasks[0])
        assert (
            result.score == 1 and result.input_tokens == 4 and result.output_tokens == 2
        )
        assert result.cache_tokens == 1 and result.token_status == "reported"
        (receipt,) = (resumed.layout.root / "development/publications").glob(
            "*/result.json"
        )
        assert json.loads(receipt.read_bytes())["result"]["score"] == 1
        assert "Private held-out question" not in receipt.read_text()
    runtime.write_text(runtime.read_text() + "\n")
    with pytest.raises(RunValidationError, match="identity changed"):
        compose_resumed_generic_run(read_experiment(run), run_root=run)
