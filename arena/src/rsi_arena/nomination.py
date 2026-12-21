"""Durable Open Learning versions, independent of campaign attempts and scores."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .common import snapshot_worktree
from .held_out_evaluation import _restore_selection
from .open_learning import learning_completion
from .run_layout import (
    RunValidationError,
    _load_json_object,
    _verify_candidate_artifact,
    atomic_write_json,
)

if TYPE_CHECKING:
    from .session_spine import SessionSpine


@dataclass(frozen=True)
class FrozenCandidate:
    candidate_id: str
    snapshot_digest: str
    tree_sha: str
    artifact_kind: str
    artifact_digest: str
    store_ref: str
    pinned_ref: str
    gateway_commit_sha: str
    gateway_root_commit_sha: str
    artifact_commit_sha: str


def _verified(spine: SessionSpine, candidate: FrozenCandidate) -> FrozenCandidate:
    if (
        candidate.gateway_root_commit_sha != spine.gateway.root_commit_sha
        or candidate.candidate_id != candidate.snapshot_digest
    ):
        raise RunValidationError("candidate identity or seed changed")
    try:
        _verify_candidate_artifact(spine.layout, asdict(candidate))
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RunValidationError("frozen Git artifact unavailable") from exc
    return candidate


def _versions(spine: SessionSpine) -> dict[str, FrozenCandidate]:
    path = spine.layout.root / "candidates" / "versions.json"
    if not path.exists():
        return {}
    index = _load_json_object(path, label="candidate archive")
    if index.get("run_id") != spine.layout.run_id:
        raise RunValidationError("candidate archive belongs to another run")
    if not isinstance(index.get("versions"), list):
        raise RunValidationError("invalid candidate archive")
    versions = {}
    try:
        for row in index["versions"]:
            candidate = FrozenCandidate(**row)
            versions[candidate.snapshot_digest] = candidate
    except (TypeError, KeyError) as exc:
        raise RunValidationError("invalid candidate archive") from exc
    if len(versions) != len(index["versions"]):
        raise RunValidationError("duplicate archived candidate")
    return versions


def _completion_path(spine: SessionSpine) -> Path:
    return spine.layout.root / "results" / "learning-completion.json"


def method_nomination(spine: SessionSpine) -> FrozenCandidate | None:
    """Read and verify the method's immutable choice, including on resume."""
    # Finish publishes nomination before completion. A crash in between must
    # still allow recovery, but a published completion must agree with it.
    completion_path = _completion_path(spine)
    completion = (
        _load_json_object(completion_path, label="learning completion")
        if completion_path.exists()
        else None
    )
    path = spine.layout.root / "candidates" / "nomination.json"
    if not path.exists():
        if completion is not None and completion != learning_completion(
            "user_stop", selected_checkpoint=None
        ):
            raise RunValidationError("completed learning run is missing its nomination")
        return None
    row = _load_json_object(path, label="final nomination")
    selected = _versions(spine).get(str(row.get("snapshot_digest")))
    if selected is None or asdict(selected) != row:
        raise RunValidationError("nomination is not a frozen candidate")
    if completion is not None and completion != learning_completion(
        "judge_finish", selected_checkpoint=selected.snapshot_digest
    ):
        raise RunValidationError("nomination disagrees with learning completion")
    return _verified(spine, selected)


def _archive(
    spine: SessionSpine, workspace: Path, *, control: bool = False
) -> FrozenCandidate:
    with spine._submission_lock("open-learning-archive"):
        seed_path = spine.layout.root / "candidates" / "seed.json"
        if control and seed_path.exists():
            row = _load_json_object(seed_path, label="frozen seed")
            if row.get("tree_sha") != spine.gateway.root_tree_sha:
                raise RunValidationError("frozen seed identity changed")
            try:
                seed = FrozenCandidate(**row)
            except TypeError as exc:
                raise RunValidationError("invalid frozen seed") from exc
            return _verified(spine, seed)
        issued = spine.gateway.materialize(workspace)
        try:
            if (
                workspace == spine.gateway.trusted_root
                and issued.tree_sha != spine.gateway.root_tree_sha
            ):
                raise RunValidationError("seed no longer matches the frozen tree")
            digest = "git-tree-sha1:" + issued.tree_sha
            versions = _versions(spine)
            if digest in versions:
                return _verified(spine, versions[digest])
            if (
                not control
                and (spine.layout.root / "candidates/nomination.json").exists()
            ):
                raise RunValidationError("final nomination is already fixed")
            # Different admissions of one tree may have different gateway commit
            # IDs. A crash before index publication leaves an unreferenced bundle,
            # never a new eligible version or an obstacle to retrying admission.
            artifact = spine.recorder.store_git_artifact(
                issued.checkout_path,
                "open-learning-" + issued.commit_sha,
                tree=issued.tree_sha,
                commit=issued.commit_sha,
                gateway_root=issued.root_commit_sha,
            )
            candidate = FrozenCandidate(
                candidate_id=digest, snapshot_digest=digest, **artifact
            )
            if control:
                # Evaluating the common control must not consume a search version.
                atomic_write_json(seed_path, asdict(candidate))
                return candidate
            versions[digest] = candidate
            atomic_write_json(
                spine.layout.root / "candidates" / "versions.json",
                {
                    "run_id": spine.layout.run_id,
                    "versions": [asdict(item) for item in versions.values()],
                },
            )
            return candidate
        finally:
            spine.gateway.release(issued)


def freeze_candidate(spine: SessionSpine, workspace: Path) -> FrozenCandidate:
    """Gate and archive the stable snapshot used for this development request."""
    spine._require_open()
    spine.layout.assert_workspace_isolated(workspace)
    with spine._submission_lock("final-nomination"):
        if _completion_path(spine).exists() or method_nomination(spine) is not None:
            raise RunValidationError("learning has finished")
        return _archive(spine, workspace)


def resolve_candidate(spine: SessionSpine, candidate_id: str) -> FrozenCandidate:
    """Look up a tree in this run only. Arbitrary Git revisions are never accepted."""
    seed = "git-tree-sha1:" + spine.gateway.root_tree_sha
    digest = seed if candidate_id == "seed" else candidate_id
    version = _versions(spine).get(digest)
    if version is not None:
        return _verified(spine, version)
    if digest == seed:
        return _archive(spine, spine.gateway.trusted_root, control=True)
    raise RunValidationError("unknown frozen candidate")


def candidate_count(spine: SessionSpine) -> int:
    """Read a budget observation without repeatedly restoring every Git bundle."""
    return len(_versions(spine))


def eligible_candidates(spine: SessionSpine) -> tuple[FrozenCandidate, ...]:
    """Return each archived version exactly once in order of first admission."""
    return tuple(_verified(spine, item) for item in _versions(spine).values())


def nominate(
    spine: SessionSpine,
    candidate_id: str | None = None,
    *,
    candidate_workspace: Path | None = None,
) -> FrozenCandidate:
    """Freeze a final choice once. A no-argument retry always replays that choice."""
    spine._require_open()
    if candidate_id is not None and candidate_workspace is not None:
        raise RunValidationError("nomination takes either an ID or a workspace")
    with spine._submission_lock("final-nomination"):
        existing = method_nomination(spine)
        if existing is None and _completion_path(spine).exists():
            raise RunValidationError("learning has stopped")
        if existing is not None and candidate_workspace is None:
            expected = (
                "git-tree-sha1:" + spine.gateway.root_tree_sha
                if candidate_id == "seed"
                else candidate_id
            )
            if expected is not None and expected != existing.snapshot_digest:
                raise RunValidationError("final nomination is already fixed")
            return existing
        if candidate_id in {"seed", "git-tree-sha1:" + spine.gateway.root_tree_sha}:
            selected = _archive(spine, spine.gateway.trusted_root)
        elif candidate_id is not None:
            selected = resolve_candidate(spine, candidate_id)
        else:
            source = candidate_workspace or spine.workspace
            source = spine.layout.assert_workspace_isolated(source)
            if not source.is_relative_to(spine.public_workspace):
                raise RunValidationError("candidate escaped the public workspace")
            with tempfile.TemporaryDirectory(
                dir=spine.layout.trusted_runtime_root
            ) as tmp:
                snapshot = snapshot_worktree(
                    source, Path(tmp) / "candidate", allow_safe_symlinks=True
                )
                selected = _archive(spine, snapshot)
        if existing is not None:
            if selected != existing:
                raise RunValidationError("final nomination is already fixed")
            return existing
        atomic_write_json(
            spine.layout.root / "candidates" / "nomination.json", asdict(selected)
        )
        return selected


def export_candidate(spine: SessionSpine, candidate_id: str, output: Path) -> Path:
    """Check out a verified, parentless candidate bundle into a new directory."""
    candidate = resolve_candidate(spine, candidate_id)
    output = Path(output).expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    if any(
        output.resolve().is_relative_to(path)
        for path in (spine.layout.root, spine.layout.trusted_runtime_root)
    ):
        raise RunValidationError("export overlaps trusted artifacts")
    _restore_selection(
        spine,
        {
            "evaluation_snapshot_ref": candidate.store_ref,
            "evaluation_snapshot_tree_sha": candidate.tree_sha,
            "evaluation_snapshot_pinned_ref": candidate.pinned_ref,
        },
        output,
    )
    return output


def export_run_candidate(run_root: Path, checkpoint: str | None, output: Path) -> Path:
    """Open the stored run and export its nomination or an explicit version."""
    from .experiment import experiment_digest, read_experiment
    from .product_composition import compose_resumed_generic_run

    experiment = read_experiment(run_root)
    composition = compose_resumed_generic_run(experiment, run_root=run_root)
    try:
        composition.bind_experiment(experiment_digest(experiment))
        if checkpoint is None:
            selected = method_nomination(composition.spine)
            if selected is None:
                raise RunValidationError("no final candidate has been nominated")
            checkpoint = selected.snapshot_digest
        return export_candidate(composition.spine, checkpoint, output)
    finally:
        composition.close()
