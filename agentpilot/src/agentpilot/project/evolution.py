"""Run optional evaluation research between ordinary, unmodified Memory batches."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from agentpilot.app.cli import run_batch
from agentpilot.app.runtime_config import load_app_config
from agentpilot.domain.common import canonical_json, require_text
from agentpilot.evaluation.open_ended import Suite

from .calibration import Calibration, Rejected
from .checks import measure
from .environment import load_snapshot
from .models import DispatchError, provider, save
from .prepare import digest, prepare
from .proposals import investigate, propose
from .repository import Repository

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


def _score(image, suite, source):
    def count(cases):
        return sum(row["passed"] for row in measure(image, source, cases).values())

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


def _review(project, source, client, model, mode, folder, history, can_finish, exposed):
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
        experiment = investigate(client, model, folder, project, source, dev, history)
        trials = experiment.get("trials", {})
        exposed.update(
            canonical_json(row["prediction"]["input"]) for row in trials.values()
        )
        decision["trials"] = len(trials)
        if trials:
            decision["hypothesis"] = experiment["hypothesis"]
            context.simulate(experiment)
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
            reason=proposal.reason,
            requirement=proposal.requirement,
        )
        if proposal.action == "continue_program_rsi":
            return decision | {"status": "continue"}, None
        if proposal.action == "finish":
            if can_finish and all(row["passed"] for row in dev.values()):
                return decision | {"status": "finish"}, None
            raise Rejected(
                "Completion has not been established. Investigate the remaining gaps."
            )
        revision = context.verify(proposal)
        decision.update(
            status="accepted",
            after=revision.suite.suite_id,
            added=len(revision.suite.tasks) - len(project.suite.tasks),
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
                )
                save(folder / "decision.json", decision)
                report["decisions"].append({"review": folder.name, **decision})
                history.append(
                    {
                        k: decision[k]
                        for k in (
                            "action",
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
                    # Remeasure every admitted source under one definition. Do not
                    # import earlier scores, policy memory, or challenger controls.
                    rescored = {
                        key: _score(image, revision.suite, code)
                        for key, code in archive.items()
                    }
                    best = _select(archive, rescored, best)
                    name = f"v{len(report['versions']) + 1}"
                    project = project.fork(
                        root / name, archive[best], revision.binding, revision.suite
                    )
                    scores = rescored
                    report["versions"].append(
                        {
                            "version": name,
                            "run_id": project.run_id,
                            "suite": project.suite.suite_id,
                            "scores": dict(scores),
                            "selected": best,
                        }
                    )
                checkpoint("running")
                if decision["status"] != "rejected":
                    break
        record, visible = _execute(project, batch_id, rounds, archive, scores)
        best = _select(archive, scores, best)
        record.update(selected=best, scores=dict(scores))
        report["batches"].append(record)
        history.append({"batch": batch_id, "attempts": visible})
        checkpoint("running")
        if record["status"] != "policy_updated":
            checkpoint(record["status"])
            return report
    checkpoint("budget_exhausted")
    return report
