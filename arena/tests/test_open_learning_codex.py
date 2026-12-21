"""Exercise Codex launch and resume with an offline Judge and real Arena client."""

import json
import shutil
import threading
import time
from pathlib import Path

import pytest
from rsi_arena import load_experiment_toml, open_native_session
from rsi_arena.baselines.codex import resume_codex, run_new_codex
from rsi_arena.benchmarks.aime.development import AimeDevelopmentAdapter
from rsi_arena.cli import main
from rsi_arena.development import DevelopmentArtifact, DevelopmentExecution
from rsi_arena.open_learning_runner import stop_open_learning

_EXAMPLE = Path(__file__).parents[1] / "examples/codex-aime.toml"
_HEADER = """#!/usr/bin/env python3
import json, os, subprocess, sys, time
from pathlib import Path

home = Path(os.environ["CODEX_HOME"])
prompt = sys.argv[-1]

def finish():
    subprocess.run(["rsi-arena", "finish", "seed"], check=True, timeout=10)
    # The final Codex turn can arrive after the tool has nominated a solver.
    time.sleep(0.12)
    print(json.dumps({"type": "turn.completed", "usage": {
        "input_tokens": 5, "output_tokens": 3, "cached_input_tokens": 0
    }}))
"""


def _judge(tmp_path, script, **options):
    source = load_experiment_toml(_EXAMPLE)
    source["arena"]["wall_seconds"] = 0.01
    source["benchmarks"][0]["config"]["adapter"] = {"model": "offline"}
    cli = tmp_path / "judge"
    cli.write_text(_HEADER + script)
    cli.chmod(0o755)
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "policy.py").write_text("VALUE = 0\n")
    source["baseline"]["env"] = {}
    source["baseline"]["config"] = {
        "profile": "open_learning",
        "cli_path": str(cli),
        "sandbox_backend": "host",
        "allow_unsafe_host": True,
        "run_kind": "smoke",
        **options,
    }
    return source


def _launch(tmp_path, source):
    return run_new_codex(
        source, run_root=tmp_path / "run", workspace_root=tmp_path / "seed"
    )


def _report(tmp_path):
    [report] = (tmp_path / "run").rglob("results/run-result.json")
    return report


@pytest.mark.parametrize("sandbox", ["host", "bwrap"])
def test_finish_keeps_final_turn_beyond_targets_and_resumes_once(
    tmp_path, monkeypatch, sandbox
):
    if sandbox == "bwrap" and not shutil.which("bwrap"):
        pytest.skip("requires bubblewrap")
    calls = []

    def execute(self, view, tasks, **kwargs):
        [task] = tasks
        contents = (view / "policy.py").read_bytes()
        calls.append(contents)
        usage = {"input_tokens": 2, "output_tokens": 1}
        return DevelopmentExecution(
            outcome="inconclusive",
            result={"outcome": "inconclusive", "execution_status": "completed"},
            usage={"tasks": [{"task_id": task, "calls": [usage]}]},
            trajectory=(),
            artifacts=(DevelopmentArtifact("observation.txt", contents),),
        )

    monkeypatch.setattr(AimeDevelopmentAdapter, "execute", execute)
    source = _judge(
        tmp_path,
        """
assert "hooks = false" in (home / "config.toml").read_text()
assert "My objective" in prompt and "rsi-arena a " not in prompt
assert "rsi-arena run BENCHMARK TASK_ID" in prompt
assert "rsi-arena feedback BENCHMARK RUN_ID" in prompt
assert "rsi-arena finish" in prompt
assert str(Path.cwd() / "solver") in prompt
manifest = Path(json.loads(prompt.splitlines()[-1])["aime"])
tasks = json.loads(manifest.read_bytes())["tasks"]
assert tasks and all((manifest.parent / row["material_path"]).is_file() for row in tasks)

def arena(*args):
    return json.loads(subprocess.check_output(["rsi-arena", *args, "--json"], timeout=10))

trial = ["run", "aime", tasks[0]["task_id"], "--request-key"]
first = arena(*trial, "first")
Path("solver/policy.py").write_text("VALUE = 1")
assert first == arena(*trial, "first")
second = arena(*trial, "second")
assert first["candidate_version"] != second["candidate_version"]
assert second["execution_status"] == "completed" and "score" not in second["result"]
feedback = arena("feedback", "aime", second["run_id"])
assert (Path(feedback["evidence_path"]) / "artifacts/observation.txt").read_text() == "VALUE = 1"
finish()
""",
        prompt="My objective",
        sandbox_backend=sandbox,
        allow_unsafe_host=sandbox == "host",
    )
    (tmp_path / "seed/solver").mkdir()
    (tmp_path / "seed/policy.py").rename(tmp_path / "seed/solver/policy.py")
    source["baseline"]["candidate_root"] = "solver"
    source["arena"].update(candidate_cap=1, rollout_cap=1, token_cap=1)
    result = _launch(tmp_path, source)
    assert calls == [b"VALUE = 0\n", b"VALUE = 1"]
    assert result.search_completed and result.stop_reason == "judge_finish"
    assert [s["exit_code"] for s in result.segments] == [0]
    report = _report(tmp_path)
    previous = report.read_bytes()
    payload = json.loads(previous)
    assert payload["learning"]["selected_checkpoint"].startswith("git-tree-sha1:")
    budgets = payload["budget_observations"]
    assert budgets["wall_seconds"]["over_target"] > 0
    assert budgets["rollouts"]["over_target"] == 1
    assert budgets["candidates"]["over_target"] == 1
    assert budgets["tokens"]["observed"] == 14
    assert budgets["tokens"]["by_role"]["optimizer"] == {"cli": 8}
    assert budgets["tokens"]["by_role"]["harness"] == {"provider": 6}
    assert resume_codex(run_root=tmp_path / "run") == result
    assert report.read_bytes() == previous


@pytest.mark.parametrize(("options", "attempts"), [({}, 2), ({"max_resumes": 0}, 1)])
def test_failed_judge_can_restart_without_a_thread(tmp_path, capsys, options, attempts):
    source = _judge(
        tmp_path,
        """
if not (home / "repaired").exists():
    sys.exit(2)
assert "resume" not in sys.argv[1:4]
finish()
""",
        **options,
    )
    root = tmp_path / "run"
    with open_native_session(source, run_root=root, workspace_root=tmp_path / "seed"):
        pass
    resume = ["baseline", "resume", "--baseline", "codex", "--run-root", str(root)]
    assert main(resume) != 0
    assert (
        json.loads(capsys.readouterr().out)["error"]["kind"] == "judge_process_failed"
    )
    report = _report(tmp_path)
    result = json.loads(report.read_bytes())
    assert result["stop_reason"] == "judge_process_failed"
    assert [s["exit_code"] for s in result["segments"]] == [2] * attempts
    assert result["learning"] is None
    [home] = (tmp_path / "run").rglob("codex/cli-home")
    (home / "repaired").touch()
    assert main(resume) == 0
    recovered = json.loads(report.read_bytes())
    assert recovered["stop_reason"] == "judge_finish"
    assert not recovered["segments"][0]["resume"]
    raw = report.parents[1] / "trajectory/raw"
    assert len(list(raw.glob("segment-*.jsonl"))) == attempts + 1


def test_explicit_dollar_cap_still_prevents_launch(tmp_path):
    source = _judge(tmp_path, "sys.exit(2)", budget_usd=0)
    result = _launch(tmp_path, source)
    assert result.stop_reason == "budget_exhausted" and not result.segments
    assert json.loads(_report(tmp_path).read_bytes())["learning"] is None


def test_native_thread_resumes_and_success_resets_consecutive_failures(tmp_path):
    source = _judge(
        tmp_path,
        """
counter = home / "turns"
turn = len(counter.read_text()) if counter.exists() else 0
counter.write_text("x" * (turn + 1))
if not turn:
    (home / "sessions").mkdir()
    (home / "sessions/rollout-test.jsonl").touch()
else:
    assert sys.argv[1:4] == ["exec", "resume", "--last"]
    assert "rsi-arena feedback BENCHMARK RUN_ID" in prompt
if turn in (0, 2) or turn > 3:
    sys.exit(2)
if turn == 3:
    finish()
""",
    )
    result = _launch(tmp_path, source)
    assert result.stop_reason == "judge_finish"
    assert [s["exit_code"] for s in result.segments] == [2, 0, 2, 0]
    assert [s["resume"] for s in result.segments] == [False, True, True, True]


def test_operator_stop_interrupts_judge_and_survives_resume(tmp_path):
    root = tmp_path / "run"
    marker = tmp_path / "started"
    source = _judge(
        tmp_path,
        f"""
Path({str(marker)!r}).touch()
time.sleep(8)
sys.exit(3)
""",
        max_resumes=0,
    )

    def stop():
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        if marker.exists():
            stop_open_learning(root)

    operator = threading.Thread(target=stop)
    operator.start()
    try:
        result = _launch(tmp_path, source)
    finally:
        operator.join()
    assert result.stop_reason == "user_stop" and not result.search_completed
    assert result.n_segments == 1 and result.segments[0]["exit_code"] < 0
    assert json.loads(_report(tmp_path).read_bytes())["learning"] == {
        "learning_status": "stopped",
        "selected_checkpoint": None,
        "completion_reason": "user_stop",
    }
    assert resume_codex(run_root=root) == result


def test_ordinary_codex_keeps_stop_hook_and_wall_limit(tmp_path):
    source = _judge(tmp_path, "time.sleep(8)")
    config = source["baseline"]["config"]
    del config["profile"]
    config["development_policy"] = load_experiment_toml(_EXAMPLE)["baseline"]["config"][
        "development_policy"
    ]
    source["arena"]["wall_seconds"] = 0.2
    result = _launch(tmp_path, source)
    assert result.stop_reason == "wall_exhausted"
    assert "learning" not in json.loads(_report(tmp_path).read_bytes())
    [home] = (tmp_path / "run").rglob("codex/cli-home")
    assert "hooks = true" in (home / "config.toml").read_text()
    assert "submit candidates to B" in (home.parent / "prompt.md").read_text()
