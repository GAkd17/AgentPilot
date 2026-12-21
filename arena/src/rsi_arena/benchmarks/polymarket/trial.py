"""One isolated forecast. Only the operator grades the submitted direction."""

import asyncio
import hashlib
import json
import subprocess
import time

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
from rsi_arena.development import DevelopmentArtifact, DevelopmentExecution

SOLVER_TRACE_NAME = "solver-trace.jsonl"
PROMPT = """Forecast the binary market in /market.json as of its stated cutoff. Use only the frozen news for factual evidence. Search with python /news/news.py search 'query' and read an article with python /news/news.py fetch DOC_ID. Write /app/prediction.json with prediction ("Yes" or "No"), rationale (a string), and citations (an array of integer doc_ids)."""


def summarize(rows):
    scores = [r["score"] for r in rows if r["outcome"] == "measured"]
    return {
        "outcome": "measured" if scores else "inconclusive",
        "score": sum(scores) / len(scores) if scores else None,
        "n_expected": len(rows),
        "n_conclusive": len(scores),
        "n_inconclusive": len(rows) - len(scores),
        "coverage": len(scores) / len(rows),
    }


def _manifest(expected, artifacts):
    actual = {item.path: item.content for item in artifacts}
    files = []
    for path, media in expected.items():
        data = actual.get(path)
        files.append(
            {
                "path": path,
                "media_type": media,
                "expected": True,
                "status": "available" if data is not None else "missing",
                "size_bytes": len(data) if data is not None else None,
                "sha256": hashlib.sha256(data).hexdigest()
                if data is not None
                else None,
                "reason": None if data is not None else "missing",
            }
        )
    return json.dumps({"schema": "solver-artifacts-v1", "files": files}).encode()


def run_trial(site, candidate, task_id, root):
    started = time.monotonic()
    task = site.release.task(task_id)
    work = root / "workspace"
    work.mkdir(parents=True)
    trace = root / SOLVER_TRACE_NAME
    mounts = _mount(task.directory / "market.json", "/market.json")
    for name in ("news.sqlite", "news.py", "manifest.json"):
        mounts.extend(_mount(task.directory / "news" / name, "/news/" + name))
    build = {}
    try:
        build = _build(
            candidate, root, site.image, site.npm_cache, site.docker_host, site.timeout
        )
        prepare_session(root, site)
        code = asyncio.run(
            invoke_pi(
                root,
                site,
                site.timeout,
                None,
                prompt=PROMPT,
                trace=trace,
                stderr=root / "solver-stderr.log",
                docker_args=_docker(site.docker_host, cpus=2),
                mounts=mounts,
            )
        )
    except TimeoutError:
        code = None
    except subprocess.CalledProcessError as exc:
        code = exc.returncode
    stop, calls = _trace_result(trace)
    status = (
        "timed_out"
        if code is None
        else "completed"
        if code == 0 and stop == "stop"
        else "failed"
    )
    prediction = None
    public = []
    try:
        data = read_bounded_trial_file(work, "prediction.json", maximum=1024 * 1024)
    except (TrialFileMissing, TrialFileBoundaryError):
        data = None
    if data is not None:
        public.append(DevelopmentArtifact("exports/prediction.json", data))
        try:
            submission = json.loads(data)
        except (ValueError, RecursionError):
            submission = None
        if isinstance(submission, dict) and submission.get("prediction") in (
            "Yes",
            "No",
        ):
            prediction = submission["prediction"]
    score = int(prediction == task.winner) if status == "completed" else None
    outcome = "measured" if score is not None else "inconclusive"
    row = {"task_id": task_id, "outcome": outcome, "score": score}
    provenance = {
        **build,
        "task_id": task_id,
        "market_sha256": task.market_digest,
        "news_index_sha256": task.snapshot["index_sha256"],
        "news_client_sha256": task.snapshot["client_sha256"],
        "as_of": task.market["as_of"],
        "model": site.model["id"],
        "solver_image": site.image,
        "last_model_stop": stop,
    }
    result = {
        **summarize([row]),
        "task_id": task_id,
        "task_results": [row],
        "execution_status": status,
        "provenance": provenance,
        "prediction": prediction,
        "official": task.winner,
    }
    if status != "completed":
        result["reason"] = f"Pi ended with {status} (stop={stop})"
    elif prediction is None:
        result["reason"] = "Missing or invalid binary prediction"
    _json(root / "trial.json", result)
    public.append(
        DevelopmentArtifact("score/result.json", (root / "trial.json").read_bytes())
    )
    if trace.is_file():
        public.append(DevelopmentArtifact(SOLVER_TRACE_NAME, trace.read_bytes()))
    expected = {
        "exports/prediction.json": "application/json",
        "score/result.json": "application/json",
        SOLVER_TRACE_NAME: "application/x-ndjson",
    }
    public.append(DevelopmentArtifact("manifest.json", _manifest(expected, public)))
    return DevelopmentExecution(
        outcome=outcome,
        result=result,
        usage={
            "tasks": [
                {
                    "task_id": task_id,
                    "calls": calls,
                    "wall_seconds": time.monotonic() - started,
                }
            ]
        },
        trajectory=(
            {
                "event": "forecast_scored",
                "task_id": task_id,
                "execution_status": status,
            },
        ),
        artifacts=tuple(public),
    )
