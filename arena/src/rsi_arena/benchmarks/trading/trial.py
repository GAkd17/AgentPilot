"""Run a frozen policy with only past bars. All fills and metrics belong to the host."""

import json
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

from rsi_arena.benchmarks.harbor_runtime.trial_files import (
    TrialFileBoundaryError as FileBoundaryError,
)
from rsi_arena.benchmarks.harbor_runtime.trial_files import (
    TrialFileMissing as FileMissing,
)
from rsi_arena.benchmarks.harbor_runtime.trial_files import (
    read_bounded_trial_file as read_bounded_file,
)
from rsi_arena.development import DevelopmentArtifact, DevelopmentExecution
from rsi_arena.development_feedback import MANIFEST_NAME, SOLVER_TRACE_NAME
from rsi_arena.open_learning import artifact_manifest

from . import engine
from .news import mounted_news
from .pi import PiSolver

# The isolated worker can import only the standard library and the policy file.
_WORKER = """
import json, resource, runpy, sys
resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
resource.setrlimit(resource.RLIMIT_AS, (536870912, 536870912))
observation = json.load(sys.stdin)
if "news" in observation:
    sys.path.insert(0, "/news")
decide = runpy.run_path("/strategy.py")["decide"]
print(json.dumps(decide(observation), allow_nan=False))
"""


class BenchmarkResourceUnavailable(RuntimeError):
    """Do not rank a candidate when the host could not run a decision."""

    def __init__(self, *, usage_calls=()):
        super().__init__("Trading solver runtime unavailable")
        self.usage_calls = tuple(usage_calls)


def _worker_namespace():
    """Expose the running Python interpreter and stdlib to an offline sandbox."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise BenchmarkResourceUnavailable()
    command = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--cap-drop",
        "ALL",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    for path in ("/lib", "/lib64", "/usr/lib"):
        if Path(path).exists():
            command += ["--ro-bind", path, path]
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    stdlib = Path(sysconfig.get_path("stdlib")).resolve(strict=True)
    command += [
        "--ro-bind",
        str(Path(sys.executable).resolve(strict=True)),
        "/python/bin/python3",
        "--ro-bind",
        str(stdlib),
        f"/python/lib/{version}",
    ]
    for extra in ("site-packages", "dist-packages"):
        if (stdlib / extra).is_dir():
            command += ["--tmpfs", f"/python/lib/{version}/{extra}"]
    for lib in (Path(sys.base_prefix) / "lib").glob(f"lib{version}*.so*"):
        if lib.is_file():
            command += ["--ro-bind", str(lib.resolve()), f"/python/lib/{lib.name}"]
    return command


class PythonSolver:
    """Small, deterministic, network-free alternative to the model harness."""

    def __init__(self, candidate, root):
        self.calls = []
        self.trace = root / SOLVER_TRACE_NAME
        self.trace.touch(exist_ok=False)
        self.policy = root / "strategy.py"
        try:
            code = read_bounded_file(
                candidate.checkout_path, "strategy.py", maximum=1024**2
            )
        except (FileBoundaryError, FileMissing) as exc:
            raise engine.InvalidDecision("Missing or unsafe strategy.py") from exc
        self.policy.write_bytes(code)
        self.command = [
            *_worker_namespace(),
            "--ro-bind",
            str(self.policy),
            "/strategy.py",
            "--chdir",
            "/tmp",
            "--",
            "/python/bin/python3",
            "-I",
            "-S",
            "-c",
            _WORKER,
        ]

    def decide(self, observation):
        command = self.command
        if "news" in observation:
            command = [
                command[0],
                "--ro-bind",
                str(self.news_directory),
                "/news",
                *command[1:],
            ]
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            try:
                run = subprocess.run(
                    command,
                    input=json.dumps(observation).encode(),
                    stdout=out,
                    stderr=err,
                    env={},
                    timeout=60,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                # CPU time is enforced in the worker. A stalled sandbox or
                # saturated host must not silently change a validation ranking.
                raise BenchmarkResourceUnavailable() from exc
            if run.returncode:
                err.seek(0)
                reason = err.read(2048).decode(errors="replace")
                if reason.startswith("bwrap:"):
                    raise BenchmarkResourceUnavailable()
                raise engine.InvalidDecision("Strategy failed: " + reason)
            out.seek(0)
            try:
                action = json.loads(out.read(1024**2 + 1))
            except (ValueError, RecursionError) as exc:
                raise engine.InvalidDecision("Expected one JSON decision") from exc
        with self.trace.open("a") as trace:
            trace.write(
                json.dumps({"as_of": observation["as_of"], "action": action}) + "\n"
            )
        return action


@contextmanager
def solver_for(package, candidate, root: Path):
    root.mkdir(parents=True, exist_ok=False)
    if package.runtime is None:
        yield PythonSolver(candidate, root)
    else:
        try:
            solver = PiSolver(package.runtime, candidate, root, None)
        except RuntimeError as exc:
            raise BenchmarkResourceUnavailable() from exc
        try:
            yield solver
        finally:
            solver.close()


def summarize(rows):
    # A resource failure aborts the trial before any score can enter the ranking.
    return {
        "outcome": "measured",
        "score": sum(row["score"] for row in rows) / len(rows),
        "n_expected": len(rows),
        "n_conclusive": len(rows),
        "n_inconclusive": 0,
        "coverage": 1.0,
    }


def run_trial(package, candidate, task_id, root, rollout=None):
    started = time.monotonic()
    release = package.release
    first = release.starts[task_id]
    state = solver = None
    reason = None
    metrics = {}

    try:
        with solver_for(package, candidate, root) as solver:
            for i in range(first, first + release.horizon):
                visible = engine.observation(release.history(i), state, release.rules)
                skip_reason = None
                with (
                    mounted_news(solver, getattr(release, "news", None), visible, root),
                    rollout(task_id) if rollout else nullcontext() as ticket,
                ):
                    if ticket is not None:
                        ticket.start()
                    try:
                        action = solver.decide(visible)
                    except engine.InvalidDecision as exc:
                        action, skip_reason = None, str(exc)
                    except BenchmarkResourceUnavailable:
                        raise
                    except RuntimeError as exc:
                        raise BenchmarkResourceUnavailable(
                            usage_calls=solver.calls
                        ) from exc
                state = engine.step(
                    state,
                    action,
                    release.days[i],
                    release.rules,
                    skip_reason=skip_reason,
                )
                if "news" in visible:
                    state["ledger"][-1]["news"] = visible["news"]
    except engine.InvalidDecision as exc:
        score, reason = 0.0, str(exc)
    else:
        metrics = engine.metrics(state, release.rules)
        score = metrics["score"]
    row = {
        "task_id": task_id,
        "outcome": "measured",
        "score": score,
    }
    result = {
        **summarize([row]),
        "task_results": [row],
        "execution_status": "completed",
        "metrics": metrics,
        "reason": reason,
        "provenance": {
            "candidate_version": "git-tree-sha1:" + candidate.tree_sha,
            "release": release.digest,
            "model": package.model,
            "start_as_of": release.days[first - 1]["date"],
            "first_fill": release.days[first]["date"],
            "last_close": release.days[first + release.horizon - 1]["date"],
            "sessions_settled": len(state["ledger"]) if state else 0,
            **getattr(solver, "build", {}),
        },
    }
    payload = json.dumps(result, allow_nan=False).encode()
    (root / "trial.json").write_bytes(payload)
    ledger = json.dumps(state["ledger"] if state else [], allow_nan=False).encode()
    (root / "ledger.json").write_bytes(ledger)
    artifacts = [
        DevelopmentArtifact("score/result.json", payload),
        DevelopmentArtifact("exports/ledger.json", ledger),
    ]
    trace = root / SOLVER_TRACE_NAME
    if trace.exists():
        artifacts.append(DevelopmentArtifact(SOLVER_TRACE_NAME, trace.read_bytes()))
    manifest = artifact_manifest(
        {
            "score/result.json": "application/json",
            "exports/ledger.json": "application/json",
            SOLVER_TRACE_NAME: "application/x-ndjson",
        },
        artifacts,
    )
    artifacts.append(DevelopmentArtifact(MANIFEST_NAME, json.dumps(manifest).encode()))
    usage = {
        "task_id": task_id,
        "wall_seconds": time.monotonic() - started,
        "calls": getattr(solver, "calls", []),
    }
    return DevelopmentExecution(
        outcome=row["outcome"],
        result=result,
        usage={"tasks": [usage]},
        trajectory=(
            {"event": "trading_episode", **row, "execution_status": "completed"},
        ),
        artifacts=tuple(artifacts),
    )
