"""Frozen TB2 development membership, using hermetic run-owned task materials."""

from __future__ import annotations

from dataclasses import asdict, replace
import json
from pathlib import Path

import pytest

from rsi_arena.benchmarks.tb21 import tasks
from agentpilot_arena.tb2.catalog import (
    TB2CatalogError,
    resolve_task_timeout_authority,
)
from agentpilot_arena.tb2.factory import TB2AdapterFactory
from agentpilot_arena.tb2.settings import (
    TB2SettingsError,
    TB2SplitSettings,
    TB2TimeoutPolicy,
    _resolved_timeouts,
    _root_seed,
    _split,
)


def _membership(a_count=4, b_count=4):
    return {
        "algorithm": "explicit-test-freeze",
        "seed": 7,
        "a_task_ids": [f"a-{i}" for i in range(a_count)],
        "b_task_ids": [f"b-{i}" for i in range(b_count)],
    }


def _owned_catalog(tmp_path: Path, a_count=4, b_count=4):
    """Exercise real copy/reload/digest checks without the public task checkout."""
    membership = _membership(a_count, b_count)
    selected = tuple(membership["a_task_ids"] + membership["b_task_ids"])
    source_root = tmp_path / "source"
    records, materials = [], []
    for ordinal, task_id in enumerate((*selected, "excluded-canary")):
        task = source_root / "tasks" / task_id
        (task / "tests").mkdir(parents=True)
        instruction = f"Synthetic instruction for {task_id}\n".encode()
        manifest = (
            f'[task]\nname = "{task_id}"\n'
            '[metadata]\ncategory = "testing"\ndifficulty = "easy"\n'
            f"[agent]\ntimeout_sec = {10 + ordinal}\n"
            "[verifier]\ntimeout_sec = 20\n"
            "[environment]\nbuild_timeout_sec = 30\nallow_internet = false\n"
        ).encode()
        (task / "instruction.md").write_bytes(instruction)
        (task / "task.toml").write_bytes(manifest)
        (task / "tests" / "test.sh").write_text("# synthetic; never executed\n")
        records.append(tasks._task_record_from_manifest(task_id, manifest))
        materials.append(tasks.TB21PinnedTaskMaterial(
            task_id, instruction, manifest, tasks.task_tree_digest(task)
        ))
    source = tasks.TB21TaskSnapshot(
        repository_root=source_root,
        tasks_root=source_root / "tasks",
        commit=tasks.OFFICIAL_TB21_COMMIT,
        repository_tree=tasks.OFFICIAL_TB21_REPOSITORY_TREE,
        tasks_tree=tasks.OFFICIAL_TB21_TASKS_TREE,
        task_id_digest=tasks.task_list_digest(records),
        tasks=tuple(records),
        pinned_materials=tuple(materials),
        source=tasks.RUN_OWNED_TB21_SOURCE,
        official_verified=True,
    )
    owned = tasks.materialize_run_owned_tb21_snapshot(
        source, tmp_path / "authority", selected
    )
    # This is the native factory path that rejected the real selected8 authority.
    catalog = TB2AdapterFactory().catalog(owned.repository_root)
    return catalog, membership


@pytest.mark.parametrize("a_count,b_count", [(4, 4), (16, 24), (2, 3)])
def test_native_catalog_accepts_exact_frozen_membership(tmp_path, a_count, b_count):
    catalog, membership = _owned_catalog(tmp_path, a_count, b_count)
    split = _split(membership, catalog)
    expected = tuple(membership["a_task_ids"] + membership["b_task_ids"])
    assert tuple(task.task_id for task in catalog.tasks) == expected
    assert split.a_task_ids == tuple(membership["a_task_ids"])
    assert split.b_task_ids == tuple(membership["b_task_ids"])
    assert catalog.identity["task_count"] == a_count + b_count
    assert {p.name for p in catalog.tasks_root.iterdir()} == set(expected)
    assert "excluded-canary" not in repr(catalog)
    with pytest.raises(KeyError):
        catalog.task("excluded-canary")
    membership["a_task_ids"].reverse()
    assert _split(membership, catalog).a_task_ids == tuple(reversed(split.a_task_ids))


@pytest.mark.parametrize("invalid", ["empty", "duplicate"])
def test_catalog_rejects_empty_or_duplicate_tasks(tmp_path, invalid):
    catalog, _ = _owned_catalog(tmp_path)
    replacement = () if invalid == "empty" else (catalog.tasks[0], catalog.tasks[0])
    with pytest.raises(TB2CatalogError):
        replace(catalog, tasks=replacement)


@pytest.mark.parametrize("drift", [
    "commit", "repository_tree", "tasks_tree", "source", "instruction", "manifest",
    "verifier", "task_id_digest",
])
def test_native_catalog_retains_source_and_material_validation(tmp_path, drift):
    catalog, _ = _owned_catalog(tmp_path)
    authority = catalog.authority_root / tasks.RUN_OWNED_TB21_MANIFEST
    if drift in {"commit", "repository_tree", "tasks_tree", "source", "task_id_digest"}:
        raw = json.loads(authority.read_text())
        if drift == "task_id_digest":
            raw[drift] = "0" * 64
        else:
            raw["upstream"][drift] = "other-source" if drift == "source" else "0" * 40
        authority.write_text(json.dumps(raw))
    else:
        relative = {
            "instruction": "instruction.md", "manifest": "task.toml",
            "verifier": "tests/test.sh",
        }[drift]
        path = catalog.tasks_root / "a-0" / relative
        path.write_bytes(path.read_bytes() + b"\n# drift\n")
    with pytest.raises(TB2CatalogError, match="unavailable or invalid"):
        TB2AdapterFactory().catalog(catalog.authority_root)


@pytest.mark.parametrize("invalid", [
    "empty_a", "empty_b", "duplicate_a", "duplicate_b", "overlap", "missing", "extra",
])
def test_split_requires_nonempty_disjoint_exact_catalog_coverage(tmp_path, invalid):
    catalog, membership = _owned_catalog(tmp_path)
    if invalid.startswith("empty_"):
        membership[invalid[-1] + "_task_ids"] = []
    elif invalid.startswith("duplicate_"):
        group = membership[invalid[-1] + "_task_ids"]
        group.append(group[0])
    elif invalid == "overlap":
        membership["b_task_ids"].append(membership["a_task_ids"][0])
    elif invalid == "missing":
        membership["b_task_ids"].pop()
    else:
        membership["b_task_ids"].append("excluded-canary")
    with pytest.raises(TB2SettingsError):
        _split(membership, catalog)


def _root_input(a_count, *, exclude_last=False, bootstrap=False):
    membership = _membership(a_count, 4)
    split = TB2SplitSettings(
        algorithm=membership["algorithm"], seed=membership["seed"],
        a_task_ids=tuple(membership["a_task_ids"]),
        b_task_ids=tuple(membership["b_task_ids"]),
    )
    cells = [f"visible-a/{task_id}/0" for task_id in split.a_task_ids]
    results = {} if bootstrap else {cell: i % 2 == 0 for i, cell in enumerate(cells)}
    exclusions = {}
    if exclude_last:
        results.pop(cells[-1])
        exclusions[cells[-1]] = "synthetic apparatus failure"
    primary = sum(results.values()) / len(results) if results else 0.0
    root = {
        "parent_id": "synthetic-root", "commit_sha": "a" * 40,
        "apparatus_digest": "sha256:" + "b" * 64,
        "available_at": "2026-01-01T00:00:00Z", "measured": not bootstrap,
        "primary_value": primary, "cell_results": results,
        "cell_exclusions": exclusions, "cell_notes": {}, "cell_excerpts": {},
    }
    if not bootstrap:
        root["aggregate"] = {
            "n_total": a_count, "n_attempted": a_count,
            "n_conclusive": len(results), "n_excluded": len(exclusions),
            "n_inconclusive": len(exclusions), "n_passed": sum(results.values()),
            "pass_rate": primary,
        }
    return split, root


@pytest.mark.parametrize("a_count", [1, 4, 16])
def test_measured_root_totals_follow_frozen_a(a_count):
    split, raw = _root_input(a_count)
    root = _root_seed(raw, split=split, bootstrap_only=False)
    assert root.aggregate["n_total"] == root.aggregate["n_attempted"] == a_count
    assert root.cell_results == raw["cell_results"]
    assert root.primary_value == raw["primary_value"]


@pytest.mark.parametrize("a_count", [4, 16])
def test_root_exclusions_remain_attempted_but_not_scored(a_count):
    split, raw = _root_input(a_count, exclude_last=True)
    root = _root_seed(raw, split=split, bootstrap_only=False)
    assert root.aggregate["n_attempted"] == a_count
    assert root.aggregate["n_conclusive"] == a_count - 1
    assert root.aggregate["n_excluded"] == root.aggregate["n_inconclusive"] == 1
    assert root.primary_value == sum(root.cell_results.values()) / (a_count - 1)
    assert set(root.cell_results).isdisjoint(root.cell_exclusions)


@pytest.mark.parametrize("a_count", [4, 16])
@pytest.mark.parametrize("invalid", [
    "n_total", "n_attempted", "missing_cell", "extra_cell", "overlapping_exclusion",
    "nonboolean", "primary_value", "foreign_note", "no_conclusive",
])
def test_root_rejects_wrong_totals_or_incomplete_evidence(a_count, invalid):
    split, raw = _root_input(a_count)
    first = next(iter(raw["cell_results"]))
    if invalid in {"n_total", "n_attempted"}:
        raw["aggregate"][invalid] = 16 if a_count == 4 else 4
    elif invalid == "missing_cell":
        raw["cell_results"].pop(first)
    elif invalid == "extra_cell":
        raw["cell_results"]["visible-a/not-frozen/0"] = False
    elif invalid == "overlapping_exclusion":
        raw["cell_exclusions"][first] = "synthetic exclusion"
    elif invalid == "nonboolean":
        raw["cell_results"][first] = 1
    elif invalid == "primary_value":
        raw["primary_value"] = 0.9
    elif invalid == "foreign_note":
        raw["cell_notes"]["visible-a/not-frozen/0"] = "outside frozen A"
    else:
        raw["cell_exclusions"] = {key: "synthetic failure" for key in raw["cell_results"]}
        raw["cell_results"] = {}
    with pytest.raises(TB2SettingsError):
        _root_seed(raw, split=split, bootstrap_only=False)


def test_bootstrap_root_carries_no_measurement():
    split, raw = _root_input(4, bootstrap=True)
    root = _root_seed(raw, split=split, bootstrap_only=True)
    assert not root.measured and not root.aggregate and not root.cell_results
    raw["cell_results"]["visible-a/a-0/0"] = True
    with pytest.raises(TB2SettingsError, match="cannot carry measurements"):
        _root_seed(raw, split=split, bootstrap_only=True)
    _, measured = _root_input(4)
    with pytest.raises(TB2SettingsError, match="bootstrap_only and root measured"):
        _root_seed(measured, split=split, bootstrap_only=True)


@pytest.mark.parametrize("invalid", [None, "missing", "extra", "tier", "deadline"])
def test_timeouts_follow_exact_selected_union_and_pinned_task_deadlines(tmp_path, invalid):
    catalog, membership = _owned_catalog(tmp_path)
    split = _split(membership, catalog)
    policy = TB2TimeoutPolicy(
        agent_timeout_source="task.toml:[agent].timeout_sec",
        verifier_timeout_source="task.toml:[verifier].timeout_sec",
        build_timeout_source="task.toml:[environment].build_timeout_sec",
        agent_timeout_multiplier=1.0, verifier_timeout_multiplier=2.0,
        agent_setup_seconds=360, orchestration_slack_seconds=300,
        cleanup_grace_seconds=5, worker_timeout_ceiling_seconds=3600,
        a_outer_timeout_ceiling_seconds=10000, b_outer_timeout_ceiling_seconds=10000,
        clamp_to_ceilings=False,
    )
    raw = {}
    for task in catalog.tasks:
        timeout = resolve_task_timeout_authority(
            task, worker_timeout_ceiling_seconds=3600,
            outer_timeout_ceiling_seconds=10000,
            cleanup_grace_seconds=5, verifier_timeout_multiplier=2,
        )
        raw[task.task_id] = {
            **asdict(timeout), "build_timeout_seconds": task.build_timeout_seconds,
            "tier": "a" if task.task_id in split.a_task_ids else "b",
        }
    if invalid == "missing":
        raw.pop("b-0")
    elif invalid == "extra":
        raw["excluded-canary"] = dict(raw["a-0"])
    elif invalid == "tier":
        raw["a-0"]["tier"] = "b"
    elif invalid == "deadline":
        raw["a-0"]["agent_deadline_seconds"] += 1
    if invalid is not None:
        with pytest.raises(TB2SettingsError):
            _resolved_timeouts(raw, catalog=catalog, split=split, policy=policy)
    else:
        resolved = _resolved_timeouts(raw, catalog=catalog, split=split, policy=policy)
        assert set(resolved) == set(split.a_task_ids + split.b_task_ids)
        assert resolved["a-0"].agent_deadline_seconds == 10
        assert resolved["b-3"].agent_deadline_seconds == 17
        assert resolved["a-0"].verifier_deadline_seconds == 40
