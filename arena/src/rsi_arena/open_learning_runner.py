"""Open-learning session boundary and durable terminal decision."""

from __future__ import annotations

import fcntl
import hashlib
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

from rsi_arena.agentic import ArenaAgenticRunner
from rsi_arena.development_feedback import solver_receipt
from rsi_arena.dto import (
    ArenaProtocolError,
    ArenaRequest,
    ArenaResponse,
    DevelopmentResult,
    bounded_opaque_id,
)
from rsi_arena.experiment import read_experiment
from rsi_arena.nomination import candidate_count, freeze_candidate, nominate
from rsi_arena.open_learning import (
    LearningCompletion,
    learning_completion,
    open_learning_profile,
)
from rsi_arena.run_layout import (
    RunLayout,
    RunValidationError,
    _verify_candidate_artifact,
    atomic_write_json,
    read_jsonl,
)
from rsi_arena.service import ArenaService

TASK_COMMANDS = (
    "Use rsi-arena run BENCHMARK TASK_ID --request-key KEY to execute your selected training task. "
    "Reuse the key to recover the same run, or give a new key for a fresh trial. "
    "Inspect its artifacts, traces and usage with rsi-arena feedback BENCHMARK RUN_ID. "
    "Paths are relative to evidence_path under the workspace. "
    "Call rsi-arena finish to select the current workspace, or rsi-arena finish CHECKPOINT "
    "to select a frozen solver, then exit."
)


def _completion_path(layout_root: Path) -> Path:
    return layout_root / "results" / "learning-completion.json"


def _read_completion(path: Path) -> LearningCompletion | None:
    try:
        record = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    try:
        normalized = learning_completion(
            record["completion_reason"],
            selected_checkpoint=record["selected_checkpoint"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise RunValidationError("invalid learning completion record") from exc
    if record != normalized:
        raise RunValidationError("invalid learning completion record")
    return normalized


def _decide(
    layout: RunLayout, make_decision: Callable[[], LearningCompletion] | None = None
) -> LearningCompletion:
    path = _completion_path(layout.root)
    # The operator and Judge can finish concurrently or retry after an interrupted reply.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = _read_completion(path)
        if existing is not None:
            return existing
        # Nomination is the first durable side of finish. If the process died before
        # writing completion, its choice also wins over a later operator stop.
        nomination = layout.root / "candidates" / "nomination.json"
        if nomination.exists():
            candidate = json.loads(nomination.read_bytes())
            _verify_candidate_artifact(layout, candidate)
            decision = learning_completion(
                "judge_finish", selected_checkpoint=candidate["snapshot_digest"]
            )
        elif make_decision is not None:
            decision = make_decision()
        else:
            raise RunValidationError(
                "open-learning nomination disappeared during recovery"
            )
        atomic_write_json(path, decision)
        return decision


def stop_open_learning(run_root: Path) -> LearningCompletion:
    from rsi_arena.projection import open_run_replay

    replay, experiment, _ = open_run_replay(run_root)
    if not open_learning_profile(experiment):
        raise ValueError("baseline stop requires an open-learning run")
    return _decide(
        replay.layout,
        lambda: learning_completion("user_stop", selected_checkpoint=None),
    )


class OpenLearningRunner(ArenaAgenticRunner):
    def __init__(self, service: ArenaService) -> None:
        self.layout = service.layout
        super().__init__(service, request_service=self)
        self._completion_path = _completion_path(service.layout.root)
        self._requests = self.layout.root / "learning" / "requests"
        # The composition already holds the run writer lock. Serialize solver
        # admissions and finish, while keeping operator stop independent.
        self._lock = threading.Lock()

    @property
    def training_manifests(self) -> dict[str, Path]:
        return {
            name: owner.mirror_root / "manifest.json"
            for name, owner in self.session_spine.developments.items()
        }

    @property
    def learning_decision(self) -> LearningCompletion | None:
        decision = _read_completion(self._completion_path)
        if (
            decision is None
            and (self.layout.root / "candidates/nomination.json").exists()
        ):
            # Nominations are immutable. The locked read recovers a crash between
            # the two publications, even when the next action is just a resume.
            return _decide(self.layout)
        return decision

    def budget_observations(self, wall_target: float | None) -> dict[str, object]:
        manifest = json.loads((self.layout.root / "run-manifest.json").read_bytes())
        path = Path(manifest["arena_experiment"]["path"])
        targets = read_experiment(path.parent)["arena"]
        tokens = _token_observations(self.layout)
        candidates = candidate_count(self.session_spine)
        rollouts = sum(1 for _ in self._requests.glob("development-evaluation-*.json"))
        try:
            end = self._completion_path.stat().st_mtime
        except FileNotFoundError:
            end = time.time()
        values = {
            "candidates": (targets.get("candidate_cap"), candidates),
            "rollouts": (targets.get("rollout_cap"), rollouts),
            "tokens": (targets.get("token_cap"), tokens["observed"]),
            "wall_seconds": (wall_target, max(0, end - manifest["created_at"])),
        }
        observations = {
            key: {
                "target": target,
                "observed": observed,
                "over_target": None
                if target is None or observed is None
                else max(0, observed - target),
            }
            for key, (target, observed) in values.items()
        }
        observations["tokens"].update(tokens)
        return observations

    def install(self, bin_dir, ipc_dir, *, guest_ipc_dir=None):
        return super().install(
            bin_dir, ipc_dir, guest_ipc_dir=guest_ipc_dir, open_learning=True
        )

    def handle_request(self, request: ArenaRequest) -> ArenaResponse:
        try:
            with self._lock:
                result = self._dispatch(request)
            try:
                return ArenaResponse.success(
                    request.request_id, state="TERMINAL", result=result
                )
            except ArenaProtocolError:
                if result.get("schema") != "solver-receipt-v1":
                    raise
                # Full benchmark payloads and usage can be much larger than the
                # wire limit. Preserve identity and point the Judge to the files.
                result["result"] = {
                    k: result["result"][k]
                    for k in ("score", "outcome")
                    if k in result["result"]
                }
                result["usage"] = {}
                result["truncated"] = True
                return ArenaResponse.success(
                    request.request_id, state="TERMINAL", result=result
                )
        except (ValueError, RunValidationError) as exc:
            return ArenaResponse.failure(
                request.request_id, kind="protocol_error", summary=str(exc)[:2048]
            )
        except (OSError, RuntimeError):
            # Do not forward host paths or provider errors to the optimizer.
            return ArenaResponse.failure(
                request.request_id,
                kind="execution_error",
                summary="learning operation failed",
            )

    def _dispatch(self, request: ArenaRequest) -> dict[str, object]:
        fields = request.payload
        if request.op == "context" and not fields:
            return {
                "profile": "open_learning",
                "training_manifests": {
                    name: self._relative(path)
                    for name, path in self.training_manifests.items()
                },
                "learning_decision": self.learning_decision,
            }
        if request.op == "learning.finish" and set(fields) <= {"checkpoint"}:
            checkpoint = fields.get("checkpoint")
            if checkpoint is not None:
                checkpoint = bounded_opaque_id(checkpoint, "checkpoint")
            return dict(self._finish(checkpoint))
        if request.op == "learning.run" and set(fields) == {
            "benchmark_id",
            "task_id",
            "request_key",
        }:
            return self._run(
                bounded_opaque_id(fields["benchmark_id"], "benchmark_id"),
                bounded_opaque_id(fields["task_id"], "task_id"),
                bounded_opaque_id(fields["request_key"], "request_key"),
            )
        if request.op == "learning.feedback" and set(fields) == {
            "benchmark_id",
            "run_id",
        }:
            return self._feedback(
                bounded_opaque_id(fields["benchmark_id"], "benchmark_id"),
                bounded_opaque_id(fields["run_id"], "run_id"),
            )
        raise ValueError("invalid request or operation unavailable in open learning")

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.service.public_workspace).as_posix()

    def _owner(self, benchmark_id: str):
        owner = self.session_spine.developments.get(benchmark_id)
        if owner is None:
            raise ValueError("unknown training benchmark")
        return owner

    def _run(self, benchmark_id: str, task_id: str, key: str) -> dict[str, object]:
        owner = self._owner(benchmark_id)
        if task_id not in owner.frozen_task_ids:
            raise ValueError("unknown training task")
        digest = hashlib.sha256(f"{self.layout.run_id}\0{key}".encode()).hexdigest()
        evaluation_id = f"development-evaluation-{digest[:32]}"
        path = self._requests / f"{evaluation_id}.json"
        if path.exists():
            record = json.loads(path.read_bytes())
            if (record["benchmark_id"], record["task_id"], record["key_digest"]) != (
                benchmark_id,
                task_id,
                digest,
            ):
                raise ValueError("request key already belongs to another task")
            return self._feedback(benchmark_id, evaluation_id)
        if self.learning_decision is not None:
            raise ValueError("learning has finished")

        def admit(view: Path) -> str:
            candidate = freeze_candidate(self.session_spine, view)
            # Persist before invoking a potentially billable solver. If interrupted
            # before publication, never silently spend twice on a retry.
            atomic_write_json(
                path,
                {
                    "key_digest": digest,
                    "benchmark_id": benchmark_id,
                    "task_id": task_id,
                    "checkpoint": candidate.snapshot_digest,
                },
            )
            return candidate.snapshot_digest

        owner.run_learning_task(task_id, evaluation_id, admit)
        return self._feedback(benchmark_id, evaluation_id)

    def _feedback(self, benchmark_id: str, evaluation_id: str) -> dict[str, object]:
        owner = self._owner(benchmark_id)
        publication = owner.learning_publication(evaluation_id)
        path = self._requests / f"{evaluation_id}.json"
        if not path.exists():
            raise ValueError("unknown training run")
        record = json.loads(path.read_bytes())
        if record["benchmark_id"] != benchmark_id:
            raise ValueError("training run belongs to another benchmark")
        if not publication.exists():
            raise ValueError(
                "no terminal receipt for this trial, use a new key for a fresh trial"
            )
        receipt = solver_receipt(
            publication,
            run_id=self.layout.run_id,
            benchmark_id=benchmark_id,
            task_id=record["task_id"],
            checkpoint=record["checkpoint"],
        )
        receipt["evidence_path"] = self._relative(
            owner.mirror_root / "evaluations" / evaluation_id
        )
        return receipt

    def _finish(self, checkpoint: str | None) -> LearningCompletion:
        def select() -> LearningCompletion:
            selected = nominate(self.session_spine, checkpoint)
            return learning_completion(
                "judge_finish", selected_checkpoint=selected.snapshot_digest
            )

        expected = checkpoint
        if checkpoint == "seed":
            expected = "git-tree-sha1:" + self.session_spine.gateway.root_tree_sha
        if expected is not None:
            learning_completion("judge_finish", selected_checkpoint=expected)
        decision = _decide(self.layout, select)
        if (
            decision["completion_reason"] == "judge_finish"
            and expected is not None
            and decision["selected_checkpoint"] != expected
        ):
            raise ValueError("learning has already selected a different checkpoint")
        return decision

    def record_response_published(
        self, request: ArenaRequest, response: ArenaResponse
    ) -> None:
        if not response.ok or request.op not in {"learning.run", "learning.feedback"}:
            return
        receipt = response.result
        self._owner(receipt["benchmark_id"]).record_public_response_delivered(
            DevelopmentResult(
                receipt["result"]["outcome"],
                receipt["run_id"],
                receipt["evidence_path"],
            ),
            rendered=json.dumps(dict(receipt), sort_keys=True, separators=(",", ":")),
            response_fields=tuple(sorted(receipt)),
            channel="open-learning",
            recipient="optimizer",
        )


def _token_observations(layout: RunLayout) -> dict[str, object]:
    """Count only search and development calls, excluding final evaluation."""
    roles = {
        "coding": "optimizer",
        "proposer/meta": "optimizer",
        "solver-agent": "harness",
        "verifier/judge": "benchmark_judge",
    }
    by_role = {}
    partial = False
    for row in read_jsonl(layout.root / "usage.jsonl"):
        if (
            row.get("spend_kind") != "search"
            and row.get("usage_scope") != "development"
        ):
            continue
        inputs, outputs = row.get("input_tokens"), row.get("output_tokens")
        if inputs is None or outputs is None or row.get("token_status") != "reported":
            partial = True
        if inputs is None and outputs is None:
            continue
        sources = by_role.setdefault(roles[row["role"]], {})
        source = row.get("token_source") or "unknown"
        sources[source] = sources.get(source, 0) + (inputs or 0) + (outputs or 0)
    return {
        "observed": sum(sum(sources.values()) for sources in by_role.values())
        if by_role
        else None,
        "coverage": "unknown"
        if not by_role
        else "lower_bound"
        if partial
        else "complete",
        "by_role": by_role,
    }
