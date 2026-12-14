"""Optional method-side helpers: pure selection, no kernel or persistence hooks."""
from __future__ import annotations

import random
from dataclasses import FrozenInstanceError

import pytest

from rsi_arena.contracts import TaskRef
from rsi_arena.development_policies import (
    DevelopmentView, sample_custom, sample_fixed, sample_full, sample_random,
    split_ab, subset_view,
)
from rsi_arena.manifests import ManifestValidationError, SampleSlot, freeze_development_set


def _source():
    return freeze_development_set(tuple(
        TaskRef(name, benchmark_id="custom", cluster=cluster)
        for name, cluster in (("c", "C"), ("a", "A"), ("b", "B"))
    ))


def test_views_preserve_explicit_order_clusters_and_immutable_source():
    source = _source()
    root = DevelopmentView.from_development_set(source)
    assert root.digest == source.digest
    assert root.ordered_task_ids == source.ordered_task_ids
    view = subset_view(source, ("b", "c"))
    assert view.ordered_task_ids == ("b", "c")
    assert dict(view.task_clusters) == {"b": "B", "c": "C"}
    a, b = split_ab(root, ["b", "c"], ["a"])
    assert a == view
    assert b.ordered_task_ids == ("a",)
    assert root == DevelopmentView.from_development_set(source)
    with pytest.raises(TypeError):
        view.task_clusters["b"] = "changed"
    with pytest.raises(FrozenInstanceError):
        view.ordered_task_ids = ()
    membership = ["x"]
    clusters = {"x": "one"}
    detached = DevelopmentView(membership, clusters)
    membership.append("y")
    clusters["x"] = "two"
    assert detached.ordered_task_ids == ("x",)
    assert detached.task_clusters["x"] == "one"


def test_full_fixed_and_empty_helpers_produce_contiguous_slots():
    source = _source()
    assert sample_full(source) == tuple(SampleSlot(i, task) for i, task in enumerate(source.ordered_task_ids))
    assert sample_fixed(source, ["b", "c"]) == (SampleSlot(0, "b"), SampleSlot(1, "c"))
    empty = subset_view(source, [])
    assert empty == DevelopmentView((), {})
    assert sample_full(empty) == sample_fixed(source, []) == sample_random(empty, seed=0, size=0) == ()
    assert split_ab(empty, [], []) == (empty, empty)
    assert split_ab(source, [], source.ordered_task_ids)[0] == empty


@pytest.mark.parametrize("membership", [["a", "a"], ["escape"], "ab", {"a", "b"}, [True], [" "], [" a", "a "]])
def test_subset_fixed_and_custom_reject_invalid_memberships(membership):
    source = _source()
    before = source.as_dict()
    for operation in (subset_view, sample_fixed):
        with pytest.raises(ManifestValidationError):
            operation(source, membership)
    calls = []
    def selector(view):
        calls.append(view)
        return membership
    with pytest.raises(ManifestValidationError):
        sample_custom(source, selector)
    assert len(calls) == 1
    assert source.as_dict() == before


@pytest.mark.parametrize("a,b", [(["a"], ["a", "b", "c"]), (["a"], ["b"]), (["escape"], ["a", "b", "c"])])
def test_split_requires_disjoint_exact_cover(a, b):
    with pytest.raises(ManifestValidationError):
        split_ab(_source(), a, b)


def test_random_uses_only_caller_seed_and_size_without_global_state_changes():
    source = _source()
    before = random.getstate()
    for seed in (0, 1, -123, 2**100):
        expected = random.Random(seed).sample(source.ordered_task_ids, 2)
        result = sample_random(source, seed=seed, size=2)
        assert result == tuple(SampleSlot(i, task) for i, task in enumerate(expected))
        assert sample_random(source, seed=seed, size=2) == result
    assert random.getstate() == before
    assert len(sample_random(source, seed=0, size=3)) == 3


@pytest.mark.parametrize("seed,size", [(True, 1), (1.0, 1), (None, 1), ("1", 1), (0, True), (0, 1.0), (0, -1), (0, 4), (0, None)])
def test_random_rejects_noninteger_or_out_of_bounds_arguments(seed, size):
    before = random.getstate()
    with pytest.raises(ManifestValidationError):
        sample_random(_source(), seed=seed, size=size)
    assert random.getstate() == before


def test_custom_calls_once_and_propagates_original_exception_without_source_mutation():
    source = _source()
    before = source.as_dict()
    calls = []
    def select(view):
        calls.append(view)
        return ["b", "a"]
    assert sample_custom(source, select) == (SampleSlot(0, "b"), SampleSlot(1, "a"))
    assert len(calls) == 1
    failure = RuntimeError("selector failed")
    def fail(view):
        calls.append(view)
        raise failure
    with pytest.raises(RuntimeError) as caught:
        sample_custom(source, fail)
    assert caught.value is failure
    assert len(calls) == 2
    with pytest.raises(ManifestValidationError, match="callable"):
        sample_custom(source, None)
    assert source.as_dict() == before
