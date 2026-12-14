"""Optional method-owned development views and sampling primitives."""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from rsi_arena.contracts import canonical_digest
from rsi_arena.manifests import (
    DevelopmentSetFreeze,
    ManifestValidationError,
    SampleSlot,
)


def _ordered_task_ids(value: object, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        message = f"{field_name} must be an ordered sequence"
        raise ManifestValidationError(message)
    task_ids: list[str] = []
    for value_item in value:
        if not isinstance(value_item, str) or not value_item.strip():
            raise ManifestValidationError(
                f"{field_name} task IDs must be non-empty strings"
            )
        task_ids.append(value_item.strip())
    if len(set(task_ids)) != len(task_ids):
        raise ManifestValidationError(f"{field_name} task IDs must be unique")
    return tuple(task_ids)


def _task_clusters(value: object, field_name: str) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ManifestValidationError(f"{field_name} must be a mapping")
    clusters: dict[str, str] = {}
    for raw_task_id, raw_cluster in value.items():
        if not isinstance(raw_task_id, str) or not raw_task_id.strip():
            raise ManifestValidationError(
                f"{field_name} task IDs must be non-empty strings"
            )
        if not isinstance(raw_cluster, str) or not raw_cluster.strip():
            raise ManifestValidationError(
                f"{field_name} clusters must be non-empty strings"
            )
        task_id = raw_task_id.strip()
        if task_id in clusters:
            raise ManifestValidationError(
                f"{field_name} contains duplicate/colliding task IDs"
            )
        clusters[task_id] = raw_cluster.strip()
    return clusters


def _view_digest(
    ordered_task_ids: Sequence[str], task_clusters: Mapping[str, str]
) -> str:
    return "sha256:" + canonical_digest(
        {
            "ordered_task_ids": list(ordered_task_ids),
            "task_clusters": {
                task_id: task_clusters[task_id] for task_id in ordered_task_ids
            },
        }
    )


@dataclass(frozen=True)
class DevelopmentView:
    """An immutable, ordered view over development tasks."""

    ordered_task_ids: tuple[str, ...]
    task_clusters: Mapping[str, str]
    digest: str = field(init=False)

    def __post_init__(self) -> None:
        task_ids = _ordered_task_ids(
            self.ordered_task_ids, "development view membership"
        )
        clusters = _task_clusters(
            self.task_clusters, "development view cluster catalog"
        )
        if set(clusters) != set(task_ids):
            raise ManifestValidationError(
                "development view membership must equal its cluster catalog"
            )
        ordered_clusters = {task_id: clusters[task_id] for task_id in task_ids}
        object.__setattr__(self, "ordered_task_ids", task_ids)
        object.__setattr__(
            self,
            "task_clusters",
            MappingProxyType(ordered_clusters),
        )
        object.__setattr__(
            self,
            "digest",
            _view_digest(task_ids, ordered_clusters),
        )

    @classmethod
    def from_development_set(
        cls, development_set: DevelopmentSetFreeze
    ) -> "DevelopmentView":
        """Construct the root view from a frozen development set."""

        if not isinstance(development_set, DevelopmentSetFreeze):
            raise ManifestValidationError(
                "root development view requires a DevelopmentSetFreeze"
            )
        view = cls(
            development_set.ordered_task_ids,
            development_set.task_clusters,
        )
        if view.digest != development_set.digest:
            raise ManifestValidationError(
                "root development view identity does not match its freeze"
            )
        return view


def _as_view(
    source: DevelopmentSetFreeze | DevelopmentView,
) -> DevelopmentView:
    if isinstance(source, DevelopmentView):
        return source
    if isinstance(source, DevelopmentSetFreeze):
        return DevelopmentView.from_development_set(source)
    raise ManifestValidationError(
        "development source must be a DevelopmentSetFreeze or DevelopmentView"
    )


def subset_view(
    source: DevelopmentSetFreeze | DevelopmentView,
    ordered_task_ids: Sequence[str],
) -> DevelopmentView:
    """Derive an ordered subset whose clusters agree with ``source``."""

    view = _as_view(source)
    selected = _selection(view, ordered_task_ids, "subset membership")
    clusters = {}
    for task_id in selected:
        clusters[task_id] = view.task_clusters[task_id]
    return DevelopmentView(selected, clusters)


def split_ab(
    source: DevelopmentSetFreeze | DevelopmentView,
    a_task_ids: Sequence[str],
    b_task_ids: Sequence[str],
) -> tuple[DevelopmentView, DevelopmentView]:
    """Split a view by explicit, ordered, disjoint A/B memberships."""

    view = _as_view(source)
    a_membership = _selection(view, a_task_ids, "A membership")
    b_membership = _selection(view, b_task_ids, "B membership")
    a_set = set(a_membership)
    b_set = set(b_membership)
    if a_set & b_set:
        raise ManifestValidationError("A/B memberships must be disjoint")
    if a_set | b_set != set(view.ordered_task_ids):
        raise ManifestValidationError("A/B memberships must cover source view")
    return subset_view(view, a_membership), subset_view(view, b_membership)


def _selection(
    view: DevelopmentView, value: object, field_name: str
) -> tuple[str, ...]:
    selected = _ordered_task_ids(value, field_name)
    eligible = set(view.ordered_task_ids)
    if any(task_id not in eligible for task_id in selected):
        message = f"{field_name} escaped the development view"
        raise ManifestValidationError(message)
    return selected


def _slots(task_ids: Sequence[str]) -> tuple[SampleSlot, ...]:
    return tuple(
        SampleSlot(sample_index=index, task_id=task_id)
        for index, task_id in enumerate(task_ids)
    )


def sample_full(
    source: DevelopmentSetFreeze | DevelopmentView,
) -> tuple[SampleSlot, ...]:
    """Sample the full view in its existing order."""

    view = _as_view(source)
    selected = _selection(view, view.ordered_task_ids, "full sampling")
    return _slots(selected)


def sample_fixed(
    source: DevelopmentSetFreeze | DevelopmentView,
    ordered_task_ids: Sequence[str],
) -> tuple[SampleSlot, ...]:
    """Sample an explicit ordered subset."""

    view = _as_view(source)
    return _slots(_selection(view, ordered_task_ids, "fixed sampling"))


def sample_random(
    source: DevelopmentSetFreeze | DevelopmentView,
    *,
    seed: int,
    size: int,
) -> tuple[SampleSlot, ...]:
    """Sample with exactly the caller-provided seed and size."""

    view = _as_view(source)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ManifestValidationError("random seed must be an integer")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ManifestValidationError(
            "random sampling size must be a non-negative integer"
        )
    if size > len(view.ordered_task_ids):
        raise ManifestValidationError("random sampling exceeds view")
    selected = random.Random(seed).sample(view.ordered_task_ids, size)
    return _slots(selected)


def sample_custom(
    source: DevelopmentSetFreeze | DevelopmentView,
    selector: Callable[[DevelopmentView], Sequence[str]],
) -> tuple[SampleSlot, ...]:
    """Call a selector once and validate its ordered selection."""

    view = _as_view(source)
    if not callable(selector):
        raise ManifestValidationError("custom selector must be callable")
    selected = selector(view)
    return _slots(_selection(view, selected, "custom sampling"))
