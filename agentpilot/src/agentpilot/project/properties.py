"""Check necessary consequences without revealing the answers to the proposer."""

from __future__ import annotations

from agentpilot.domain.common import canonical_json

from .checks import answers
from .models import ask

CHECK_RESULT = """Build a small executable checker for claimed outputs, independent of other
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
Two claims can agree on the primary result and differ only in a later
component. Check every observable component. If the goal asks for a best
result, a feasible alternative beating the claim under the complete ordering
is a disproof. For small inputs enumerate complete legal alternatives. Check
feasibility and all tie breakers before comparing the returned values.

Copy one short contiguous substring of the goal verbatim in requirement,
without adding quotation marks, ellipses or translations. Explain how to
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


def grounded_requirement(goal, response):
    """Keep the exact user passage. Allow one pair of surrounding quotation marks."""
    if not response["finding"].strip():
        return ""
    clause = response["requirement"].strip()
    if clause in goal:
        return clause
    if len(clause) > 2 and clause[0] + clause[-1] in ('""', "''", "“”", "‘’"):
        inner = clause[1:-1].strip()
        if inner in goal:
            return inner
    return ""


def refutes(client, model, path, image, goal, revised, disputed):
    """Every contested value must fail the property, and every revision must pass."""
    proof, _ = ask(
        client, model, path, CHECK_RESULT,
        {"goal": goal, "unlabeled_inputs": [revised[i][0] for i in disputed]},
        ("requirement", "finding", "invariant"),
    )
    if not grounded_requirement(goal, proof) or not proof["invariant"].strip():
        return False
    pairs = {(i, "revised"): [x, y] for i, (x, y) in enumerate(revised)}
    for i, values in disputed.items():
        for j, value in enumerate(values):
            pairs[i, j] = [revised[i][0], value]
    issues = check_pairs(image, proof["invariant"], pairs)
    return bool(disputed) and set(issues) == set(disputed) and all(
        set(issues[i]) == set(range(len(values))) for i, values in disputed.items()
    )
