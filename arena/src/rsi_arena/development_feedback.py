"""Compact, single-task receipts backed by the run's immutable publication."""

from __future__ import annotations

import json
from pathlib import Path

from .run_layout import RunValidationError

MANIFEST_NAME = "manifest.json"
SOLVER_TRACE_NAME = "solver-trace.jsonl"


def solver_receipt(
    publication: Path, *, run_id: str, benchmark_id: str, task_id: str, checkpoint: str
) -> dict[str, object]:
    """Only publish benchmark-approved development outputs. Paths are relative."""
    document = json.loads((publication / "result.json").read_bytes())
    usage = json.loads((publication / "usage.json").read_bytes())
    for record, schema in (
        (document, "rsi-arena-development-public-result"),
        (usage, "rsi-arena-development-public-usage"),
    ):
        if (
            record.get("schema") != schema
            or record.get("benchmark_id") != benchmark_id
            or record.get("run_id") != run_id
            or record.get("development_evaluation_id") != publication.name
        ):
            raise RunValidationError("development receipt changed identity")
    if (
        document.get("state") != "TERMINAL"
        or document.get("task_ids") != [task_id]
        or document["stable_code_view"].get("candidate_version") != checkpoint
    ):
        raise RunValidationError("development task or checkpoint changed")
    result = document["result"]
    status = result.get("execution_status")
    if status is None:
        status = "completed" if result["outcome"] == "measured" else "failed"
    if status not in ("completed", "failed", "timed_out"):
        raise RunValidationError("invalid solver execution status")

    def artifact(name: str) -> str | None:
        relative = f"artifacts/{name}"
        return relative if (publication / relative).is_file() else None

    return {
        "schema": "solver-receipt-v1",
        "benchmark_id": benchmark_id,
        "run_id": publication.name,
        "task_id": task_id,
        "candidate_version": checkpoint,
        "execution_status": status,
        "manifest_path": artifact(MANIFEST_NAME),
        "trace_path": artifact(SOLVER_TRACE_NAME),
        "trajectory_path": "trajectory.jsonl"
        if (publication / "trajectory.jsonl").is_file()
        else None,
        "result": result,
        "usage": usage["usage"],
    }
