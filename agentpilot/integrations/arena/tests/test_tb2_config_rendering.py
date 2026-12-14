"""Verifier adaptations survive the TB2 renderer/native settings boundary."""

from dataclasses import asdict
from pathlib import Path
import tomllib

import pytest

from agentpilot.app import load_app_config
from agentpilot_arena.tb2.build_experiment import (
    DevelopmentTaskAuthority,
    AgentPilotTB2Design,
    RepositoryIdentity,
    RootBaseline,
    RuntimeInputs,
    TaskTimeoutAuthority,
    render_config,
)
from agentpilot_arena.tb2.catalog import resolve_task_timeout_authority
from agentpilot_arena.tb2.settings import parse_tb2_settings

from test_tb2_split_cardinality import _owned_catalog


def _render_inputs(tmp_path: Path, adaptations):
    catalog, membership = _owned_catalog(tmp_path)
    a_ids, b_ids = tuple(membership["a_task_ids"]), tuple(membership["b_task_ids"])
    design = AgentPilotTB2Design(
        source_reference=f"terminal-bench-2.1@{catalog.commit}",
        campaign_id="render-test",
        split_algorithm=membership["algorithm"], split_seed=membership["seed"],
        a_task_ids=a_ids, b_task_ids=b_ids,
        task_clusters={task.task_id: task.stratum for task in catalog.tasks},
        wave_size=4, wave_seed=7, max_candidate_evaluations=20,
        a_task_concurrency=4, b_task_concurrency=4,
        campaign_wall_seconds=10000, a_task_wall_seconds=10000,
        worker_timeout_seconds=3600, harbor_wall_timeout_seconds=10000,
        cleanup_grace_seconds=5, verifier_timeout_multiplier=2,
        verifier_task_adaptations=adaptations,
    )
    repository = RepositoryIdentity(tmp_path / "program", "1" * 40, "2" * 40)
    runtime = RuntimeInputs(
        tb2=RepositoryIdentity(
            catalog.authority_root, catalog.commit, catalog.repository_tree,
            catalog.tasks_tree,
        ),
        development_tasks=DevelopmentTaskAuthority(
            root=catalog.authority_root, tasks_root=catalog.tasks_root,
            upstream_commit=catalog.commit,
            upstream_repository_tree=catalog.repository_tree,
            upstream_tasks_tree=catalog.tasks_tree,
            task_id_digest=catalog.task_id_digest, task_ids=a_ids + b_ids,
        ),
        trusted_harbor=repository, program_repository=repository,
        docker_executable=str(tmp_path / "docker"),
        docker_host=f"unix://{tmp_path}/docker.sock",
        offline_verifier_authority_path=tmp_path / "offline-authority.json",
        docker_inner_address_pool="base=10.240.0.0/12,size=24",
        codex_executable=str(tmp_path / "codex"),
        diagnostics_python=str(tmp_path / "python"),
        provider="openrouter", proposer_model="test/model",
        proposer_max_output_tokens=4096, proposer_disable_reasoning=False,
        ranker_model="test/model", ranker_max_output_tokens=4096,
        summarizer_model="test/model", summarizer_max_output_tokens=4096,
        semantic_calibration=None,
        action_model="test/model", provider_key_env="TEST_PROVIDER_KEY",
        management_key_env=None, verifier_dependency_cache={},
        visible_a_rejection_policy="block_and_repropose",
        summarizer_disable_reasoning=False, admission_uncertainty_multiplier=1.0,
        direction_slate_size=1, discover_quota=1, proposer_max_scope_refs=4,
        cell_max_cost_usd=1.0, action_settled_cost_stop_usd=5.0,
        trace_root=tmp_path / "traces", apparatus_digest="sha256:" + "3" * 64,
    )
    timeouts = {
        task.task_id: TaskTimeoutAuthority(
            tier="a" if task.task_id in a_ids else "b",
            build_timeout_seconds=task.build_timeout_seconds,
            **asdict(resolve_task_timeout_authority(
                task, worker_timeout_ceiling_seconds=3600,
                outer_timeout_ceiling_seconds=10000,
                cleanup_grace_seconds=5, verifier_timeout_multiplier=2,
            )),
        )
        for task in catalog.tasks
    }
    return catalog, design, runtime, timeouts


@pytest.mark.parametrize("measured", [False, True], ids=["bootstrap", "measured"])
@pytest.mark.parametrize("adaptations", [
    {},
    {
        "b-3": {"verifier_env": {"Z_VALUE": "quoted \"value\"", "A_VALUE": "line\n2"}},
        "a-0": {"verifier_env": {"CACHE_PATH": "路径/with space\\cache"}},
    },
], ids=["empty", "populated"])
def test_verifier_adaptations_native_config_roundtrip(tmp_path, measured, adaptations):
    catalog, design, runtime, timeouts = _render_inputs(tmp_path, adaptations)
    baseline = None
    if measured:
        baseline = RootBaseline(
            commit_sha=runtime.program_repository.commit,
            apparatus_digest=runtime.apparatus_digest,
            task_results={task_id: index > 0 for index, task_id in enumerate(design.a_task_ids)},
            task_exclusions={}, task_notes={}, task_excerpts={},
        )
    rendered = render_config(
        method="memory", design=design, baseline=baseline,
        task_timeouts=timeouts, runtime_root=tmp_path / "runtime",
        prefix="render-test", runtime=runtime,
    )
    raw = tomllib.loads(rendered)
    verifier = raw["environment"]["settings"]["cell_runtime"]["verifier_policy"]
    assert verifier == {"timeout_multiplier": 2, "task_adaptations": adaptations}

    config_path = tmp_path / "config.toml"
    config_path.write_text(rendered, encoding="utf-8")
    config = load_app_config(config_path)
    parsed = parse_tb2_settings(config.environment.settings, catalog=catalog)
    assert parsed.cell_runtime.verifier_task_adaptations == {
        task_id: adaptation["verifier_env"] for task_id, adaptation in adaptations.items()
    }
    assert parsed.bootstrap_only is not measured
    assert parsed.root_seed.apparatus_digest == runtime.apparatus_digest
    assert parsed.split.a_task_ids == design.a_task_ids
    assert parsed.split.b_task_ids == design.b_task_ids
    assert set(parsed.cell_runtime.resolved_task_timeouts) == set(timeouts)
    if measured:
        assert len(parsed.root_seed.cell_results) == 4
