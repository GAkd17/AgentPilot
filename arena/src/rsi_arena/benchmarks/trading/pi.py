"""One offline-built Pi candidate per episode, one isolated session per close."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from rsi_arena.benchmarks.harbor_runtime.native_pi import invoke_pi, prepare_session
from rsi_arena.benchmarks.harbor_runtime.pi_checkout import (
    _build,
    _docker,
    _json,
    _mount,
    _trace_result,
)
from rsi_arena.benchmarks.harbor_runtime.trial_files import (
    TrialFileBoundaryError,
    TrialFileMissing,
    read_bounded_trial_file,
)
from rsi_arena.development_feedback import SOLVER_TRACE_NAME

from .engine import WEIGHT_TOLERANCE
from .news import NEWS_PROMPT

PROMPT = (
    "You are trading a simulated long-only portfolio. Read /observation.json. "
    "Use only the available history through this close and the current account. "
    "Decide today for execution at the next session's open. Write /app/decision.json "
    'as {"target_weights":{"SYMBOL":0.5},"cash_weight":0.5,"reason":"..."}. '
    "Replace SYMBOL with names from symbols. Omitted symbols have weight zero. Use finite "
    "nonnegative weights summing to one including cash. No leverage. "
    f"Rounding errors up to {WEIGHT_TOLERANCE} are automatically normalized. "
    "An invalid order skips this rebalance and preserves shares and cash. "
    "Supply a nonblank reason up to 2000 characters. Your score depends on net "
    "return relative to equal-weight buy-and-hold."
)


def _unique_fields(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate field in decision")
    return result


def _decision(workspace: Path) -> dict:
    try:
        raw = read_bounded_trial_file(workspace, "decision.json", maximum=1024 * 1024)
        decision = json.loads(raw, object_pairs_hook=_unique_fields)
        # Also catches overflow to infinity in otherwise valid numeric literals.
        json.dumps(decision, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (TrialFileBoundaryError, TrialFileMissing, ValueError, RecursionError):
        return {}
    return decision if isinstance(decision, dict) else {}


class PiSolver:
    """The controller owns rollout tickets, market time, account state and scoring."""

    def __init__(self, runtime: dict, candidate, root: Path, ticket=None):
        # The controller confirms a launch ticket before each daily decision.
        self.runtime = runtime
        self.root = root
        self.trace = root / SOLVER_TRACE_NAME
        self.calls: list[dict] = []
        self._day = 0
        self._checkout = None
        self.credential = os.environ.get(runtime["credential_env"])
        if not self.credential:
            raise RuntimeError("Missing Pi provider credential")
        self.provider = runtime["provider"]
        self.model = runtime["model"]
        self.api_base = runtime["base_url"]
        self.image = runtime["solver_image"]
        self.effort = runtime.get("reasoning_effort", "low")
        self.docker_host = runtime.get("docker_host")
        try:
            root.mkdir(parents=True, exist_ok=True)
            self.trace.touch(exist_ok=False)
            # A compiled checkout can be hundreds of MB per trajectory. Persist
            # the build log and identity but discard the temporary dependencies.
            self._checkout = TemporaryDirectory(prefix="checkout-", dir=root)
            checkout = Path(self._checkout.name)
            self.build_dir = checkout / "build"
            try:
                self.build = _build(
                    candidate,
                    checkout,
                    self.image,
                    Path(runtime["npm_cache"]),
                    self.docker_host,
                )
            finally:
                log = checkout / "build.log"
                if log.is_file():
                    log.replace(root / "build.log")
            _json(root / "build.json", self.build)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            self.close()
            raise RuntimeError("Failed to build the frozen Pi candidate") from exc

    def close(self):
        if self._checkout is not None:
            self._checkout.cleanup()
            self._checkout = None

    def decide(self, observation: dict) -> dict:
        if self._checkout is None:
            raise RuntimeError("Trading Pi solver is closed")
        self._day += 1
        day = self.root / f"day-{self._day:04d}"
        trace = day / SOLVER_TRACE_NAME
        try:
            # Never remount yesterday's output, Pi session or writable files.
            day.mkdir()
            (day / "workspace").mkdir(mode=0o700)
            _json(day / "observation.json", observation)
            try:
                code = asyncio.run(self._launch(day, trace))
            finally:
                # Keep usage for completed turns even if the next call timed out.
                if trace.exists():
                    with trace.open("rb") as source, self.trace.open("ab") as target:
                        shutil.copyfileobj(source, target)
                    stop, calls = _trace_result(trace)
                    self.calls.extend(calls)
                else:
                    stop = None
        except TimeoutError as exc:
            self.close()
            raise RuntimeError("Trading Pi decision timed out") from exc
        except (
            ImportError,
            OSError,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            self.close()
            raise RuntimeError("Trading Pi launch or trace failed") from exc
        if code != 0 or stop != "stop":
            self.close()
            raise RuntimeError(f"Trading Pi session failed (exit={code}, stop={stop})")
        return _decision(day / "workspace")

    async def _launch(self, day: Path, trace: Path) -> int:
        prepare_session(day, self)
        prompt = PROMPT
        mounts = _mount(day / "observation.json", "/observation.json")
        if getattr(self, "news_directory", None):
            mounts.extend(_mount(self.news_directory, "/news"))
            prompt += NEWS_PROMPT
        return await invoke_pi(
            day,
            self,
            self.runtime["timeout_sec"],
            None,
            prompt=prompt,
            trace=trace,
            stderr=day / "stderr.log",
            docker_args=[*_docker(self.docker_host, cpus=2), "--memory=4g"],
            mounts=mounts,
            build_dir=self.build_dir,
            persist_session=False,
        )
