# Write a missing task adapter

The current host owns preparation, including the adapter. First look for a compatible
binding, user code, data, tests and evaluator. Preserve supplied files and their semantics.
If only the goal is available, find a suitable starting point or build a useful first
implementation. Do not plant a bug to demonstrate improvement. State any assumptions
about inputs and outputs. Use a separate workspace for new files.

## Deterministic Python tasks

Use this shortcut when the real deliverable can be a single Python 3.12 standard-library
module with a deterministic JSON interface and one correct JSON result per input.
It needs Git, Docker and a local `python:3.12-slim-bookworm` image. It creates a private
Git repository and candidate commits inside the output directory. Respect any restrictions
on commits, containers and model access. OpenRouter runs require the `openai` extra,
`OPENROUTER_API_KEY` and an authorized model supporting structured outputs.

Write the two files yourself using normal editing tools. Reuse matching files unchanged.

* `solution.py` exposes `solve(data)` and returns a JSON value.
* `adapter.py` defines a public `CONTRACT` string explaining the interface, and
  `reference(data)` computes the expected output independently of the program.
* In the adapter, `tasks()` returns a list of triples
  `(dimension, development_input, comparison_input)`. Use at least two pairs.
  Cover each requirement and plausible interactions. Pick the count from the coverage
  needed. Vary concrete inputs within every pair and across the suite.
  Reuse a dimension for variants of the same failure mechanism.
* `controls()` returns triples `(input, known_correct_output, plausible_wrong_output)`.
  Work these out independently. Include a realistic regression. Use native JSON values
  with string keys, deterministic ordering and finite numbers. Avoid external state.
  The grader compares canonical JSON, including types and array order.

Run the installed launcher with the following arguments. Substitute the actual paths,
goal, and configured model. With both files this preparation makes no provider calls.

```text
project prepare --goal "user goal" --program solution.py --adapter adapter.py --model MODEL --output /fresh/task
```

Inspect `PREPARATION.md` and `evaluation/snapshot.json`. Check the public interface,
reference behavior against known answers, meaningful coverage, repeated development
measurements and a plausible negative control. Diagnose failures and repair the
adapter or setup before handoff. Keep comparison inputs, answers and evaluator source
out of the solver and proposer. Never tune to private results. All-visible passes call
for additional independent challenges when justified by the goal.

Continue with [the core runner](formal.md#custom-core-adapter) using the generated
`runtime.toml`. Verify the worker completed, a candidate commit exists and both versions
were measured on the same cases. Check the observation and policy result. A batch can
update policy after a rejected attempt. Inspect `execution/*/measurements.json` and the
run database before reporting success. Report improvements separately from successful
execution. For interruptions keep the same workspace and use `resume`.

## When the task or grading is open-ended

For an authorized multi-batch experiment, use the prepared config with the installed
launcher. Use this route only for the Python JSON project interface.

```text
project evolve --config /fresh/task/runtime.toml --output /fresh/study --batches N --rounds R --mode both
```

Choose the scope from the user's inputs. Preserve supplied tasks with `evaluator`,
preserve the supplied grader with `tasks`, and use `both` when the host prepared
both from an open goal. Keep an authoritative benchmark fixed with its ordinary
runner. The `auto` default locks supplied adapter files. The evaluation proposer
can revise the evaluation between program batches within the selected scope.
The review budget counts decisions, each of which can use multiple model calls.
The proposer predicts public trial outcomes and returns structured requests.
The host runs them and can check conflicting predictions with a blind simulation.
The optional `invariant` checks a property of public input and output pairs.
Inspect `violations` even when program and grader agree. A violation can
trigger a simulation but cannot directly change the score or the grader.
The proposer can also request a blind simulation of unanimous trials
with `simulate` set to `yes`.
The proposer sees diffs and public cases gained or lost. It can request one
measured edit from the last batch by name for the same trials and follow-ups.
When hand examples do not distinguish the edit, the proposer can generate
additional public trials in a separate sandbox. Check `search-trials.json`
for the full public search and `search_differences` for the number surfaced.
Use `add_tasks` for both new coverage and regression challenges. Use
`repair_evaluator` to audit a suspected wrong grader target. A trial ID
for task addition proposes the simulation result when available, otherwise
the original prediction. Both require verification.
Inspect the local `compared_program` digest and the public `alternative`
observations. A verified extension can
retest an earlier positive but inconclusive gain under the original admission
rule. Check the version's `reassessment` separately from the original action.
Read `review-*/observations.json` and the `trust` decisions in `evolution.json`.
A global hold preserves the incumbent. A localized hold requires a lead
outside the disputed pairs. Inspect `actions[].feedback` for open-mode
comparisons. A weak, tied or conflicting result can produce `skip` even
when a candidate enters the archive. Preserve the distinction between a
measured attempt and directional policy credit.

Open modes record the provisional choice in `candidate.py`. One trusted,
admitted tie nominated through the proposer's comparisons can challenge
the original when it still leads. Only `best.py` is the delivery.
Open modes can make paid terminal calls to generate two fresh workloads,
an optional supplemental sampler for each, an interface check and an
independent reference. The reference initially sees the goal, interface types
and unlabeled development inputs. Check `confirmation` in
`evolution.json` and the private `confirmation/` receipts. A change needs
replicated gains, sufficient paired evidence and no observed regression.
Never feed terminal cases or results into the same optimization, repeat the
check for a preferred outcome or promote the exploratory file on a hold.
Fixed mode skips this step. Preserve the existing Arena protocol for Arena.
Treat predicted relationships as hypotheses. Check the original goal before
trusting a correction, especially when both implementations originally agreed.
An accepted decision's `shared_errors` counts such public corrections. A program
may still need new evidence before a fix is admitted.
Check `evolution.json`, `best.py` and each version's measured actions. Separate
task additions and corrected grading from gains on the same independently
verified cases. Flag unresolved discrepancies. See the
[workflow guide](https://github.com/HKUDS/AgentPilot/blob/main/agentpilot/docs/host-coding.md#improving-an-open-ended-evaluation).

## Other projects

Adapt the project in its own language and runtime. Keep an existing benchmark, grader
or user-specified metric authoritative. When the shortcut would change the objective,
write a project-specific core factory in a separate importable package. Use the
[environment interfaces](https://github.com/HKUDS/AgentPilot/blob/main/agentpilot/docs/environment-adapters.md)
and the installed `agentpilot.project.environment` as a worked example of seeding,
scope-limited worker execution, traces, frozen plans, paired evaluation and feedback.
Replace the task-specific inputs, runtime and measurements. Preserve resource limits
and any existing held-out protocol. Exercise the real grader against the starting
program and a known regression. Use the core handoff after validation.

If a necessary resource, permission or meaningful measurement remains unavailable,
record the failed check and explain the precise remaining dependency. A missing
prebuilt adapter alone is work for the host.
