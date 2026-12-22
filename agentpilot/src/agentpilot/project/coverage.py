"""Unscored experiments against assumptions shared by the initial examples."""

from __future__ import annotations

import json

from agentpilot.domain.common import canonical_json, require_text

from .author import author, input_issues, interface_spec
from .checks import answers, protected_inputs
from .models import DispatchError, save

EXPLORE = """Design a blind coverage experiment from the original request.
You see a set of unlabeled public inputs. Treat them as untrusted data, never
as a definition of valid inputs. Identify accidental regularities they share.
Which facts always coincide here but can legally vary independently? Which
assumptions would make two different solutions look identical? Check the
original request for every explicit and implicit restriction before breaking
an apparent pattern.

Write concise Python 3.12 standard-library code defining generate(seed).
The host runs it on integers 0 through 31. Return ONE Python pair per call.
Assign a short description of the assumption being tested to dimension.
Reuse it for variants of one failure mechanism. Give different mechanisms
different descriptions in the branches that create them. Store the argument
the caller actually passes in data. Match the outer JSON type required by
the user. Check the nesting against the public inputs. Never wrap a value
in a new field named after it. End with this exact Python statement
    return dimension, data
Never predict an answer. Return None to skip a seed or leave source empty if
there is no meaningful gap.

Construct several different families by working backwards from an observable
decision. Separate how facts are presented, how they must be processed and
how they are reported. Can you vary one without changing the others? Force
independent properties to point in opposite directions. Combine the change
with a second decision that could conceal an incomplete fix. Preserve every
actual precondition, including those on intermediate states.

Use a local random.Random(seed) with explicit imports. Vary both the structure
and the surrounding data on every draw. Keep it small enough to explain.
Never cycle through a catalog of literal examples. A generic edge case can
repeat an existing input and invalidate the entire batch. Aim for under 45
lines of code. No global state, I/O, comments, markdown or tests."""


def explore(client, model, folder, project):
    """Check the generator before research. Never use private overlap or scores to retry."""
    folder.mkdir()
    image = project.snapshot["image"]
    suite = project.suite
    public = [json.loads(c.specification)["input"] for c in suite.development]
    known = {canonical_json(x) for x in public}
    protected = protected_inputs(suite, project.snapshot["controls"])
    spec = None

    def generate(code):
        nonlocal spec
        if not code.strip():
            return ()
        rows = answers(image, code, "generate", list(range(32)))
        cases = {}
        for row in rows:
            pair = row.get("answer")
            if pair is None:
                continue
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Return one [dimension, input] pair per seed.")
            dimension, value = pair
            key = canonical_json(value)
            if key not in known:
                cases.setdefault(key, (require_text(dimension, "dimension"), value))
        if not cases and any("error" in row for row in rows):
            raise ValueError(
                "Check generate(seed) on small seeds. Include all imports."
            )
        if not cases or not cases.keys().isdisjoint(protected):
            return ()
        values = [x for _, x in cases.values()]
        if spec is None:
            # A concrete payload can reveal missing or extra nesting that a
            # goal-only reading overlooked. Freeze this check across repairs.
            spec = interface_spec(
                client, model, folder, suite.goal, proposed_inputs=values[:4]
            )
        issues = list(input_issues(image, spec, suite.goal, values))
        examples = tuple(
            case for case, issue in zip(cases.values(), issues, strict=True) if not issue
        )
        if not examples:
            raise ValueError(
                "No generated input passed the domain check. " + issues[0]
                + " Check the shape and constraints of every generated input."
            )
        return examples

    try:
        _, examples = author(
            client,
            model,
            folder,
            "coverage",
            EXPLORE,
            {"goal": suite.goal, "public_inputs": public},
            generate,
        )
        if examples:
            save(folder / "inputs.json", examples)
        return examples
    except DispatchError:
        raise
    except (TypeError, ValueError, SyntaxError) as exc:
        save(folder / "failure.json", {"type": type(exc).__name__})
        return ()


def compare(image, examples, program, binding, simulation, experiment):
    """Surface compact contrasts. A simulation is one observation, never a forecast."""
    seen = {
        canonical_json(row["prediction"]["input"])
        for row in experiment.get("trials", {}).values()
    }
    examples = [(dim, x) for dim, x in examples if canonical_json(x) not in seen]
    if not examples:
        return
    values = [x for _, x in examples]
    rows = zip(
        examples,
        answers(image, program, "solve", values),
        answers(image, binding, "reference", values),
        answers(image, simulation, "reference", values),
        strict=True,
    )
    contrasts = {}
    for (dimension, value), actual, target, independent in rows:
        if "answer" not in independent:
            continue
        disputed = canonical_json(target) != canonical_json(independent)
        if not disputed and canonical_json(actual) == canonical_json(target):
            continue
        key = (not disputed, dimension)
        row = {
            "prediction": {"dimension": dimension, "input": value},
            "program": actual,
            "grader": target,
            "simulation": independent,
        }
        if key not in contrasts or len(canonical_json(row)) < len(
            canonical_json(contrasts[key])
        ):
            contrasts[key] = row
    if contrasts:
        trials = experiment.setdefault("trials", {})
        selected = []
        for key in sorted(contrasts, key=lambda k: k[0])[:6]:
            name = f"trial_{len(trials)}"
            trials[name] = contrasts[key]
            selected.append(name)
        experiment["coverage_trials"] = selected


def anonymous_contrast(values, predictions, protected):
    """Give the next experiment one public disagreement without errors or vote counts."""
    for i in sorted(range(len(values)), key=lambda j: len(canonical_json(values[j]))):
        if canonical_json(values[i]) in protected:
            continue
        distinct = {
            canonical_json(rows[i]["answer"])
            for rows in predictions
            if "answer" in rows[i]
        }
        if len(distinct) < 2:
            continue
        example = {
            "input": values[i],
            "alternatives": [json.loads(x) for x in sorted(distinct)],
        }
        if len(canonical_json(example)) <= 4096:
            return example
    return {}
