"""Trading development, private validation and held-out adapters."""

from __future__ import annotations

import json
import math
import re
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

from rsi_arena.contracts import TaskRef, canonical_digest
from rsi_arena.development import (
    DevelopmentArtifact,
    DevelopmentExecution,
    DevelopmentMaterial,
)
from rsi_arena.integration import BenchmarkIntegration
from rsi_arena.manifests import CampaignFreeze
from rsi_arena.run_layout import RunValidationError, TaskEvaluationOutcome
from rsi_arena.runtime_campaign import (
    assert_development_slots,
    runtime_campaign_plan_from_freeze,
)

from . import calendar, engine, news, news_tools, pi, release, trial
from .release import PYTHON_REF, Release, digest


class TradingTasks:
    benchmark_id = "trading"

    def __init__(self, package, ids, root, gateway):
        self.package = package
        self.frozen_task_ids = tuple(ids)
        self.root = root
        self.gateway = gateway
        self.evaluator_digest = canonical_digest(package.resolved_identity)

    def _check(self, task_id):
        if task_id not in self.frozen_task_ids:
            raise RunValidationError("Trading window outside the selected split")

    def public_material(self, task_id):
        self._check(task_id)
        release = self.package.release
        initial = engine.observation(
            release.history(release.starts[task_id]), None, release.rules
        )
        instruction = (
            pi.PROMPT
            if self.package.runtime
            else "Implement strategy.py decide(observation) returning target_weights, cash_weight and reason."
        )
        if getattr(release, "news", None):
            initial["news"] = release.news.info(initial["as_of"])
            instruction += (
                news.NEWS_PROMPT
                if self.package.runtime
                else (
                    " Trading-News makes search_news(query='', tickers=None, days=7, top_k=10), "
                    "read_news(article_id), get_market_news(topic='', days=7, top_k=10), "
                    "get_price_history(ticker, days) importable from news_tools. "
                    "Only the last 30 calendar days through the decision close are searchable."
                )
            )
        return DevelopmentMaterial(
            task_id,
            {
                "instruction": instruction,
                "objective": "Maximize net excess return vs equal-weight buy-and-hold. "
                "Submit after each close for the next open. Fees and slippage apply on both sides.",
                "sessions": release.horizon,
                "initial_observation": initial,
            },
        )

    def format_failed_task_brief(self, material):
        return material.task

    def execute(
        self,
        stable_code_view,
        task_ids,
        *,
        development_evaluation_id,
        stable_code_view_id,
    ):
        if not task_ids or len(set(task_ids)) != len(task_ids):
            raise RunValidationError("Expected distinct trading development windows")
        for task_id in task_ids:
            self._check(task_id)
        candidate = self.gateway.materialize(stable_code_view)
        try:
            self.gateway.validate(candidate)
            trials = [
                trial.run_trial(
                    self.package,
                    candidate,
                    task_id,
                    self.root / development_evaluation_id / task_id / uuid4().hex,
                )
                for task_id in task_ids
            ]
        finally:
            self.gateway.release(candidate)
        if len(trials) == 1:
            return trials[0]
        rows = [t.result["task_results"][0] for t in trials]
        return DevelopmentExecution(
            outcome="measured",
            result={**trial.summarize(rows), "task_results": rows},
            usage={"tasks": [t.usage["tasks"][0] for t in trials]},
            trajectory=tuple(event for t in trials for event in t.trajectory),
            artifacts=tuple(
                DevelopmentArtifact(f"{task_id}/{item.path}", item.content)
                for task_id, result in zip(task_ids, trials, strict=True)
                for item in result.artifacts
            ),
        )

    def resolve_tasks(self, plan, sample_slots):
        if plan != self.package.plan:
            raise RunValidationError("Unexpected trading campaign")
        sample_slots = assert_development_slots(plan, sample_slots)
        for slot in sample_slots:
            self._check(slot.task_id)
        return tuple(
            TaskRef(
                s.task_id,
                benchmark_id=self.benchmark_id,
                meta={"measurement_seed": s.measurement_seed},
            )
            for s in sample_slots
        )

    def evaluate_task(self, candidate, task, *, launch_ticket=None):
        self.gateway.validate(candidate)
        self._check(task.task_id)
        if task.benchmark_id != self.benchmark_id:
            raise RunValidationError("Unexpected benchmark")
        root = self.root / uuid4().hex / task.task_id
        run = trial.run_trial(
            self.package,
            candidate,
            task.task_id,
            root,
            lambda _: nullcontext(launch_ticket),
        )
        usage = run.usage["tasks"][0]
        calls = usage["calls"]

        def total(field):
            if self.package.runtime is None:
                return 0
            if calls and all(type(c.get(field)) is int for c in calls):
                return sum(c[field] for c in calls)
            return None

        inputs, outputs, cache = map(
            total, ("input_tokens", "output_tokens", "cache_read_tokens")
        )
        return TaskEvaluationOutcome(
            outcome=run.outcome,
            score=run.result["score"],
            summary=run.result["reason"],
            wall_seconds=usage["wall_seconds"],
            input_tokens=inputs,
            output_tokens=outputs,
            cache_tokens=cache,
            token_status="reported" if None not in (inputs, outputs) else "missing",
            cache_token_status="reported" if cache is not None else "missing",
            constraints_pass=bool(run.result["metrics"])
            if run.outcome == "measured"
            else None,
            artifact_refs={
                "trial": str(root / "trial.json"),
                "ledger": str(root / "ledger.json"),
            },
            provenance={**run.result["provenance"], "metrics": run.result["metrics"]},
        )


class EvaluationWindows:
    """The validation roster uses the same private evaluator as the final roster."""

    benchmark_id = "trading"

    def __init__(self, package, ids):
        self.package = package
        self.plan = package.plan
        self.ids = ids
        self.resolved_identity = package.resolved_identity

    def held_out_task_ids_for_evaluator(self):
        return self.ids

    def held_out_evaluation_adapter(self, *, layout, gateway):
        adapter = TradingTasks(
            self.package, self.ids, layout.trusted_runtime_root / "trading", gateway
        )
        return (
            adapter,
            tuple(TaskRef(t, benchmark_id=self.benchmark_id) for t in self.ids),
        )


class FrozenTrading(EvaluationWindows):
    def __init__(
        self,
        config,
        *,
        control_root,
        inner_agent_selection,
    ):
        self.freeze = CampaignFreeze.from_mapping(config["campaign_freeze"])
        plan = runtime_campaign_plan_from_freeze(
            self.freeze, cell_id=config["cell_id"], benchmark_id=self.benchmark_id
        )
        self.control_root = control_root
        self.root = control_root / "benchmark-runtime/trading"
        self.plan = plan
        self.release = Release(
            Path(config["release_dir"]).expanduser(), plan.source_reference
        )
        self.release.check(plan)
        self.model = config["model"]
        self.runtime = None
        ref = inner_agent_selection.ref
        if inner_agent_selection.config or ref not in {PYTHON_REF, "builtin:pi"}:
            raise ValueError(f"Trading requires {PYTHON_REF} or builtin:pi")
        if ref == "builtin:pi":
            from rsi_arena.benchmarks.polymarket.production import solver_model

            path = Path(config["runtime_file"]).expanduser().resolve(strict=True)
            runtime = json.loads(path.read_bytes())
            if runtime["model"]["id"] != self.model:
                raise ValueError("Pi runtime model differs from solver selection")
            solver_model({"models": [runtime["model"]]}, self.model)
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", runtime["solver_image"]):
                raise ValueError("Pin the Pi Docker image by immutable ID")
            runtime["npm_cache"] = str(
                (path.parent / runtime["npm_cache"]).resolve(strict=True)
            )
            runtime.setdefault("docker_host", "unix:///var/run/docker.sock")
            runtime.setdefault("timeout_sec", 300)
            if (
                type(runtime["timeout_sec"]) not in (int, float)
                or not math.isfinite(runtime["timeout_sec"])
                or runtime["timeout_sec"] <= 0
            ):
                raise ValueError("Invalid solver timeout")
            if "reasoning_effort" in config:
                runtime["reasoning_effort"] = config["reasoning_effort"]
            self.runtime = runtime
        elif self.model != "offline-python" or "runtime_file" in config:
            raise ValueError(
                "Python trading requires offline-python without a provider"
            )
        self.resolved_identity = {
            "benchmark_id": "trading",
            "freeze_id": plan.freeze_id,
            "release": self.release.digest,
            "model": self.model,
            "runtime_digest": canonical_digest(self.runtime or {}),
            "inner_agent_selection": dict(inner_agent_selection.identity),
            "implementation": {
                m.__name__: digest(Path(m.__file__).read_bytes())
                for m in (engine, trial, pi, release)
            },
        }
        if self.release.news:
            self.resolved_identity["variant"] = "Trading-News"
            self.resolved_identity["implementation"].update(
                {
                    m.__name__: digest(Path(m.__file__).read_bytes())
                    for m in (news, news_tools, calendar)
                }
            )
        super().__init__(self, self.release.held_out)

    def validate_held_out_selection(self, snapshot_digests):
        # Also protect the generic held-out command from bypassing validation.
        from .selection import sealed_choice

        choice = sealed_choice(self.control_root)
        if snapshot_digests != (choice["selected"],):
            raise RunValidationError(
                "Only the validation winner can be paired with the seed"
            )

    def integration_factory(self, *, trusted_root, scope, gateway, **kwargs):
        def bind(config):
            if config.campaign_freeze != self.freeze or config.plan != self.plan:
                raise RunValidationError("Unexpected trading campaign")
            tasks = TradingTasks(
                self, self.release.development, self.root / "development", gateway
            )
            return BenchmarkIntegration(
                benchmark_id=self.benchmark_id,
                development_adapter=tasks,
                campaign_adapter=tasks,
                execution_backend=self,
                trusted_root=trusted_root,
                scope=scope,
                campaign_freeze=self.freeze,
                plan=self.plan,
                resource_identity=self.resolved_identity,
            )

        return bind


def resume_trading(config, identity, **kwargs):
    package = FrozenTrading(config, **kwargs)
    if package.resolved_identity != identity:
        raise RunValidationError("Trading runtime or evaluation rules changed")
    return package
