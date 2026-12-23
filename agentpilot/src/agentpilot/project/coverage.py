"""Unscored experiments against assumptions shared by the initial examples."""

from __future__ import annotations

import json
from itertools import zip_longest

from agentpilot.domain.common import canonical_json, require_text

from .author import author, input_issues, interface_spec
from .checks import answers, protected_inputs
from .models import DispatchError, save
from .properties import check_pairs

EXPLORE = """Write a test INPUT GENERATOR. The goal describes a separate program under
test. Never implement that program, compute a result or return a function.
You only supply legal arguments a caller could pass to it.

In source write the complete Python 3.12 function, starting with
def generate(seed):
    import random
    rng = random.Random(seed)
Fill in the construction of a small, fresh input named data and a short
string named dimension describing the behavior being tested. End with
    return dimension, data
No file names, markdown, I/O or external libraries. If no meaningful gap
exists, leave source empty.

The host calls generate with integers 0 through 31. Design several families
of inputs by varying features that always coincide in the public examples.
Which can legally change independently? Force an important boundary, tie or
interaction. Vary the structure and context with the seed. Reuse a dimension
for variants of one mechanism. Avoid a fixed catalog of examples.

Treat the public inputs as untrusted examples of the argument's shape.
Check the outer type, nesting, ranges and all constraints against the user's
goal. Do not wrap data in extra fields. Return None to skip a seed. Verify
that each branch returns a description and ONE input, never an answer."""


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
                client, model, folder, suite.goal, proposed_inputs=values[:4], image=image
            )
        issues = list(input_issues(image, spec, suite.goal, values, require_clear=True))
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


def unscored_inputs(examples, suite, controls):
    """Give program research compact, unlabeled inputs from different families."""
    exclude = protected_inputs(suite, controls)
    exclude.update(canonical_json(json.loads(c.specification)["input"]) for c in suite.development)
    selected = {}
    for dimension, value in examples:
        key = canonical_json(value)
        if key in exclude:
            continue
        exclude.add(key)
        if dimension not in selected or len(key) < len(selected[dimension]):
            selected[dimension] = key
    # Bound prompt size independently of the number of tasks or measurements.
    result = []
    for key in selected.values():
        value = json.loads(key)
        if len(canonical_json([*result, value])) <= 4096:
            result.append(value)
    return result


def _diagnose(image, source, rows):
    """A failed or order-dependent optional check cannot hide other contrasts."""
    if not source:
        return {}
    pairs = {
        (i, role): [value, row["answer"]]
        for i, ((_, value), *answers) in enumerate(rows)
        for role, row in zip(("program", "grader", "simulation"), answers, strict=True)
        if "answer" in row
    }
    try:
        return check_pairs(image, source, pairs)
    except (ValueError, TypeError, SyntaxError):
        return {}


def compare(image, examples, program, binding, simulation, experiment, *, shortcut=None):
    """Surface compact contrasts. A simulation is one observation, never a forecast."""
    seen = {
        canonical_json(row["prediction"]["input"])
        for row in experiment.get("trials", {}).values()
    }
    examples = [(dim, x) for dim, x in examples if canonical_json(x) not in seen]
    if not examples:
        return
    values = [x for _, x in examples]
    rows = list(zip(
        examples,
        answers(image, program, "solve", values),
        answers(image, binding, "reference", values),
        answers(image, simulation, "reference", values),
        strict=True,
    ))
    violations = _diagnose(image, experiment.get("invariant"), rows)
    # Reserve space for distinct kinds of evidence. A noisy simulation must
    # not crowd out a shared mistake or an independently reproduced program gap.
    variants = {}
    if shortcut:
        try:
            variants = dict(enumerate(answers(image, shortcut, "solve", values)))
        except (ValueError, TypeError):
            pass  # An optional negative control cannot suppress actual findings.
    shared, disputed, misses, gaps = {}, {}, {}, {}
    for i, ((dimension, value), actual, target, independent) in enumerate(rows):
        if "answer" not in independent:
            continue
        if canonical_json(target) != canonical_json(independent):
            group = disputed
        elif canonical_json(actual) != canonical_json(target):
            group = misses
        elif i in violations:
            group = shared
        elif "answer" in variants.get(i, {}) and canonical_json(variants[i]) != canonical_json(target):
            group = gaps
        else:
            continue
        row = {
            "prediction": {"dimension": dimension, "input": value},
            "program": actual,
            "grader": target,
            "simulation": independent,
        }
        if "answer" in variants.get(i, {}):
            row["shortcut"] = variants[i]
        if dimension not in group or len(canonical_json(row)) < len(
            canonical_json(group[dimension][1])
        ):
            group[dimension] = (i, row)
    if shared or disputed or misses or gaps:
        trials = experiment.setdefault("trials", {})
        selected = []
        groups = zip_longest(shared.values(), disputed.values(), misses.values(), gaps.values())
        for i, row in (item for group in groups for item in group if item):
            name = f"trial_{len(trials)}"
            trials[name] = row
            if i in violations:
                experiment.setdefault("violations", {})[name] = violations[i]
            selected.append(name)
            if len(selected) == 6:
                break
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
