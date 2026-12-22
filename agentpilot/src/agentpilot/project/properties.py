"""Check necessary consequences without revealing the answers to the proposer."""

from __future__ import annotations

from agentpilot.domain.common import canonical_json

from .checks import answers
from .models import ask

CHECK_CORRECTION = """Derive a necessary property of the requested outputs from
the original goal alone. Manual calculations on the unlabeled public examples
may be unreliable. You do not know the answers or which result was challenged.
Identify the first observable decision where a plausible reading could go wrong.

In requirement copy an exact passage of the goal. Explain the property and its
preconditions in finding. In invariant write Python 3.12 standard-library code
defining violation(pair). Given one [input, output], return a short explanation
only when that output contradicts the requirement. Return None for valid or
inconclusive results. Verify a necessary consequence directly, using the input
and the claimed result. Replay the relevant local decisions when needed.
The property must generalize to unseen inputs. Never match examples, rely on
call order or use I/O. Abstain with empty fields if interpretation is uncertain."""


def source_text(source):
    lines = source.strip().splitlines()
    if len(lines) >= 3 and lines[0] in ("```python", "```") and lines[-1] == "```":
        return "\n".join(lines[1:-1]) + "\n"
    if len(lines) > 1 and lines[0].strip().lower() in ("python", "python3"):
        return "\n".join(lines[1:]) + "\n"
    return source


def check_pairs(image, source, pairs, *, mode="violation"):
    """Only report findings reproducible on anonymous pairs in both orders."""
    issues = _check_pairs(image, source, pairs, mode)
    if issues and issues != _check_pairs(image, source, dict(reversed(pairs.items())), mode):
        raise ValueError("Unstable property")
    return issues


def _check_pairs(image, source, pairs, mode):
    # Equal observations get the same diagnostic, including coincident errors.
    unique = {canonical_json(pair): pair for pair in pairs.values()}
    results = answers(image, source_text(source), mode, list(unique.values()))
    issues = {}
    for key, row in zip(unique, results, strict=True):
        if "error" in row or not isinstance(row["answer"], (str, type(None))):
            raise ValueError("invalid diagnostic")
        if row["answer"]:
            issues[key] = row["answer"][:300]
    violations = {}
    for (key, role), pair in pairs.items():
        if reason := issues.get(canonical_json(pair)):
            violations.setdefault(key, {})[role] = reason
    return violations


def refutes(client, model, path, image, goal, revised, disputed, *, controls=False):
    """Every contested value must fail the property, and every revision must pass."""
    instruction = CHECK_CORRECTION
    if controls:
        instruction += """
Several different wrong answers are possible. A structural check alone
can accept a wrong result of the right shape. Derive necessary facts about
the contents independently from the input. Check both the structure and
those facts, including what must remain unchanged. Use the smallest direct
calculation that can falsify a plausible value. Abstain when uncertain."""
    proof, _ = ask(
        client, model, path, instruction,
        {"goal": goal, "unlabeled_inputs": [revised[i][0] for i in disputed]},
        ("requirement", "finding", "invariant"),
    )
    clause = proof["requirement"].strip()
    if not (
        clause and clause in goal and proof["finding"].strip() and proof["invariant"].strip()
    ):
        return False
    pairs = {(i, "revised"): [x, y] for i, (x, y) in enumerate(revised)}
    for i, values in disputed.items():
        for j, value in enumerate(values):
            pairs[i, j] = [revised[i][0], value]
    issues = check_pairs(image, proof["invariant"], pairs)
    return bool(disputed) and set(issues) == set(disputed) and all(
        set(issues[i]) == set(range(len(values))) for i, values in disputed.items()
    )
