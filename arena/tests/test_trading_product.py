"""Exercise the standalone trading benchmark through the real Arena launcher."""

import hashlib
import json
import shutil
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from rsi_arena import launch_command
from rsi_arena.benchmarks.trading import paper, selection, trial
from rsi_arena.benchmarks.trading.__main__ import main
from rsi_arena.benchmarks.trading.production import FrozenTrading, TradingTasks
from rsi_arena.benchmarks.trading.release import Release, parse_bars, prepare
from rsi_arena.experiment import load_experiment_toml, resolve_experiment
from rsi_arena.held_out_roster import run_held_out_roster
from rsi_arena.inner_agent_runtime import freeze_inner_agent_selection
from rsi_arena.run_layout import RunValidationError

NEEDS_SANDBOX = pytest.mark.skipif(
    not shutil.which("bwrap"), reason="requires bubblewrap"
)
HEADER = "date,symbol,open,high,low,close,volume\n"


@pytest.fixture
def prices(tmp_path):
    path = tmp_path / "market.csv"
    days = (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)
    path.write_text(
        HEADER
        + "".join(
            f"2026-11-{day:02},{symbol},{close},150,40,{close},10\n"
            for day in days
            for symbol, close in [("AAA", 50 + day), ("BBB", 90 - day)]
        )
    )
    return path


def _release(prices, **kwargs):
    return prepare(
        prices,
        prices.parent / "frozen",
        windows=(1, 1, 1),
        lookback=3,
        horizon=2,
        rules={},
        **kwargs,
    )


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "2026-02-30,ABC,2,3,1,2,1\n",
        "2026-01-05,ABC,nan,3,1,2,1\n",
        "2026-01-05,ABC,2,3,1,2,1\n" * 2,
        "2026-01-05,ABC,2,3,1,2,1\n2026-01-06,DEF,2,3,1,2,1\n",
        "2026-01-05,ABC,2,3,1,2,1\n2026-01-03,ABC,2,3,1,2,1\n",
    ],
)
def test_invalid_price_panels(bad):
    with pytest.raises(ValueError):
        parse_bars((HEADER + bad).encode())


def test_source_release_and_prices_are_bound(prices):
    sidecar = prices.with_suffix(".csv.json")
    sidecar.write_text('{"sha256":"wrong"}')
    with pytest.raises(ValueError, match="source record"):
        _release(prices)
    sidecar.write_text(
        json.dumps({"sha256": hashlib.sha256(prices.read_bytes()).hexdigest()})
    )
    release = _release(prices)
    folder = prices.parent / "frozen"
    assert (folder / "source.json").read_bytes() == sidecar.read_bytes()
    with pytest.raises(ValueError, match="frozen campaign"):
        Release(folder, "changed")
    (folder / "prices.csv").write_bytes(prices.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="dataset"):
        Release(folder, release.digest)


def test_calendar_check_rejects_whole_missing_session(prices):
    pytest.importorskip("exchange_calendars")
    prices.write_text(
        "".join(
            line
            for line in prices.read_text().splitlines(True)
            if not line.startswith("2026-11-03,")
        )
    )
    with pytest.raises(ValueError, match="XNYS"):
        _release(prices, check_calendar=True)


def test_rolling_folds_have_non_overlapping_test_periods(prices):
    target = prices.parent / "folds"
    main(
        [
            "prepare",
            "--csv",
            str(prices),
            "--output",
            str(target),
            "--folds",
            "2",
            "--windows",
            "1",
            "1",
            "1",
            "--lookback",
            "3",
            "--horizon",
            "2",
        ]
    )
    a, b = [Release(target / f"fold-00{i}") for i in [1, 2]]
    assert a.days == b.days[:-2]
    assert a.periods()["held_out"] == b.periods()["validation"]
    assert a.periods()["held_out"]["last_close"] < b.periods()["held_out"]["first_fill"]
    with pytest.raises(ValueError, match="Insufficient"):
        _release(prices, skip_last=4)


def test_pi_and_judge_have_separate_routes(prices):
    settings = prices.parent / "runtime.json"
    settings.write_text(json.dumps({"model": {"id": "solver"}}))
    with pytest.raises(ValueError, match="both Judge options"):
        _release(prices, pi_runtime=settings, judge_model="optimizer")
    _release(
        prices,
        pi_runtime=settings,
        judge_model="optimizer",
        judge_base_url="https://judge.example/v1",
    )
    source = resolve_experiment(
        load_experiment_toml(prices.parent / "frozen/experiment.toml")
    )
    assert source["benchmarks"][0]["config"]["model"] == "solver"
    assert source["baseline"]["config"]["model"] == "optimizer"
    assert source["baseline"]["env"] == {"JUDGE_API_KEY": "JUDGE_API_KEY"}
    assert source["baseline"]["config"]["sandbox_network"] == "open"
    assert "rsi-arena finish" in source["baseline"]["config"]["prompt"]


def test_pi_does_not_publish_provider_headers_in_model_metadata(prices):
    settings = prices.parent / "runtime.json"
    settings.write_text(
        json.dumps({"model": {"id": "solver", "headers": {"X-Private": "fixture"}}})
    )
    _release(prices, pi_runtime=settings)
    source = resolve_experiment(
        load_experiment_toml(prices.parent / "frozen/experiment.toml")
    )
    with pytest.raises(ValueError, match="public model metadata"):
        FrozenTrading(
            source["benchmarks"][0]["config"],
            control_root=prices.parent / "run",
            inner_agent_selection=freeze_inner_agent_selection(source, resumed=False),
        )


@NEEDS_SANDBOX
def test_policy_receives_only_completed_bars_and_no_other_files(prices):
    release = _release(prices)
    package = SimpleNamespace(
        release=release, model="offline-python", runtime=None, resolved_identity={}
    )
    tasks = TradingTasks(package, release.development, prices.parent, None)
    task = release.development[0]
    with pytest.raises(RunValidationError, match="outside"):
        tasks.public_material(release.validation[0])
    public = tasks.public_material(task).task["initial_observation"]
    assert public["as_of"] == "2026-11-09"
    assert public["history"] == release.days[3:6]
    path = prices.parent / "strategy.py"
    path.write_text(
        f"""
from pathlib import Path
def decide(obs):
    assert not Path({str(prices)!r}).exists()
    assert len(obs["history"]) == 3
    assert obs["as_of"] == max(day["date"] for day in obs["history"])
    assert obs["as_of"] in ["2026-11-09", "2026-11-10"]
    return {{"target_weights": {{}}, "cash_weight": 1, "reason": obs["as_of"]}}
"""
    )

    def run(name):
        return trial.run_trial(
            package,
            SimpleNamespace(checkout_path=prices.parent, tree_sha="abc"),
            task,
            prices.parent / name,
            lambda _: nullcontext(),
        )

    result = run("valid")
    assert result.result["score"] > 0, result.result
    assert result.result["metrics"]["sessions"] == 2
    assert result.usage["tasks"][0]["calls"] == []
    path.write_text("def decide(obs): return {}")
    invalid = run("invalid")
    assert (
        invalid.result["score"] == result.result["score"]
        and invalid.outcome == "measured"
    )
    assert invalid.result["provenance"]["sessions_settled"] == 2
    assert invalid.result["metrics"]["skipped_decisions"] == 2
    assert invalid.result["metrics"]["filled_orders"] == 0
    path.write_text(
        "def decide(obs):\n"
        "    if obs['as_of'] == '2026-11-09': raise ValueError('bad day')\n"
        "    return {'target_weights': {'AAA': 0.4999}, 'cash_weight': 0.5, 'reason': 'recovered'}\n"
    )
    recovered = run("recovered").result
    assert recovered["metrics"]["skipped_decisions"] == 1
    assert recovered["metrics"]["normalized_decisions"] == 1
    assert recovered["metrics"]["filled_orders"] == 1
    assert recovered["metrics"]["sessions"] == 2 and recovered["score"] > 0


@NEEDS_SANDBOX
def test_end_to_end_validation_gate_pairing_and_future_order(prices, monkeypatch):
    pytest.importorskip("exchange_calendars")
    _release(prices, check_calendar=True)
    source = load_experiment_toml(prices.parent / "frozen/experiment.toml")
    root = prices.parent / "run"
    run = launch_command(
        source,
        run_root=root,
        workspace_root=Path(__file__).resolve().parents[1] / "examples/trading",
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    with pytest.raises(RunValidationError, match="select before"):
        run_held_out_roster(run_root=root, candidate_ids=["seed"])
    assert not (root / "held-out-evaluation/roster.json").exists()
    choice = selection.select(root)
    assert len(choice["scores"]) == 4
    assert choice["scores"][choice["selected"]] == max(choice["scores"].values())
    other = next(c for c in choice["scores"] if c != choice["selected"])
    with pytest.raises(RunValidationError, match="winner"):
        run_held_out_roster(run_root=root, candidate_ids=[other])
    report = selection.test_selected(root)
    result = report["suites"][0]["candidates"][0]
    assert result["candidate_id"] == choice["selected"]
    assert result["score_vector"][0]["paired_coverage"] == 1
    assert report == selection.test_selected(root)
    comparison = json.loads((root / "trading-comparison.json").read_bytes())
    (row,) = comparison["windows"]
    assert row["first_fill"] == "2026-11-16" and row["last_close"] == "2026-11-17"
    assert (
        row["return_delta_pp"]
        == row["selected"]["return_pct"] - row["seed"]["return_pct"]
    )
    prices.with_suffix(".csv.json").write_text(
        json.dumps(
            {
                "sha256": hashlib.sha256(prices.read_bytes()).hexdigest(),
                "source": {"kind": "yahoo"},
            }
        )
    )
    monkeypatch.setattr(
        paper, "_now", lambda: datetime.fromisoformat("2026-11-17T22:00:00+00:00")
    )
    order = paper.advance(root, prices)
    assert order["pending_execution"] == "2026-11-18"
    assert order == paper.advance(root, prices)
    assert len(list((root / "trading-paper").glob("orders-*.json"))) == 1
    (root / "trading-validation/winner.json").write_text("{}")
    with pytest.raises(RunValidationError, match="changed"):
        selection.sealed_choice(root)


def test_infrastructure_delay_does_not_count_as_a_zero(monkeypatch):
    solver = object.__new__(trial.PythonSolver)
    solver.command = ["worker"]

    def stalled(*args, **kwargs):
        raise trial.subprocess.TimeoutExpired(solver.command, kwargs["timeout"])

    monkeypatch.setattr(trial.subprocess, "run", stalled)
    with pytest.raises(trial.BenchmarkResourceUnavailable):
        solver.decide({"as_of": "2026-11-10"})


@NEEDS_SANDBOX
def test_native_judge_can_finish_and_compare_a_pi_seed(prices, monkeypatch):
    """Script both model roles. Exercise the real native profile and archive."""
    from rsi_arena.baselines.codex.launcher import run_new_codex
    from rsi_arena.benchmarks.trading.report import render

    parent = prices.parent
    seed = parent / "seed"
    entry = "packages/coding-agent/src/cli.ts"
    for name in [entry, "package.json", "package-lock.json"]:
        file = seed / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text("{}")
    judge = parent / "judge"
    judge.write_text(
        """#!/usr/bin/env python3
import json, subprocess, sys
from pathlib import Path
assert 'rsi-arena finish' in sys.argv[-1]
manifest = Path(json.loads(sys.argv[-1].splitlines()[-1])['trading'])
rows = json.loads(manifest.read_bytes())['tasks']
assert [r['task_id'] for r in rows] == ['trade-00001']
receipt = subprocess.check_output(['rsi-arena', 'run', 'trading', 'trade-00001',
                                   '--request-key', 'one', '--json'])
receipt = json.loads(receipt)
assert receipt['result']['score'] > 0
assert receipt['manifest_path'] == 'artifacts/manifest.json'
feedback = subprocess.check_output(['rsi-arena', 'feedback', 'trading',
                                    receipt['run_id'], '--json'])
assert json.loads(feedback)['result'] == receipt['result']
subprocess.run(['rsi-arena', 'finish', 'seed', '--json'], check=True, capture_output=True)
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':5,'output_tokens':3,
                                                    'cached_input_tokens':0}}))
"""
    )
    judge.chmod(0o755)
    settings = parent / "runtime.json"
    settings.write_text(
        json.dumps(
            {
                "model": {"id": "solver"},
                "solver_image": "sha256:" + "1" * 64,
                "npm_cache": str(parent),
            }
        )
    )
    _release(prices, pi_runtime=settings)
    source = load_experiment_toml(parent / "frozen/experiment.toml")
    source["baseline"]["config"].update(
        cli_path=str(judge), max_resumes=0, run_kind="smoke", sandbox_network="offline"
    )

    class LocalPi:
        def __init__(self, runtime, candidate, root, ticket):
            assert runtime["model"]["id"] == "solver"
            assert (candidate.checkout_path / entry).is_file()
            self.calls = []

        def decide(self, observation):
            self.calls.append(
                {
                    "provider": "fixture",
                    "model": "solver",
                    "input_tokens": 4,
                    "output_tokens": 2,
                }
            )
            if len(self.calls) == 1:
                return {}
            return {"target_weights": {}, "cash_weight": 0.9999, "reason": "cash"}

        def close(self):
            pass

    monkeypatch.setattr(trial, "PiSolver", LocalPi)
    root = parent / "native"
    run_new_codex(source, run_root=root, workspace_root=seed)
    choice = selection.select(root)
    assert choice["seed"] == choice["selected"]
    selection.test_selected(root)
    report = render([root])
    assert "tied in 1" in report
    assert "both columns use the same evaluation" in report
    assert "1 normalized and 1 skipped for the seed" in report
    with pytest.raises(ValueError, match="non-overlapping"):
        render([root, root])
