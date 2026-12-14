"""Calibrate open-ended checks between batches, before assigning product credit.

The adapter owns artifact isolation, independent model sessions and measurements.
This module owns the decision to admit a new check. No scoring recipe, particular
failure mode or task generator is built into that decision.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from agentpilot.domain.common import require_text, stable_id


@dataclass(frozen=True)
class Case:
    """One side of a task. The specification can be a serialized action plan."""

    task_id: str
    dimension: str
    specification: str


@dataclass(frozen=True)
class Task:
    """A criterion with two distinct cases, including their grading rules."""

    task_id: str
    dimension: str
    development: str
    validation: str

    def __post_init__(self) -> None:
        for name in ("task_id", "dimension", "development", "validation"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if self.development == self.validation:
            raise ValueError("development and validation must be distinct")


@dataclass(frozen=True)
class Suite:
    """Private to the evaluator. Use a new compatibility scope when suite_id changes."""

    goal: str
    tasks: tuple[Task, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "goal", require_text(self.goal, "goal"))
        tasks = tuple(self.tasks)
        if not tasks or not all(isinstance(t, Task) for t in tasks):
            raise ValueError("expected at least one task")
        if len({t.task_id for t in tasks}) != len(tasks):
            raise ValueError("task identifiers must be unique")
        development = {t.development for t in tasks}
        validation = {t.validation for t in tasks}
        if development & validation:
            raise ValueError("development and validation specifications overlap")
        object.__setattr__(self, "tasks", tasks)

    @property
    def suite_id(self) -> str:
        return stable_id("open-evaluation", self.goal, self.tasks)

    @property
    def development(self) -> tuple[Case, ...]:
        return tuple(Case(t.task_id, t.dimension, t.development) for t in self.tasks)

    @property
    def validation(self) -> tuple[Case, ...]:
        return tuple(Case(t.task_id, t.dimension, t.validation) for t in self.tasks)


class CalibrationAdapter(Protocol):
    """Use immutable version IDs and fresh contexts for each role.

    The judge should see anonymized observations. Never send private cases,
    validation failures or control identities to the designer or solver.
    """

    def design(
        self, goal: str, development: tuple[Case, ...], gap: str | None
    ) -> Sequence[Task]:
        """Design initial checks, or cover a confirmed gap in the existing goal."""
        ...

    def challenge(
        self, goal: str, incumbent: str, development: tuple[Case, ...]
    ) -> str | None:
        """Produce a plausible worse version, or abstain. Keep the original intact."""
        ...

    def review(self, goal: str, incumbent: str, challenger: str) -> str | None:
        """Independently identify an observable regression, or abstain."""
        ...

    def evaluate(self, version: str, cases: tuple[Case, ...]) -> Mapping[str, bool]:
        """Return one verdict per task. Raise on missing evidence or runner errors."""
        ...


class Outcome(str, Enum):
    ABSTAINED = "abstained"
    DUPLICATE = "duplicate"
    COVERED = "covered"
    UNCONFIRMED = "unconfirmed"
    REJECTED = "rejected"
    EXTENDED = "extended"


@dataclass(frozen=True)
class Attempt:
    """Private calibration evidence. A control never becomes a solver candidate."""

    challenger: str | None
    outcome: Outcome
    added: tuple[str, ...] = ()
    drafts: int = 0


@dataclass(frozen=True)
class Calibration:
    suite: Suite
    saturated: bool
    attempts: tuple[Attempt, ...]

    @property
    def has_unresolved_gaps(self) -> bool:
        """A confirmed gap failed calibration, even if every active task passed."""
        return any(a.outcome is Outcome.REJECTED for a in self.attempts)


def _failures(
    adapter: CalibrationAdapter, version: str, cases: tuple[Case, ...]
) -> frozenset[str]:
    rows = adapter.evaluate(version, cases)
    if (
        not isinstance(rows, Mapping)
        or set(rows) != {c.task_id for c in cases}
        or any(type(value) is not bool for value in rows.values())
    ):
        raise ValueError("expected exactly one Boolean verdict per task")
    return frozenset(key for key, passed in rows.items() if not passed)


def _check_extension(
    adapter: CalibrationAdapter,
    cases: tuple[Case, ...],
    positives: tuple[str, ...],
    challenger: str,
    prior_failures: frozenset[str],
    added: frozenset[str],
) -> str | None:
    """Remeasure the cumulative suite, including the previously frozen tasks."""
    references = [_failures(adapter, ref, cases) for ref in positives]
    degraded = _failures(adapter, challenger, cases)
    if (
        any(failed - added for failed in references)
        or degraded - added != prior_failures
    ):
        raise ValueError("an existing verdict changed during calibration")
    if any(references):
        return (
            "A valid solution failed. Test one observable capability implied by "
            "the goal. Remove extra constraints and particulars introduced only "
            "by the test. The same artifact must work in both scenarios."
        )
    if not added.issubset(degraded):
        return "A weaker solution passed. Test the observable consequence of the gap."
    return None


def calibrate_evaluation(
    goal: str,
    incumbent: str,
    adapter: CalibrationAdapter,
    *,
    suite: Suite | None = None,
    max_challenges: int = 1,
    max_revisions: int = 0,
    positive_controls: Sequence[str] = (),
) -> Calibration:
    """Test saturation with bounded, independent counterexamples.

    Call at a batch boundary. With no suite, the only product specification
    is the goal. If either side has failures the solver still has work to do.
    Otherwise, challenge the current checks. Only admit an extension if every
    new task distinguishes the same confirmed regression on *both* sides.
    Optional equivalent versions must pass all old and new checks.
    Only development failures permit bounded revisions. The first successful
    development proposal is frozen for one validation attempt.

    Saturation describes measured task coverage only. A successful extension
    does not constitute a solver win or an Effectiveness observation.
    """
    goal = require_text(goal, "goal")
    incumbent = require_text(incumbent, "incumbent")
    for budget in (max_challenges, max_revisions):
        if type(budget) is not int or budget < 0:
            raise ValueError("calibration budgets must be nonnegative integers")
    if isinstance(positive_controls, str):
        raise TypeError("expected a sequence of control IDs")
    positives = (incumbent,) + tuple(
        require_text(v, "positive_control") for v in positive_controls
    )
    if len(set(positives)) != len(positives):
        raise ValueError("positive control IDs must be distinct")
    if suite is None:
        suite = Suite(goal, tuple(adapter.design(goal, (), None)))
    elif suite.goal != goal:
        raise ValueError("suite belongs to another goal")

    for version in positives:
        dev = _failures(adapter, version, suite.development)
        val = _failures(adapter, version, suite.validation)
        if dev or val:
            if version == incumbent:
                return Calibration(suite, False, ())
            raise ValueError("positive control failed the existing suite")

    attempts: list[Attempt] = []
    seen = set(positives)
    for _ in range(max_challenges):
        challenger = adapter.challenge(goal, incumbent, suite.development)
        if challenger is None:
            attempts.append(Attempt(None, Outcome.ABSTAINED))
            break
        challenger = require_text(challenger, "challenger")
        if challenger in seen:
            attempts.append(Attempt(challenger, Outcome.DUPLICATE))
            continue
        seen.add(challenger)
        dev = _failures(adapter, challenger, suite.development)
        val = _failures(adapter, challenger, suite.validation)
        if dev & val:
            attempts.append(Attempt(challenger, Outcome.COVERED))
            continue
        gap = adapter.review(goal, incumbent, challenger)
        if gap is None:
            attempts.append(Attempt(challenger, Outcome.UNCONFIRMED))
            continue
        gap = require_text(gap, "gap")
        feedback = gap
        accepted = ()
        for draft in range(1, max_revisions + 2):
            additions = tuple(adapter.design(goal, suite.development, feedback))
            if not additions:
                break
            proposed = Suite(goal, suite.tasks + additions)
            ids = frozenset(task.task_id for task in additions)
            problem = _check_extension(
                adapter, proposed.development, positives, challenger, dev, ids
            )
            if problem:
                feedback = f"{gap}\nDevelopment feedback: {problem}"
                continue
            if _check_extension(
                adapter, proposed.validation, positives, challenger, val, ids
            ):
                break
            suite = proposed
            accepted = tuple(task.task_id for task in additions)
            break
        outcome = Outcome.EXTENDED if accepted else Outcome.REJECTED
        attempts.append(Attempt(challenger, outcome, accepted, draft))

    return Calibration(suite, True, tuple(attempts))
