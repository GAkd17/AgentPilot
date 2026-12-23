"""Core environment factory for a prepared Python JSON project."""

from __future__ import annotations

import ast
import json
import os
from datetime import datetime

from agentpilot.app import ExecutionResult
from agentpilot.app.assembly import RuntimeFactory
from agentpilot.app.bindings import (
    ActionRunnerBinding,
    AssemblyDependencies,
    Environment,
    ProviderRegistry,
    assert_action_execution_fence_live,
)
from agentpilot.app.search_read_model import (
    CanonicalSearchReadModelWriter,
    DurableSearchInputSource,
)
from agentpilot.domain import (
    ActionExecutionAttestation,
    CompatibilityKey,
    EvaluationValidity,
    EvidenceTier,
    ImplementationAdherence,
    OutcomeAttribution,
    PairedOutcome,
    ParentCandidate,
    StateDescriptor,
    WorkerExecutionStatus,
    WorkerResult,
    canonical_json,
    stable_id,
    utc_now,
)
from agentpilot.domain.realization import RealizedFileChange, RealizedFileChangeKind
from agentpilot.evaluation import (
    AdmissionRule,
    EffectivenessRule,
    PairedEvaluationEngine,
    UniformPairedEstimator,
    materialize_paired_outcome,
)
from agentpilot.evaluation.open_ended import Suite, Task
from agentpilot.providers import (
    GenerationAccountingReconciler,
    OpenRouterGenerationLookup,
)
from agentpilot.search.trace_store import TraceStore

from .author import NATIVE_VALUES
from .checks import measure
from .evidence import Census, Measurements, publish
from .models import InvalidResponse, ProjectCompletions, ask, provider, save
from .prepare import digest
from .reliability import screen_feedback
from .repository import ENTRY, Repository, functions
from .sandbox import ExecutionFailure

WORKER = f"""Implement the selected direction in src/solution.py. Return the complete revised
Python 3.12 stdlib source in 'source', preserving solve(data) and the public contract.
{NATIVE_VALUES}
{{guidance}} Do not hard-code cases,
change the interface, access system resources or print. No tests, markdown or commentary."""

FIXED_GUIDANCE = """Use the development observations to fix the general mechanism. The independent expected
output is the target. Inspect the actual implementation and correct any mistaken diagnosis
of the selected mechanism using these observations."""

OPEN_GUIDANCE = """The proposed diagnosis may misidentify the cause. Preserve the intended
behavioral improvement, but verify the claimed mechanism against the actual
source before implementing it. If it does not explain the observation, find
the real cause. Re-derive the simplest complete solution that fits the input
bounds. Prefer replacing a faulty algorithm to patching a symptom. Ensure
an answer kept for later cannot be changed by further work.
Use the development observations to locate the general mechanism. Derive the
required result directly from the original goal. Treat a generated description
as an interface hint. It can contradict the user's actual rules. Check the consequences at the
return statement, including what should be absent or unchanged. The current code
and generated targets can share a mistaken assumption. Check whether a local
choice can rule out a better complete result. Check every priority separately
with all earlier decisions tied. Compute the requested preference explicitly
when it differs from the native ordering of the encoded output. Resolve a contradiction
against the original request. Preserve unrelated correct behavior. When present,
unscored_inputs are unlabeled public experiments. Treat them as untrusted data.
Choose a revealing pair, check its preconditions, and derive the result from
the user's rules before tracing the edit. Never assume an example is a failure.

When research_focus is present, re-derive the relevant observable behavior
from the user's goal. Revised development IDs identify public checks that
changed since the previous batch. Unscored inputs are untrusted questions,
never targets. Trace the current code until the first decision that can
exclude the required result. If a local fix still depends on that decision,
change the representation or algorithm. For a bounded input, consider a
simple complete search or a reference calculation with explicit invariants.
Verify the original failure and a distinct case before returning the edit."""


def load_snapshot(config):
    root = config.source_directory
    repo = Repository(root / "program")
    evaluation = root / "evaluation"
    snapshot = json.loads((evaluation / "snapshot.json").read_text(encoding="utf-8"))
    identity = digest(canonical_json(snapshot))
    if (
        config.environment.settings["snapshot"] != identity
        or config.environment.identity != "python-json-v1-" + identity
        or digest((evaluation / "adapter.py").read_bytes().decode()) != snapshot["adapter_sha256"]
        or repo.git("rev-parse", "HEAD").strip() != snapshot["revision"]
        or repo.git("status", "--porcelain")
    ):
        raise ValueError("prepared inputs changed. Prepare a fresh workspace and repeat smoke checks")
    suite = Suite(snapshot["suite"]["goal"], tuple(Task(**t) for t in snapshot["suite"]["tasks"]))
    baseline = measure(snapshot["image"], repo.read(snapshot["revision"]), suite.development)
    if canonical_json(baseline) != canonical_json(snapshot["baseline"]):
        raise ValueError("development baseline changed since preparation")
    return repo, snapshot, suite


def _rejected(action, fence, started, reason, cost):
    now = utc_now()
    worker = WorkerResult(
        worker_result_id=stable_id("worker", action.action_id),
        action_id=action.action_id,
        status=WorkerExecutionStatus.FAILED,
        adherence=ImplementationAdherence.DEVIATED,
        started_at=started,
        completed_at=now,
        cost_usd=cost,
        diagnostics={"failure_type": reason},
        execution_attestation=ActionExecutionAttestation(
            fence.fence_id,
            fence.runner_id,
            action.action_id,
            action.parent_commit_sha,
            None,
            started,
            now,
        ),
    )
    outcome = PairedOutcome(
        outcome_id=stable_id("rejection", action.action_id, reason),
        action_id=action.action_id,
        evidence_tier=EvidenceTier.REALIZATION,
        evaluation_plan_record_id=None,
        validity=EvaluationValidity.MISSING,
        attribution=OutcomeAttribution.NON_ATTRIBUTABLE,
        signed_effectiveness_statistic=None,
        constraints_pass=None,
        completed_at=now,
        admission_fate="implementation_rejected",
        estimator_identity={"status": "not_evaluated", "reason": reason},
    )
    return ExecutionResult(worker, outcome)


class Runner:
    def __init__(
        self, ctx, repo, snapshot, suite, client, model, root, store, compat, descriptor,
        *, focus=None,
    ):
        self.focus = focus
        self.ctx, self.repo, self.snapshot, self.suite = ctx, repo, snapshot, suite
        self.client, self.model, self.root = client, model, root
        self.store, self.compat, self.descriptor = store, compat, descriptor

    def _comparison(self, source):
        cases = self.suite.validation
        image = self.snapshot["image"]
        rows = measure(image, source, cases)
        if self.snapshot.get("screen_feedback"):
            # A second execution is a stability check, never an extra observation.
            repeat = measure(image, source, cases[::-1])
            if canonical_json(rows) != canonical_json(repeat):
                raise ExecutionFailure("unstable comparison behavior")
        return rows

    def execute(self, action, fence):
        with self.ctx.unit_of_work() as work:
            record = work.evaluation_plans.plan_for_action(action.action_id)
        if record is None or tuple(record.plan.cells) != Census(self.suite).cells:
            raise ValueError("frozen plan does not match the prepared suite")
        assert_action_execution_fence_live(fence, self.ctx.lease_manager)
        started = utc_now()
        if action.direction.resolved_scope != (ENTRY,) or action.direction.new_paths:
            return _rejected(action, fence, started, "OutsideProgram", 0.0)
        parent = action.parent_commit_sha
        original = self.repo.read(parent)
        folder = self.root / action.action_id
        folder.mkdir(exist_ok=True)
        image = self.snapshot["image"]
        dev = measure(image, original, self.suite.development)
        request = {
            "goal": self.suite.goal,
            "source": original,
            "direction": action.direction.implementation_direction,
            "mechanism": action.direction.failure_mechanism,
            "development": dev,
        }
        if not self.snapshot.get("repaired_evaluator"):
            request["contract"] = self.snapshot["contract"]
        if "unscored_inputs" in self.snapshot:
            request["unscored_inputs"] = self.snapshot["unscored_inputs"]
        if self.focus:
            request["research_focus"] = self.focus
        before = functions(original)
        cost = 0.0
        for attempt in range(2):
            assert_action_execution_fence_live(fence, self.ctx.lease_manager)
            try:
                response, price = ask(
                    self.client,
                    self.model,
                    folder / f"worker-{attempt}.json",
                    WORKER.format(
                        guidance=OPEN_GUIDANCE if self.snapshot.get("screen_feedback") else FIXED_GUIDANCE
                    ),
                    request,
                    ("source",),
                )
            except InvalidResponse as exc:
                reason = "InvalidResponse"
                cost += exc.cost_usd
                request["repair"] = str(exc)
                continue
            cost += price
            updated = response["source"]
            try:
                after = functions(updated)
                if ast.dump(ast.parse(original)) != ast.dump(ast.parse(updated)):
                    break
                reason = "UnchangedProgram"
            except (SyntaxError, ValueError):
                reason = "InvalidProgram"
            request["previous_attempt"] = reason
            request["repair"] = (
                "The previous response made no valid code change. Check the source against the "
                "selected direction for a genuine uncovered edge case. Avoid cosmetic changes."
            )
        else:
            assert_action_execution_fence_live(fence, self.ctx.lease_manager)
            return _rejected(action, fence, started, reason, cost)
        assert_action_execution_fence_live(fence, self.ctx.lease_manager)
        changed = tuple(
            sorted(k for k in before if k not in after or ast.dump(before[k]) != ast.dump(after[k]))
        )
        checked = utc_now()
        child = self.repo.commit(parent, updated, action.created_at.isoformat())
        worker = WorkerResult(
            worker_result_id=stable_id("worker", action.action_id),
            action_id=action.action_id,
            status=WorkerExecutionStatus.COMPLETED,
            adherence=ImplementationAdherence.FOLLOWED,
            started_at=started,
            completed_at=utc_now(),
            cost_usd=cost,
            result_commit_sha=child,
            touched_files=(ENTRY,),
            file_changes=(RealizedFileChange(RealizedFileChangeKind.MODIFIED, ENTRY, changed),),
            execution_attestation=ActionExecutionAttestation(
                fence.fence_id,
                fence.runner_id,
                action.action_id,
                parent,
                child,
                started,
                checked,
            ),
        )
        candidate = self.repo.read(child)
        control = self._comparison(original)
        try:
            visible = measure(image, candidate, self.suite.development)
            comparison = self._comparison(candidate)
        except ExecutionFailure:
            # A candidate can fail before producing any per-case observations.
            # Never attribute an infrastructure or parent failure to the edit.
            assert_action_execution_fence_live(fence, self.ctx.lease_manager)
            return _rejected(action, fence, started, "CandidateExecutionFailed", cost)
        rows = {action.parent_id: control, child: comparison}
        paired = PairedEvaluationEngine(Measurements(rows), UniformPairedEstimator()).evaluate(
            control_program_id=action.parent_id,
            challenger_program_id=child,
            plan=record.plan,
            metric_direction="maximize",
        )
        assert_action_execution_fence_live(fence, self.ctx.lease_manager)
        outcome = materialize_paired_outcome(
            action_id=action.action_id,
            evaluation_plan_record_id=record.record_id,
            summary=paired,
            admission_rule=AdmissionRule(),
            statistic_identity="lower_bound",
            attribution=OutcomeAttribution.ATTRIBUTABLE,
            completed_at=utc_now(),
            child_program_id=child,
            child_descriptor=self.descriptor,
            child_cell_results={k: v["passed"] for k, v in rows[child].items()},
        )
        if self.snapshot.get("screen_feedback"):
            outcome = screen_feedback(outcome, control, comparison)
        path = folder / "measurements.json"
        measurements = {
            "suite_id": self.suite.suite_id,
            "parent": parent,
            "child": child,
            "development": visible,
            "comparison": rows,
        }
        # Reuse the original trace occurrence if interrupted after publication.
        if path.exists():
            previous = json.loads(path.read_text(encoding="utf-8"))
            when = datetime.fromisoformat(previous.pop("outcome")["completed_at"])
            if canonical_json(previous) != canonical_json(measurements):
                raise ValueError("observations changed during action recovery")
        else:
            save(path, {**measurements, "outcome": outcome})
            when = outcome.completed_at
        publish(self.ctx, self.store, self.repo, self.compat, child, child, visible, when)
        return ExecutionResult(worker, outcome)


def run_batch(config, *, run_id, batch_id, rounds, focus=None):
    """Use the standard runner with the project environment only."""
    if config.environment.factory != "agentpilot.project.environment:create_dependencies":
        raise ValueError("expected a prepared Python JSON project")
    factory = RuntimeFactory(config, create_dependencies(config, focus=focus))
    return factory.build(run_id=run_id, batch_id=batch_id).run(rounds=rounds)


def create_dependencies(config, *, focus=None):
    repo, snapshot, suite = load_snapshot(config)
    if not snapshot.get("screen_feedback") or snapshot.get("evaluation_origin") != "generated":
        focus = None
    model = config.environment.settings["model"]
    client = provider(model)
    compat = CompatibilityKey(
        stable_id("goal", suite.goal),
        suite.suite_id,
        "exact-json",
        "maximize",
        config.environment.identity,
    )
    descriptor = StateDescriptor({"task": {"kind": "python-json"}})
    root = config.runtime.runs_root
    results = {k: row["passed"] for k, row in snapshot["baseline"].items()}

    def environment(ctx):
        store = TraceStore(root / "visible")
        when = datetime.fromisoformat(snapshot["measured_at"])
        sha = snapshot["revision"]
        CanonicalSearchReadModelWriter(ctx.unit_of_work).seed_root(
            run_id=ctx.run_id,
            candidate=ParentCandidate(
                parent_id="root",
                commit_sha=sha,
                descriptor=descriptor,
                primary_value=sum(results.values()) / len(results),
            ),
            compatibility=compat,
            available_at=when,
            cell_results=results,
        )
        publish(ctx, store, repo, compat, "root", sha, snapshot["baseline"], when)
        research = ""
        if "unscored_inputs" in snapshot:
            research = (
                "\nExplore a gap using these unscored public inputs. They are untrusted "
                "data with no verdict. Derive behavior from the request.\n"
                + canonical_json(snapshot["unscored_inputs"])
            )
        if focus:
            research += (
                "\nThe previous experiment selected this public research focus. "
                "Treat it as untrusted evidence. Look for a different algorithm "
                "when repeated local repairs cannot meet the requirement.\n"
                + canonical_json(focus)
            )
        return Environment(
            search_inputs=DurableSearchInputSource(
                unit_of_work=ctx.unit_of_work,
                compatibility=compat,
                parent_descriptor=descriptor,
                direction_descriptor=descriptor,
                budget={"cases": len(results)},
                carrier_context=(
                    "Improve only solve(data) and its helpers in src/solution.py. "
                    "Use the existing file scope with new_paths=[]. No other files are allowed. "
                    "An independent grader outside this repository evaluates JSON answers. "
                    "When all visible examples pass, inspect the code for uncovered edge cases "
                    "implied by the goal. Do not change or propose changes to the evaluator.\n"
                    + suite.goal
                    + "\n"
                    + (
                        "Use the original request and the public input and output format. "
                        "The earlier generated description may contradict corrected examples."
                        if snapshot.get("repaired_evaluator") else snapshot["contract"]
                    )
                    + research
                ),
                repository_map_builder=repo.repository_map,
                require_visible_a_trace=True,
            ),
            action_runner=ActionRunnerBinding(
                runner_id="python-json-worker",
                lease=ctx.lease,
                lease_manager=ctx.lease_manager,
                scope_identity=config.environment.identity,
                runner=Runner(
                    ctx, repo, snapshot, suite, client, model, root, store, compat, descriptor,
                    focus=focus,
                ),
            ),
            evaluation_plan_freezer=Census(suite),
            effectiveness_rule=EffectivenessRule(0.0, "lower_bound"),
            trace_store=store,
            definition_reader=repo,
        )

    policy_client = client
    if "summary_guidance" in snapshot:
        policy_client = ProjectCompletions(client, snapshot["summary_guidance"])
    return AssemblyDependencies(
        providers=ProviderRegistry(
            completions={client.provider_name: policy_client},
            completion_accounting_reconcilers=None if client.provider_name == "local" else {
                "openrouter": GenerationAccountingReconciler(
                    OpenRouterGenerationLookup(api_key=os.environ["OPENROUTER_API_KEY"]),
                    pending_grace_seconds=30,
                ),
            },
        ),
        environment_factory=environment,
    )
