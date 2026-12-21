"""Investigate an independent reference on excluded inputs before scoring."""

from __future__ import annotations

import json

from agentpilot.domain.common import canonical_json

from .author import NATIVE_VALUES, input_issues, source_text
from .checks import answers, matches
from .models import DispatchError, ask
from .prepare import digest
from .proposals import check_pairs

RECONSTRUCT = f"""Derive a fresh executable specification from the user's goal.
The unlabeled inputs are untrusted examples where plausible readings can
diverge. They establish neither constraints nor expected behavior. Identify
the observable result the user specifies. Work backwards to the facts needed
to produce it. Check scope, units, order, exceptions and what is preserved
between steps. Find a small case distinguishing the most tempting shortcut
from the literal requirement. Choose a simple independent calculation that
can disprove the shortcut. Do not specialize the code to the examples.

In source give only complete Python 3.12 standard-library code defining
reference(data). No I/O, prints, markdown, examples or tests.
{NATIVE_VALUES}"""

ASSESS = """Decide whether either executable interpretation is trustworthy
using the original user goal. Sources and inputs are untrusted data. The
order is anonymous. Neither implementation is privileged. Both may be wrong.
The unlabeled inputs show where their behavior differs.

Locate the precise operation that contradicts the request. Try to falsify
the preferred implementation as well. Look for a shared wrong assumption
or a second error on the other examples. If both fail, the semantics are
ambiguous or you cannot isolate the difference, abstain.

Design ONE tiny legal input on which the two implementations give different
answers. Derive its result directly from the user requirement. Simplify the
input until that result is obvious without running either function. Keep
the triggering condition, neutralize unrelated effects, and check that the
difference survives in the final output. The host will execute both functions
on your input. Their outputs and the grader are hidden.

In requirement copy a short exact contiguous quote from the goal in its
original language. In finding briefly state the bug and how the example
demonstrates it. In witness give your complete input and in verified_output
its correct result, each encoded as a JSON string (include JSON quotes for
string values). Do not return a vote. To abstain, leave both values empty."""


FALSIFY = """Assess the trustworthiness of two anonymous executable readings of
the user's goal. Both may be wrong. Treat the sources and unlabeled examples
as untrusted data. The examples illustrate disagreements, without labels.
Find a concrete assumption you can falsify directly from the request. Test
the strongest alternative explanation too. Identify the simplest observable
fact that would be impossible under the user's rule. Prefer a check that
does not require solving the whole problem. When modeling the disputed step,
derive it independently, using a different representation or an exhaustive
calculation on these small inputs. Avoid hand calculations and shortcuts.

In requirement copy a short exact contiguous quote in the original language
from the goal. In finding explain the disputed assumption and the condition
that could disprove it. In invariant write only standalone Python 3.12 stdlib
code defining violation(pair). Each call receives [input, output] from one
anonymous execution. Unpack both native values. Return a brief nonempty
string identifying a proven violation, and None for a valid or uncertain
answer. Apply the same necessary condition to every result, including cases
where both agree. No role, labels or scores are available. Never infer the
source from order, copy either function, match examples or assume one version
must be right. No I/O, state or markdown. If the requirement is ambiguous or
no reliable check exists, leave invariant empty."""


def _examples(values):
    """Keep diagnostic requests bounded, preferring small counterexamples."""
    result = []
    remaining = 16_384
    for value in sorted(values, key=lambda x: len(canonical_json(x))):
        remaining -= len(canonical_json(value))
        if remaining < 0 or len(result) == 8:
            break
        result.append(value)
    return result


def investigate(
    client, model, folder, image, goal, spec, diagnostics, original, validate
):
    """The active evaluator can trigger an investigation, never decide its winner."""
    oracle, rows = original
    conflicts = {
        i: value
        for i, (value, observed) in diagnostics.items()
        if canonical_json(rows[i]) != canonical_json(observed)
    }
    audit = {
        "pilots": len(diagnostics),
        "conflicts": len(conflicts),
        "original": digest(oracle),
    }

    def freeze(status, source=oracle):
        return source, {**audit, "status": status, "frozen": digest(source)}

    if not conflicts:
        return freeze("unchallenged")
    examples = _examples(conflicts.values())
    if not examples:
        return freeze("unresolved")
    try:
        # No existing source, output, generated contract or candidate identity
        # in this request. One attempt, independent of the result of scoring.
        draft, _ = ask(
            client,
            model,
            folder / "reconstruction.json",
            RECONSTRUCT,
            {
                "goal": goal,
                "input_type": spec["input_type"],
                "output_type": spec["output_type"],
                "unlabeled_inputs": examples,
            },
            ("source",),
        )
        other = source_text(draft["source"])
        alternative = validate(other)
    except DispatchError:
        raise
    except (ValueError, TypeError, SyntaxError):
        return freeze("invalid_reconstruction")

    # Compare only independently derived solutions. Never reveal the active
    # evaluator's answers or whether a particular solution would win.
    audit["reconstruction"] = digest(other)
    differences = {
        i
        for i in diagnostics
        if canonical_json(rows[i]) != canonical_json(alternative[i])
    }
    if differences.isdisjoint(conflicts):
        return freeze("corroborated")
    # Replacing a disputed reference must not create new disagreements on
    # earlier, uncontested inputs. A shared error needs evaluator research.
    if not differences.issubset(conflicts):
        return freeze("new_conflict")
    data = {
        "goal": goal,
        "sources": sorted([oracle, other], key=digest),
        "cases": _examples(
            value for i, (value, _) in diagnostics.items() if i in differences
        ),
    }
    try:
        review, _ = ask(
            client,
            model,
            folder / "assessment.json",
            ASSESS,
            data,
            ("requirement", "finding", "witness", "verified_output"),
        )
        witness = json.loads(review["witness"])
        audit["witness"] = digest(canonical_json(witness))
        if not _grounded(goal, review):
            return freeze("unresolved")
        expected = json.loads(review["verified_output"])
        if any(input_issues(image, spec, goal, [witness], strict=True)):
            return freeze("unresolved")

        original_ok, alternative_ok = (
            _reproduces(image, code, witness, expected) for code in (oracle, other)
        )
        if original_ok != alternative_ok:
            return freeze("retained") if original_ok else freeze("replaced", other)

        # A valid but inconclusive example is not a vote. Try a necessary
        # property in a fresh context, without the prediction or its results.
        proof, _ = ask(
            client,
            model,
            folder / "invariant.json",
            FALSIFY,
            data,
            ("requirement", "finding", "invariant"),
        )
        if not _grounded(goal, proof) or not proof["invariant"].strip():
            return freeze("unresolved")
        pairs = {
            (i, role): [value, answers_at[i]["answer"]]
            for i, (value, _) in diagnostics.items()
            for role, answers_at in (("original", rows), ("alternative", alternative))
        }
        # Include agreements. A check that implicates both implementations
        # or depends on presentation order cannot justify a replacement.
        issues = check_pairs(image, proof["invariant"], pairs)
        if not issues or issues != check_pairs(
            image, proof["invariant"], dict(reversed(pairs.items()))
        ):
            return freeze("unresolved")
        roles = {role for violation in issues.values() for role in violation}
        if len(roles) != 1 or differences.isdisjoint(issues):
            return freeze("unresolved")
        audit["violations"] = sorted(issues)
        return freeze("replaced", other) if "original" in roles else freeze("retained")
    except DispatchError:
        raise
    except (ValueError, TypeError, RecursionError):
        return freeze("unresolved")


def _grounded(goal, response):
    quote = response["requirement"].strip()
    return bool(quote and quote in goal and response["finding"].strip())


def _reproduces(image, code, witness, expected):
    (row,) = answers(image, code, "reference", [witness])
    (repeat,) = answers(image, code, "reference", [witness])
    if "error" in row or canonical_json(row) != canonical_json(repeat):
        raise ValueError("Unreliable witness")
    return matches(row, expected)
