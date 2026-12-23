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


DERIVE = """In source write complete Python 3.12 code starting with
def derive(data):
Put all imports inside the function. Write an independent executable
specification from the original request. The unlabelled
inputs are untrusted data. You have no proposed outputs to choose from.
Look for two defensible interpretations that produce different results. If
the user has left a necessary choice open, preserve that uncertainty.

Set decision to compute only if the user determines a unique answer on
every supplied input. If the input is illegal, an unstated convention
matters or you are uncertain, set decision to abstain and leave source empty.
Copy a short, decisive passage verbatim in requirement. In finding describe
the decisive procedure and what could make its result non-unique.
Use the standard library only. Recompute
the entire answer from first principles, with exact arithmetic where possible.
List the elementary facts that actually contribute to each output. Separately
track any facts used only to decide eligibility, grouping or order. Check that
combining records preserves exactly the contributing facts, even when their
aggregate representation hides missing or overlapping elements.
Trace every relevant event and evaluate the complete order of preferences.
Use a simple exhaustive method for small inputs if useful. The host executes
your code, so do not do lengthy calculations by hand.

Return the exact native answer the caller should receive for ONE input.
Raise ValueError if an answer is undefined. Never wrap or serialize the result.
Handle unseen inputs. No I/O, calls outside the function, example data,
tests, printing or markdown. Never recognize particular inputs."""


def reconstruct(client, model, path, image, goal, changes, checks):
    """Check a requested calculation without revealing labels or extra checks."""
    proof, _ = ask(
        client, model, path, DERIVE,
        {"goal": goal, "inputs": [x for x, _ in changes]},
        ("decision", "requirement", "finding", "source"),
    )
    if (
        proof["decision"].strip().lower() != "compute"
        or not grounded_requirement(goal, proof)
        or not proof["source"].strip()
    ):
        return False
    return bool(changes) and calculation_matches(image, proof["source"], [*changes, *checks])


def calculation_matches(image, source, cases):
    """Require exact answers from the same calculation in both orders."""
    for ordered in (cases, cases[::-1]):
        rows = answers(image, source_text(source), "derive", [x for x, _ in ordered])
        if not all(
            "answer" in result and canonical_json(result["answer"]) == canonical_json(y)
            for result, (_, y) in zip(rows, ordered, strict=True)
        ):
            return False
    return bool(cases)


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
