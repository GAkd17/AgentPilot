"""Bind a frozen Polymarket release and Pi runtime to AgentPilot's Arena."""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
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
from rsi_arena.run_layout import RunValidationError, TaskEvaluationOutcome, file_digest
from rsi_arena.runtime_campaign import (
    assert_development_slots,
    runtime_campaign_plan_from_freeze,
)

from .release import MarketRelease
from .trial import PROMPT, run_trial, summarize

# Every model field is visible to the candidate and recorded in experiment.json.
_PUBLIC_MODEL_FIELDS = {
    "id",
    "name",
    "reasoning",
    "thinkingLevelMap",
    "input",
    "inputLimits",
    "cost",
    "promptCache",
    "contextWindow",
    "maxTokens",
    "samplingParams",
    "samplingParamsByThinkingLevel",
    "compat",
}


def solver_model(runtime, model_id):
    models = [m for m in runtime["models"] if m["id"] == model_id]
    if len(models) != 1:
        raise ValueError("Expected one matching Polymarket solver model")
    if set(models[0]) - _PUBLIC_MODEL_FIELDS:
        raise ValueError("Pi model entries may only contain public model metadata")
    return models[0]


class ForecastTasks:
    benchmark_id = "polymarket"

    def __init__(self, package, ids, root, gateway, concurrency=1):
        self.package = package
        self.frozen_task_ids = tuple(ids)
        self.root = root
        self.gateway = gateway
        self.concurrency = concurrency
        self.evaluator_digest = canonical_digest(package.resolved_identity)

    def check(self, task_id):
        if task_id not in self.frozen_task_ids:
            raise RunValidationError("Polymarket task outside the selected boundary")

    def public_material(self, task_id):
        self.check(task_id)
        task = self.package.release.task(task_id)
        return DevelopmentMaterial(
            task_id,
            {**task.market, "news_snapshot": task.snapshot},
            tuple(
                DevelopmentArtifact(
                    "news/" + name, (task.directory / "news" / name).read_bytes()
                )
                for name in ("manifest.json", "news.py", "news.sqlite")
            ),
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
            raise RunValidationError("Expected distinct Polymarket development tasks")
        for task_id in task_ids:
            self.check(task_id)
        candidate = self.gateway.materialize(stable_code_view)
        try:
            self.gateway.validate(candidate)

            def forecast(task_id):
                root = self.root / development_evaluation_id / task_id
                return run_trial(self.package, candidate, task_id, root)

            if len(task_ids) == 1:
                return forecast(task_ids[0])
            with ThreadPoolExecutor(
                max_workers=min(self.concurrency, len(task_ids))
            ) as pool:
                trials = list(pool.map(forecast, task_ids))
        finally:
            self.gateway.release(candidate)
        rows = [dict(trial.result) for trial in trials]
        result = {**summarize(rows), "task_results": rows}
        return DevelopmentExecution(
            outcome=result["outcome"],
            result=result,
            usage={"tasks": [t.usage["tasks"][0] for t in trials]},
            trajectory=tuple(event for t in trials for event in t.trajectory),
            artifacts=tuple(
                DevelopmentArtifact(f"{task_id}/{item.path}", item.content)
                for task_id, trial in zip(task_ids, trials, strict=True)
                for item in trial.artifacts
            ),
        )

    def resolve_tasks(self, plan, sample_slots):
        if plan != self.package.plan:
            raise RunValidationError("Unexpected Polymarket campaign")
        slots = assert_development_slots(plan, sample_slots)
        for slot in slots:
            self.check(slot.task_id)
        return tuple(
            TaskRef(
                s.task_id,
                benchmark_id=self.benchmark_id,
                meta={"measurement_seed": s.measurement_seed},
            )
            for s in slots
        )

    def evaluate_task(self, candidate, task):
        self.gateway.validate(candidate)
        self.check(task.task_id)
        if task.benchmark_id != self.benchmark_id:
            raise RunValidationError("Unexpected benchmark")
        root = self.root / ("evaluation-" + uuid4().hex) / task.task_id
        trial = run_trial(self.package, candidate, task.task_id, root)
        usage = trial.usage["tasks"][0]
        calls = usage["calls"]

        def total(field):
            if calls and all(field in call for call in calls):
                return sum(call[field] for call in calls)
            return None

        inputs, outputs, cache = map(
            total, ("input_tokens", "output_tokens", "cache_read_tokens")
        )
        return TaskEvaluationOutcome(
            outcome=trial.outcome,
            score=trial.result["score"],
            summary=trial.result.get("reason"),
            artifact_refs={"trial": str(root / "trial.json")},
            provenance=trial.result["provenance"],
            wall_seconds=usage["wall_seconds"],
            input_tokens=inputs,
            output_tokens=outputs,
            cache_tokens=cache,
            token_status="reported" if None not in (inputs, outputs) else "missing",
            cache_token_status="reported" if cache is not None else "missing",
        )


class FrozenPolymarket:
    benchmark_id = "polymarket"

    def __init__(self, config, *, control_root, inner_agent_selection):
        if inner_agent_selection.ref != "builtin:pi" or inner_agent_selection.config:
            raise ValueError(
                "Polymarket expects builtin:pi and operator runtime settings"
            )
        self.freeze = CampaignFreeze.from_mapping(config["campaign_freeze"])
        self.plan = runtime_campaign_plan_from_freeze(
            self.freeze, cell_id=config["cell_id"], benchmark_id=self.benchmark_id
        )
        self.root = control_root / "benchmark-runtime/polymarket"
        path = Path(config["runtime_file"]).expanduser().resolve(strict=True)
        runtime = json.loads(path.read_bytes())
        self.release = MarketRelease(path.parent / runtime["release_dir"], self.plan)
        self.model = solver_model(runtime, config["model"])
        self.effort = config.get("reasoning_effort", "low")
        self.npm_cache = (path.parent / runtime["npm_cache"]).resolve(strict=True)
        self.provider = runtime["provider"]
        self.api_base = runtime["base_url"]
        self.credential = os.environ.get(runtime["credential_env"])
        if not self.credential:
            raise ValueError(
                "Set the Polymarket solver credential environment variable"
            )
        self.image = runtime["solver_image"]
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", self.image):
            raise ValueError("Pin the Polymarket Pi image by immutable ID")
        self.docker_host = runtime.get("docker_host") or "unix:///var/run/docker.sock"
        self.enable_subagents = runtime.get("enable_subagents", False)
        if type(self.enable_subagents) is not bool:
            raise ValueError("enable_subagents must be a boolean")
        self.timeout = runtime.get("timeout_sec", 1800)
        if (
            type(self.timeout) not in (int, float)
            or not math.isfinite(self.timeout)
            or self.timeout <= 0
        ):
            raise ValueError("timeout_sec must be a positive finite number")
        self.resolved_identity = {
            "benchmark_id": self.benchmark_id,
            "freeze_id": self.plan.freeze_id,
            "release": self.plan.source_reference,
            "model": self.model,
            "effort": self.effort,
            "runtime_sha256": file_digest(path),
            "prompt_sha256": canonical_digest(PROMPT),
            "inner_agent": dict(inner_agent_selection.identity),
        }

    def integration_factory(
        self, *, trusted_root, scope, layout, gateway, development_concurrency
    ):
        def bind(config):
            if config.campaign_freeze != self.freeze or config.plan != self.plan:
                raise RunValidationError("Unexpected Polymarket campaign")
            tasks = ForecastTasks(
                self,
                self.plan.development_task_ids,
                self.root / "trials",
                gateway,
                development_concurrency,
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

    def held_out_task_ids_for_evaluator(self):
        return self.release.held_out

    def held_out_evaluation_adapter(self, *, layout, gateway):
        ids = self.release.held_out
        return (
            ForecastTasks(
                self, ids, layout.trusted_runtime_root / self.benchmark_id, gateway
            ),
            tuple(TaskRef(i, benchmark_id=self.benchmark_id) for i in ids),
        )


def resume_polymarket(config, identity, **kwargs):
    package = FrozenPolymarket(config, **kwargs)
    if package.resolved_identity != identity:
        raise RunValidationError("Frozen Polymarket identity changed")
    return package
