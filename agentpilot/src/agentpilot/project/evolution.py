"""Run optional evaluation research between ordinary, unmodified Memory batches."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from agentpilot.app.cli import run_batch
from agentpilot.app.runtime_config import load_app_config
from agentpilot.domain.common import canonical_json, require_text
from agentpilot.evaluation.open_ended import Suite

from .alternatives import alternatives, reassess
from .author import NATIVE_VALUES, interface_issues, interface_spec, source_text
from .calibration import Calibration, Rejected
from .checks import answers, check_controls, matches, measure
from .environment import load_snapshot
from .models import DispatchError, InvalidResponse, ask, provider, save
from .prepare import digest, prepare
from .proposals import (
    CORROBORATE,
    PROMOTION,
    SCOPED_PROMOTION,
    SIMULATE,
    investigate,
    propose,
    reconcile,
    search_differences,
)
from .repository import Repository
from .sandbox import ExecutionFailure

MODES = ("auto", "fixed", "tasks", "evaluator", "both")


def resolve_mode(mode, snapshot):
    if mode not in MODES:
        raise ValueError("unknown evaluation mode")
    if mode == "auto":
        return "both" if snapshot.get("evaluation_origin") == "generated" else "fixed"
    return mode


@dataclass
class Project:
    root: Path
    model: str
    snapshot: dict
    suite: Suite
    binding: str
    source: str

    @classmethod
    def read(cls, path):
        config = load_app_config(path)
        if (
            config.environment.factory
            != "agentpilot.project.environment:create_dependencies"
        ):
            raise ValueError("project evolve requires a prepared Python JSON project")
        repo, snapshot, suite = load_snapshot(config)
        root = config.source_directory
        return cls(
            root,
            config.environment.settings["model"],
            snapshot,
            suite,
            (root / "evaluation/adapter.py").read_text(),
            repo.read(snapshot["revision"]),
        )

    @property
    def config(self):
        return load_app_config(self.root / "runtime.toml")

    @property
    def run_id(self):
        return "project-" + self.config.environment.settings["snapshot"][:12]

    def fork(self, folder, source, binding, suite):
        # New private Git seed, SQLite store, policy scope and frozen plan.
        folder.mkdir()
        program = folder / "initial.py"
        program.write_bytes(source.encode())
        adapter = folder / "adapter.py"
        adapter.write_bytes(binding.encode())
        payload = prepare(
            goal=self.suite.goal,
            program=program,
            adapter=adapter,
            output=folder / "project",
            model=self.model,
            _parent_snapshot=self.snapshot,
        )
        next_project = Project.read(payload["config"])
        if (
            next_project.suite != suite
            or next_project.source != source
            or any(
                next_project.snapshot[k] != self.snapshot[k]
                for k in ("image", "contract", "controls")
            )
        ):
            raise ValueError("evaluation changed when freezing the new version")
        return next_project


def _score(image, suite, source, *, exclude=()):
    def count(cases):
        return sum(
            row["passed"]
            for key, row in measure(image, source, cases).items()
            if key not in exclude
        )

    return {
        "development": count(suite.development),
        "comparison": count(suite.validation),
    }


def _select(archive, scores, incumbent):
    # Only admitted artifacts compete. Retain the incumbent on exact ties.
    return max(
        archive,
        key=lambda key: (
            scores[key]["comparison"],
            scores[key]["development"],
            key == incumbent,
        ),
    )


@dataclass
class SelectionReview:
    """Guard the published program without changing admission or the archive."""

    client: object
    model: str
    root: Path
    controls: list
    trust: str = "hold"
    disputed: tuple[str, ...] = ()

    def update(self, decision, prior, revision):
        # Invalid decisions cannot lift a hold. A verified replacement resolves
        # a localized dispute only where it actually changed the public answer.
        self.trust = decision.get("trust", "hold")
        self.disputed = decision.get("disputed", ())
        if revision and revision.evaluator_changed:
            unchanged = {
                a.task_id
                for a, b in zip(prior.development, revision.suite.development)
                if a == b
            }
            self.disputed = tuple(k for k in self.disputed if k in unchanged)
            if not self.disputed:
                self.trust = "use"

    def select(self, archive, scores, incumbent, image, suite, record):
        ranked = _select(archive, scores, incumbent)
        if self.client is None:
            return ranked
        record["trust"] = self.trust
        if self.disputed:
            record["disputed"] = self.disputed
        if ranked == incumbent:
            return incumbent
        decision = {"ranked": ranked, "outcome": "held"}
        record["selection"] = decision
        if self.trust == "hold" and not self.disputed:
            decision["reason"] = "The current ranking has not been cleared for use."
            return incumbent

        # Compare observable changes without telling the reviewer the winner of
        # the ranking, labels, scores, program identities or any private input.
        keys = sorted((incumbent, ranked))
        inputs = [json.loads(c.specification)["input"] for c in suite.development]
        left, right = [answers(image, archive[k], "solve", inputs) for k in keys]
        differences = [
            {
                "input": x,
                "A": a,
                "B": b,
                **({"disputed": c.task_id in self.disputed} if self.disputed else {}),
            }
            for c, x, a, b in zip(suite.development, inputs, left, right, strict=True)
            if canonical_json(a) != canonical_json(b)
        ]
        if self.disputed:
            # Remove the entire pair, including its hidden counterpart, only
            # for this sensitivity check. The full ranking must also agree.
            decision["reason"] = "No independent gain outside the disputed cases."
            if not any(not d["disputed"] for d in differences):
                return incumbent
            check = {
                k: _score(image, suite, archive[k], exclude=self.disputed) for k in keys
            }
            if _select(keys, check, incumbent) != ranked:
                return incumbent
        if not differences:
            decision["outcome"] = "unchanged_public_behavior"
            return ranked

        # The same comparison cannot be retried for a more favorable verdict.
        evidence = {"goal": suite.goal, "differences": differences}
        key = digest(canonical_json(evidence))
        decision["receipt"] = f"selection-{key}.json"
        try:
            reply, _ = ask(
                self.client,
                self.model,
                self.root / decision["receipt"],
                PROMOTION + SCOPED_PROMOTION if self.disputed else PROMOTION,
                evidence,
                ("winner", "reason"),
            )
        except InvalidResponse:
            decision["reason"] = "No valid independent selection review."
            return incumbent
        decision["reason"] = reply["reason"].strip()
        target = "A" if keys[0] == ranked else "B"
        winner = reply["winner"].strip().upper()
        if not decision["reason"] or winner not in ("A", "B", "HOLD"):
            return incumbent
        if winner == target or (
            self.trust == "use"
            and not self.disputed
            and self.corroborate(image, evidence, target, key, decision)
        ):
            decision["outcome"] = "supported"
            return ranked
        return incumbent

    def corroborate(self, image, evidence, target, key, decision):
        """Resolve a disagreement once, only with new independently computed evidence."""
        changes = evidence["differences"]
        inputs = [d["input"] for d in changes]
        check = {"simulation": f"simulation-{key}.json", "status": "unverified"}
        decision["corroboration"] = check
        try:
            draft, _ = ask(
                self.client,
                self.model,
                self.root / check["simulation"],
                SIMULATE + "\n" + NATIVE_VALUES,
                {"goal": evidence["goal"], "unlabeled_inputs": inputs},
                ("source",),
            )
            source = source_text(draft["source"])
            check_controls(image, source, self.controls)
            results = answers(image, source, "reference", inputs)
            public = {}
            for i, (row, result) in enumerate(zip(changes, results, strict=True)):
                if "answer" not in result or not matches(row[target], result["answer"]):
                    check["status"] = "disagreed"
                    return False
                public[f"change_{i}"] = {
                    "input": row["input"],
                    "simulation": result,
                    "alternative": row["B" if target == "A" else "A"],
                }

            # Withhold the ranking, first verdict, scores, controls and private data.
            check["receipt"] = f"corroboration-{key}.json"
            review, _ = ask(
                self.client,
                self.model,
                self.root / check["receipt"],
                CORROBORATE,
                {"goal": evidence["goal"], "differences": public},
                ("reason", "support"),
            )
        except DispatchError:
            raise
        except (ValueError, TypeError):
            return False
        check.update(
            status="inconclusive",
            support=review["support"].strip(),
            reason=review["reason"].strip(),
        )
        if not check["reason"] or check["support"] not in public:
            return False
        check["status"] = "supported"
        decision["initial_reason"] = decision["reason"]
        decision["reason"] = check["reason"]
        return True


def _review(
    project, source, client, model, mode, folder, history, can_finish, exposed, choices
):
    snap = project.snapshot
    dev = measure(snap["image"], source, project.suite.development)
    decision = {"before": project.suite.suite_id}
    context = Calibration(
        client,
        model,
        folder,
        snap["image"],
        snap["contract"],
        project.suite,
        snap["controls"],
        project.binding,
        source,
        mode,
        exposed,
    )
    try:
        experiment = investigate(
            client, model, folder, project, source, dev, history, choices
        )
        compared = experiment.get("compared")
        alternative = choices[compared].source if compared else None
        if compared:
            decision["compared"] = compared
            decision["compared_program"] = digest(alternative)
            search_differences(
                client, model, folder, project, source, alternative, experiment, exposed
            )
            decision["search_differences"] = len(experiment.get("search", ()))
        context.simulate(experiment)
        reconcile(
            client,
            model,
            folder,
            project,
            source,
            dev,
            experiment,
            alternative,
        )
        if experiment.get("follow_up"):
            context.simulate(experiment)
        trials = experiment.get("trials", {})
        exposed.update(
            canonical_json(row["prediction"]["input"]) for row in trials.values()
        )
        decision["trials"] = len(trials)
        if "hypothesis" in experiment:
            decision["hypothesis"] = experiment["hypothesis"]
        if experiment:
            decision["follow_up"] = len(experiment.get("follow_up", []))
            save(folder / "observations.json", experiment)
        proposal = propose(
            client,
            model,
            folder,
            mode=mode,
            goal=project.suite.goal,
            contract=snap["contract"],
            source=source,
            development=dev,
            history=history,
            experiment=experiment,
        )
        exposed.update(canonical_json(p["input"]) for p in proposal.probes)
        decision.update(
            action=proposal.action,
            trust=proposal.trust,
            disputed=proposal.disputed,
            reason=proposal.reason,
            requirement=proposal.requirement,
        )
        if proposal.action == "continue_program_rsi":
            return decision | {"status": "continue"}, None
        if proposal.action == "finish":
            if proposal.trust != "use":
                raise Rejected("Resolve the disputed grading before finishing.")
            if can_finish and all(row["passed"] for row in dev.values()):
                return decision | {"status": "finish"}, None
            raise Rejected(
                "Completion has not been established. Investigate the remaining gaps."
            )
        revision = context.verify(proposal)
        added = revision.suite.tasks[len(project.suite.tasks) :]
        if added:
            # Only unlabeled public challenges can guide the independent check.
            # Neither private inputs nor a per-pair verdict go back to the proposer.
            spec = interface_spec(
                client,
                model,
                folder,
                project.suite.goal,
                proposed_inputs=[json.loads(t.development)["input"] for t in added],
            )
            cases = [
                json.loads(value)
                for task in added
                for value in (task.development, task.validation)
            ]
            if any(
                interface_issues(
                    snap["image"],
                    spec,
                    project.suite.goal,
                    [case["input"] for case in cases],
                    [{"answer": case["expected"]} for case in cases],
                )
            ):
                raise Rejected(
                    "The new pairs failed independent input or output checks."
                )
        decision.update(
            status="accepted",
            after=revision.suite.suite_id,
            added=len(added),
            corrected=revision.changed_answers,
            evaluator_changed=revision.evaluator_changed,
            evidence=revision.evidence,
            shared_errors=revision.shared_errors,
        )
        return decision, revision
    except DispatchError:
        raise
    except Rejected as exc:
        return decision | {"status": "rejected", "feedback": str(exc)}, None
    except (ValueError, SyntaxError, TypeError) as exc:
        # Private examples and control details must never enter the next prompt.
        save(folder / "failure.json", {"type": type(exc).__name__, "error": str(exc)})
        return decision | {
            "status": "rejected",
            "feedback": "Invalid draft or failed verification.",
        }, None


def _execute(project, batch_id, rounds, archive, scores):
    result = run_batch(
        project.config, run_id=project.run_id, batch_id=batch_id, rounds=rounds
    )
    record = {
        "batch": batch_id,
        "status": result.batch.status.value,
        "run_id": project.run_id,
        "suite": project.suite.suite_id,
        "pairs": len(project.suite.tasks),
        "actions": [],
    }
    public = []
    for obs in result.observations:
        action = {
            "id": obs.action_id,
            "tier": obs.evidence_tier.value,
            "effectiveness": obs.effectiveness.label.value,
        }
        record["actions"].append(action)
        if obs.evaluation_validity.value != "valid" or action["tier"] != "adaptive_b":
            continue
        folder = project.root / "execution" / obs.action_id
        data = json.loads((folder / "measurements.json").read_text())
        child = data["child"]
        if (
            data["suite_id"] != record["suite"]
            or data["outcome"]["action_id"] != obs.action_id
        ):
            raise ValueError("inconsistent measurement provenance")

        source = Repository(project.root / "program").read(child)
        key = digest(source)
        fate = data["outcome"]["admission_fate"]
        action.update(commit=child, program=key, admission=fate)
        public.append(
            {
                "development_passes": [
                    key for key, row in data["development"].items() if row["passed"]
                ],
                "development_failures": [
                    {
                        "dimension": row["dimension"],
                        "input": row["input"],
                        "answer": row.get("answer"),
                        "error": row.get("error"),
                        "expected": row["expected"],
                    }
                    for row in data["development"].values()
                    if not row["passed"]
                ],
            }
        )
        if fate == "admitted":
            archive[key] = source
            scores[key] = {
                "development": sum(v["passed"] for v in data["development"].values()),
                "comparison": sum(
                    v["passed"] for v in data["comparison"][child].values()
                ),
            }
    return record, public


def _rescore_revision(project, revision, archive, best, candidate):
    """Stage every measurement before publishing a revision or admitting an edit."""
    image = project.snapshot["image"]
    staged = dict(archive)
    version = {}
    if candidate and digest(candidate.source) not in staged:
        result = reassess(image, project.suite, revision.suite, staged[best], candidate)
        if result:
            version["reassessment"] = result
            if result["admitted"]:
                staged[result["program"]] = candidate.source
    version["scores"] = {
        key: _score(image, revision.suite, code) for key, code in staged.items()
    }
    return version, staged


def evolve(
    *, config, output, batches, rounds=1, reviews=2, mode="auto", outer_model=None
):
    if any(type(n) is not int or n < 1 for n in (batches, rounds, reviews)):
        raise ValueError("batches, rounds and reviews must be positive integers")
    seed = Project.read(config)
    mode = resolve_mode(mode, seed.snapshot)
    model = (
        seed.model if outer_model is None else require_text(outer_model, "outer_model")
    )
    root = output.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    client = provider() if mode != "fixed" else None
    image = seed.snapshot["image"]
    project = seed.fork(root / "v0", seed.source, seed.binding, seed.suite)
    best = digest(project.source)
    archive = {best: project.source}
    scores = {best: _score(image, project.suite, project.source)}
    report = {
        "mode": mode,
        "outer_model": model if mode != "fixed" else None,
        "program_model": seed.model,
        "initial": best,
        "initial_suite": project.suite.suite_id,
        "initial_scores": scores[best],
        "decisions": [],
        "batches": [],
        "versions": [],
    }
    history = []
    exposed = set()
    choices = {}
    selection = SelectionReview(client, model, root, seed.snapshot["controls"])

    def checkpoint(status):
        report.update(
            status=status,
            selected=best,
            scores=dict(scores),
            pairs=len(project.suite.tasks),
            suite=project.suite.suite_id,
            config=str(project.root / "runtime.toml"),
            program=str(root / "best.py"),
        )
        (root / "best.py").write_bytes(archive[best].encode())
        save(root / "evolution.json", report)

    checkpoint("running")
    for index in range(1, batches + 1):
        batch_id = f"batch-{index}"
        if mode != "fixed":
            for attempt in range(1, reviews + 1):
                folder = root / f"review-{index}-{attempt}"
                folder.mkdir()
                can_finish = index > 1 and scores[best]["comparison"] == len(
                    project.suite.tasks
                )
                decision, revision = _review(
                    project,
                    archive[best],
                    client,
                    model,
                    mode,
                    folder,
                    history,
                    can_finish,
                    exposed,
                    choices,
                )
                if revision:
                    try:
                        version, staged = _rescore_revision(
                            project,
                            revision,
                            archive,
                            best,
                            choices.get(decision.get("compared")),
                        )
                    except ExecutionFailure:
                        # A program may time out on newly proposed inputs.
                        # Retain the last complete suite and all its scores.
                        revision = None
                        for key in (
                            "after",
                            "added",
                            "corrected",
                            "evaluator_changed",
                            "evidence",
                            "shared_errors",
                        ):
                            decision.pop(key)
                        decision.update(
                            status="rejected",
                            feedback="Could not remeasure all programs on the proposed suite.",
                        )
                selection.update(decision, project.suite, revision)
                save(folder / "decision.json", decision)
                report["decisions"].append({"review": folder.name, **decision})
                history.append(
                    {
                        k: decision[k]
                        for k in (
                            "action",
                            "trust",
                            "disputed",
                            "evaluator_changed",
                            "hypothesis",
                            "reason",
                            "status",
                            "feedback",
                        )
                        if k in decision
                    }
                )
                if decision["status"] == "finish":
                    checkpoint("finished")
                    return report
                if revision:
                    archive = staged
                    scores = dict(version["scores"])
                    name = f"v{len(report['versions']) + 1}"
                    version["version"] = name
                    best = selection.select(
                        archive, scores, best, image, revision.suite, version
                    )
                    project = project.fork(
                        root / name, archive[best], revision.binding, revision.suite
                    )
                    version.update(
                        run_id=project.run_id,
                        suite=project.suite.suite_id,
                        selected=best,
                    )
                    report["versions"].append(version)
                checkpoint("running")
                if decision["status"] != "rejected":
                    break
        record, visible = _execute(project, batch_id, rounds, archive, scores)
        best = selection.select(archive, scores, best, image, project.suite, record)
        record.update(selected=best, scores=dict(scores))
        report["batches"].append(record)
        if mode != "fixed" and index < batches:
            choices = alternatives(project, record, best)
        progress = {"batch": batch_id, "attempts": visible}
        # Only surface the public rationale, never internal ranking data.
        if "selection" in record and record["selection"]["outcome"] == "held":
            progress["selection_concern"] = record["selection"]["reason"]
        history.append(progress)
        checkpoint("running")
        if record["status"] != "policy_updated":
            checkpoint(record["status"])
            return report
    checkpoint("budget_exhausted")
    return report
