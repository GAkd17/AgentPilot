"""Verify the setup CLI hands both benchmark builders the requested settings."""

import json
from importlib import resources
from pathlib import Path

import pytest

from agentpilot_arena import setup
from agentpilot_arena.aime import build_experiment as aime
from agentpilot_arena.tb2 import build_experiment as tb2


def _packaged():
    return resources.files("agentpilot_arena").joinpath(
        "tb2", "data", "freeze.example.json"
    ).read_bytes()


@pytest.mark.parametrize("a,b", [(4, 4), (2, 3), (1, 1), (16, 24)])
def test_development_subset_preserves_membership_and_holdout(tmp_path, a, b):
    source = json.loads(_packaged())
    original = source["resolved_splits"]["tb2"]
    target = tmp_path / "freeze.json"
    target.write_bytes(setup._tb2_freeze([a, b]))
    data = json.loads(target.read_bytes())
    design = tb2.load_freeze(target)
    assert design.a_task_ids == tuple(original["a_task_ids"][:a])
    assert design.b_task_ids == tuple(original["b_task_ids"][:b])
    assert design.c_task_ids == tuple(original["c_task_ids"])
    assert data["c_sealed"] is True
    assert design.wave_size == min(12, b)
    assert all(v["sampling"]["tb2"]["sample_size"] <= b for v in data["cells"].values())
    split = data["resolved_splits"]["tb2"]
    assert all(split[k] == v for k, v in data["split"].items())
    assert set(design.verifier_task_adaptations) <= set(design.a_task_ids + design.b_task_ids)


def test_default_freeze_is_unchanged():
    assert setup._tb2_freeze(None) == setup._tb2_freeze([16, 24]) == _packaged()


@pytest.mark.parametrize("sizes", [[0, 1], [4, -1], [17, 2], [2, 25]])
def test_invalid_tb2_sizes_are_rejected(sizes):
    with pytest.raises(ValueError, match="--tb2-split"):
        setup._tb2_freeze(sizes)


def test_aime_rejects_tb2_flag(tmp_path, capsys):
    with pytest.raises(SystemExit):
        setup.main(["--benchmark", "aime", "--worker-config", "worker.toml",
                    "--output", str(tmp_path / "out"), "--program", "p", "--harbor", "h",
                    "--model", "vendor/default", "--cell-max-cost-usd", "2",
                    "--tb2-split", "4", "4"])
    assert "--tb2-split is only available" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("benchmark,builder", [("aime", aime), ("tb21", tb2)])
@pytest.mark.parametrize("overrides", [False, True])
def test_setup_roles_reach_builder(tmp_path, monkeypatch, benchmark, builder, overrides):
    program, harbor = tmp_path / "program", tmp_path / "harbor"
    (program / "src/harbor/agents/terminus_2").mkdir(parents=True)
    harbor.mkdir()
    output = tmp_path / "output"
    worker = tmp_path / "worker.toml"
    worker.write_text(
        '[worker]\nbackend = "codex"\nmode = "native"\ncommand = ["/bin/codex"]\n'
        'sandbox_backend = "host"\nreservation_usd = 2.0\n'
        f'runtime_root = "{tmp_path / "runtime"}"\n'
    )
    monkeypatch.setattr(setup, "_repository", lambda *args: ("1" * 40, "2" * 40))
    monkeypatch.setattr(setup, "_executable", lambda name: Path(name).resolve())
    args = ["--benchmark", benchmark, "--worker-config", str(worker),
            "--output", str(output), "--program", str(program), "--harbor", str(harbor),
            "--model", "vendor/default", "--cell-max-cost-usd", "2",
            "--docker-host", "unix:///var/run/docker.sock"]
    if benchmark == "tb21":
        authority = tmp_path / "authority.json"
        authority.write_text("{}")
        args += ["--tasks", str(tmp_path), "--verifier-authority", str(authority),
                 "--docker-inner-address-pool", "base=10.128.0.0/12,size=24"]
        if overrides:
            args += ["--tb2-split", "4", "4"]
    if overrides:
        args += ["--solver-model", "vendor/solve", "--ranker-model", "vendor/rank",
                 "--summarizer-model", "vendor/summarize"]

    def check_builder(arguments):
        options = builder.parse_arguments(arguments)
        assert options.proposer_model == "vendor/default"
        assert options.ranker_model == ("vendor/rank" if overrides else "vendor/default")
        assert options.summarizer_model == ("vendor/summarize" if overrides else "vendor/default")
        assert options.cell_max_cost_usd == 2
        if benchmark == "tb21":
            solver = options.action_model
            assert len(tb2.load_freeze(options.freeze).a_task_ids) == (4 if overrides else 16)
            name = "tb21-memory-bootstrap.toml"
        else:
            solver = options.program_model
            name = "aime-bootstrap.toml"
        assert solver == ("vendor/solve" if overrides else "vendor/default")
        (output / "config" / name).write_text("# stub runtime")
        return 0

    monkeypatch.setattr(builder, "main", check_builder)
    assert setup.main(args) == 0
    assert (output / "runtime.toml").read_text() == "# stub runtime"
