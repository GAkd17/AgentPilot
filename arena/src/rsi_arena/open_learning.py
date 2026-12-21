"""Wire contracts shared by single-task solvers, the learning loop and its exporter."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Literal, TypedDict

from .development import DevelopmentArtifact
from .development_feedback import MANIFEST_NAME, SOLVER_TRACE_NAME, solver_receipt

__all__ = [
    "MANIFEST_NAME",
    "SOLVER_TRACE_NAME",
    "ArtifactEntry",
    "ArtifactManifest",
    "LearningCompletion",
    "artifact_manifest",
    "learning_completion",
    "open_learning_profile",
    "solver_receipt",
]


class ArtifactEntry(TypedDict):
    # Logical path relative to the evaluation's artifacts directory.
    path: str
    expected: bool
    media_type: str
    status: Literal["available", "partial", "missing"]
    size_bytes: int | None
    sha256: str | None
    reason: str | None


class ArtifactManifest(TypedDict):
    schema: Literal["solver-artifacts-v1"]
    files: list[ArtifactEntry]


def artifact_manifest(
    expected: Mapping[str, str],
    collected: Sequence[DevelopmentArtifact],
    *,
    issues: Mapping[str, str] | None = None,
) -> ArtifactManifest:
    """Describe collected bytes, including extra files and known partial writes."""
    issues = issues or {}
    actual = {item.path: item.content for item in collected}
    if len(actual) != len(collected):
        raise ValueError("duplicate collected path")
    paths = expected.keys() | actual.keys()
    if MANIFEST_NAME in paths:
        raise ValueError("the manifest cannot list itself")
    if issues.keys() - paths or not all(issues.values()):
        raise ValueError("each issue needs a listed path and a reason")
    files: list[ArtifactEntry] = []
    for path in sorted(paths):
        logical = PurePosixPath(path)
        if (
            not logical.parts
            or logical.is_absolute()
            or ".." in logical.parts
            or "\\" in path
            or path != logical.as_posix()
        ):
            raise ValueError(f"invalid artifact path: {path!r}")
        content = actual.get(path)
        reason = issues.get(path)
        status: Literal["available", "partial", "missing"] = "available"
        if content is None:
            status = "missing"
            reason = reason or "unknown"
        elif reason:
            status = "partial"
        files.append(
            {
                "path": path,
                "expected": path in expected,
                "media_type": expected.get(path, "application/octet-stream"),
                "status": status,
                "size_bytes": None if content is None else len(content),
                "sha256": None
                if content is None
                else hashlib.sha256(content).hexdigest(),
                "reason": reason,
            }
        )
    return {"schema": "solver-artifacts-v1", "files": files}


def open_learning_profile(experiment: Mapping[str, object]) -> bool:
    baseline = experiment.get("baseline")
    config = baseline.get("config") if isinstance(baseline, Mapping) else None
    return isinstance(config, Mapping) and config.get("profile") == "open_learning"


class LearningCompletion(TypedDict):
    learning_status: Literal["completed", "stopped"]
    completion_reason: Literal["judge_finish", "user_stop"]
    selected_checkpoint: str | None


def learning_completion(
    reason: Literal["judge_finish", "user_stop"],
    *,
    selected_checkpoint: str | None,
) -> LearningCompletion:
    """Describe terminal learning state using the frozen Git tree chosen for evaluation."""
    if reason not in ("judge_finish", "user_stop"):
        raise ValueError("learning ends on judge_finish or user_stop")
    if (reason == "judge_finish") != (selected_checkpoint is not None):
        raise ValueError("only a Judge finish requires a selected checkpoint")
    if selected_checkpoint is not None and not re.fullmatch(
        r"git-tree-sha1:[0-9a-f]{40}", selected_checkpoint
    ):
        raise ValueError("expected a frozen Git tree reference")
    return {
        "learning_status": "completed" if reason == "judge_finish" else "stopped",
        "completion_reason": reason,
        "selected_checkpoint": selected_checkpoint,
    }
