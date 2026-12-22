"""Compare measured edits publicly and retest inconclusive gains on new pairs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from agentpilot.evaluation import (
    AdmissionFate,
    AdmissionRule,
    PairedEvaluationEngine,
    PairedEvidence,
    UniformPairedEstimator,
    decide_admission,
)

from .checks import measure
from .evidence import Census, Measurements
from .prepare import digest
from .repository import Repository


@dataclass(frozen=True)
class Alternative:
    source: str
    action_id: str
    retestable: bool
    development_passes: tuple[str, ...] = ()
    valid_rejection: bool = False


def alternatives(project, batch, incumbent):
    """Offer edits from the last batch regardless of private scores or admission."""
    repo = Repository(project.root / "program")
    choices = {}
    seen = {incumbent}
    for action in batch.get("actions", ()):
        key = action.get("program")
        if not key or key in seen:
            continue
        source = repo.read(action["commit"])
        if digest(source) != key:
            raise ValueError("candidate differs from measured source")
        path = project.root / "execution" / action["id"] / "measurements.json"
        data = json.loads(path.read_text())
        if (
            data["child"] != action["commit"]
            or data["suite_id"] != batch["suite"]
            or data["outcome"]["action_id"] != action["id"]
        ):
            raise ValueError("candidate measurement provenance changed")
        seen.add(key)
        choices[f"candidate_{len(choices)}"] = Alternative(
            source,
            action["id"],
            weak_gain(data["outcome"]),
            tuple(key for key, case in data["development"].items() if case["passed"]),
            valid_rejection=valid_rejection(data["outcome"]),
        )
    return choices


def valid_rejection(outcome):
    """The edit was measured successfully, even if its labels were later corrected."""
    return (
        outcome["admission_fate"] == "rejected"
        and outcome.get("attribution") == "attributable"
        and outcome.get("validity") == "valid"
        and outcome.get("constraints_pass") is True
    )


def weak_gain(outcome):
    """Only a positive, inconclusive result can be retested on an extension."""
    return (
        valid_rejection(outcome)
        and (outcome.get("primary_delta_mean") or 0) > 0
        and (outcome.get("primary_delta_lower") or 0) < 0
    )


def reassess(image, prior, suite, incumbent, candidate):
    """One new admission decision on a frozen extension. No policy credit or old scores."""
    n = len(prior.tasks)
    if (
        not candidate.retestable
        or len(suite.tasks) <= n
        or suite.goal != prior.goal
        or suite.tasks[:n] != prior.tasks
    ):
        return None
    plan = Census(suite).plan(candidate.action_id)
    left, right = digest(incumbent), digest(candidate.source)
    rows = {
        left: measure(image, incumbent, suite.validation),
        right: measure(image, candidate.source, suite.validation),
    }
    summary = PairedEvaluationEngine(
        Measurements(rows), UniformPairedEstimator()
    ).evaluate(
        control_program_id=left,
        challenger_program_id=right,
        plan=plan,
        metric_direction="maximize",
    )
    estimate = summary.estimate
    evidence = PairedEvidence(
        estimate=estimate.primary_delta_mean if estimate else None,
        standard_error=estimate.primary_delta_standard_error if estimate else None,
        effective_sample_size=estimate.effective_sample_size if estimate else None,
        measured_blocks=summary.measured_blocks,
        expected_blocks=summary.expected_blocks,
        constraints_pass=summary.constraints_pass,
    )
    verdict = decide_admission(evidence, AdmissionRule())
    # More examples with no new evidence must not rehabilitate an old rejection.
    fresh_gain = sum(
        rows[right][t.task_id]["passed"] - rows[left][t.task_id]["passed"]
        for t in suite.tasks[n:]
    )
    return {
        "action": candidate.action_id,
        "plan": plan.plan_id,
        "incumbent": left,
        "program": right,
        "evidence": asdict(evidence),
        "lower": verdict.conservative_lower,
        "reason": verdict.reason,
        "fresh_gain": fresh_gain,
        "admitted": verdict.fate == AdmissionFate.ADMITTED and fresh_gain > 0,
    }
