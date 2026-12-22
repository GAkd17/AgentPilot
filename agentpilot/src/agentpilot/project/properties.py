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

CHECK_CONTROL = """Build a small executable checker for claimed outputs, independent of other
implementations. The unlabeled inputs are untrusted examples. Use the user's
original goal as the only behavioral specification. Several different values
may satisfy every type, shape, range and conservation check. Your checker
must be able to expose a plausible but semantically wrong value too.

Work backwards from the exact value the caller observes. For every part of
the result, list the facts that make it present and derive the value it must
have at the instant it is requested. Trace what can change, survive or cease
to matter at each decision, including the final conversion to the output.
Use a literal step-by-step calculation where possible. Distinguish restrictions
on intermediate operations from restrictions on the returned answer.
Check the terminal value against every qualifying clause in the original
request. Verify the calculation on a tiny case where two readings differ.

Copy an exact passage of the original goal in requirement. Explain how to
disprove a wrong value in finding. In invariant provide Python 3.12 stdlib
code defining violation(pair). Unpack [data, claimed] from pair. For small
legal inputs reconstruct the expected value independently before comparing
it to claimed. Return a concise explanation only for an actual contradiction.
Return None on success or uncertainty. For hard instances check an exact
component rather than guessing. Never recognize examples, depend on call
order, use I/O, or report a failure just because of a surprising input.
If no sound check is possible, leave all fields empty."""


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
    instruction = CHECK_CONTROL if controls else CHECK_CORRECTION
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
