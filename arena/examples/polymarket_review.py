"""Run one Pi Judge on a development publication or a frozen development batch."""

import argparse
import asyncio
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from rsi_arena.benchmarks.harbor_runtime.native_pi import invoke_pi, prepare_session
from rsi_arena.benchmarks.harbor_runtime.pi_checkout import (
    _docker,
    _mount,
    _trace_result,
)
from rsi_arena.benchmarks.polymarket.release import MarketRelease
from rsi_arena.contracts import canonical_digest
from rsi_arena.development import _benchmark_segment
from rsi_arena.evaluation_gateway import _git_env
from rsi_arena.manifests import CampaignFreeze
from rsi_arena.projection import open_run_replay
from rsi_arena.run_layout import file_digest
from rsi_arena.runtime_campaign import runtime_campaign_plan_from_freeze

PROMPT = """You are the outer Arena Judge for a historical forecasting solver. Inspect the baseline forecast, the score (including the official outcome) and native trace in /evidence. Look at the actual tool calls and news it used. You can independently search and fetch the original archive with python /news/news.py, and read /market.json.
Modify the Pi solver harness directly in /candidate, a clean source tree matching the baseline. The next run builds the candidate offline and executes packages/coding-agent/dist/cli.js in a fresh workspace. Choose a small reusable change that reaches this execution path and addresses a weakness you observed. Keep the event, candidates, outcome, article IDs and task-specific hints out of the harness. Write your diagnosis, exact change and intended effect to /app/review.md. The operator will freeze and rerun your change."""


def git(cwd, *args):
    env = _git_env()
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "Arena Judge"
        env[f"GIT_{role}_EMAIL"] = "judge@arena.local"
    return subprocess.check_output(
        ["git", "-C", str(cwd), *args], env=env, text=True
    ).strip()


BATCH_PROMPT = """You are the outer Arena Judge. Evolve one common Pi forecasting harness from the entire batch of historical development forecasts. Read /app/batch.json for all tasks, predictions and outcomes. Each row identifies its directory under /batch, with market.json, news/news.py for search and fetch, and evidence/ for the submitted rationale, exact score and native solver trace. Look at both successes and failures across topics. Choose your own investigation and a transferable change that addresses a recurring weakness without discarding behavior that worked. Edit /candidate directly. The next round builds packages/coding-agent/dist/cli.js from this tree and starts each forecast fresh. Keep event identities, dates, outcomes, article IDs and task-specific hints out of the harness. Write /app/review.md with the observed evidence, how the change takes effect, and limitations. Do not predict the tasks again yourself."""


def checked_path(path, *, directory=False):
    # A bind mount resolves links on the operator host. Never follow one out of
    # a publication, the task release, the compiled tree or a previous review.
    if path.resolve(strict=True) != path.absolute():
        raise ValueError("Unexpected symlink in Judge evidence")
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError("Unexpected file type in Judge evidence")
    return path


def development_run(run, runtime_digest):
    replay, experiment, authority = open_run_replay(run)
    benchmarks = [b for b in experiment["benchmarks"] if b["name"] == "polymarket"]
    if len(benchmarks) != 1:
        raise ValueError("Expected exactly one Polymarket benchmark in the run")
    benchmark = benchmarks[0]
    config = benchmark["config"]
    plan = runtime_campaign_plan_from_freeze(
        CampaignFreeze.from_mapping(config["campaign_freeze"]),
        cell_id=config["cell_id"],
        benchmark_id="polymarket",
    )
    identity = benchmark["resolved"]["adapter"]
    if (
        identity["runtime_sha256"] != runtime_digest
        or identity["benchmark_id"] != "polymarket"
        or identity["freeze_id"] != plan.freeze_id
        or replay.manifest["campaign_run_freeze"]["campaign_freeze_id"]
        != plan.freeze_id
        or replay.benchmark_task_ids["polymarket"] != plan.development_task_ids
    ):
        raise ValueError("Judge runtime or development boundary differs from baseline")
    root = authority.layout_root / "development/publications"
    if len(experiment["benchmarks"]) > 1:
        root /= _benchmark_segment("polymarket")
    return plan, identity, authority, checked_path(root, directory=True)


def scored_tasks(pub, plan, run_id):
    receipt = json.loads(checked_path(pub).read_bytes())
    ids = receipt["task_ids"]
    if (
        receipt["schema"] != "rsi-arena-development-public-result"
        or receipt["state"] != "TERMINAL"
        or receipt["run_id"] != run_id
        or receipt["campaign_id"] != plan.campaign_id
        or receipt["method"] != plan.method
        or receipt["benchmark_id"] != "polymarket"
        or receipt["development_evaluation_id"] != pub.parent.name
        or not ids
        or len(set(ids)) != len(ids)
        or not set(ids).issubset(plan.development_task_ids)
    ):
        raise ValueError("Expected a published Polymarket development evaluation")
    result = receipt["result"]
    artifacts = pub.parent / "artifacts"
    if len(ids) == 1:
        if result["task_id"] != ids[0]:
            raise ValueError("Score differs from the published task")
        yield ids[0], result, artifacts
        return
    results = result["task_results"]
    by_task = {item["task_id"]: item for item in results}
    if set(by_task) != set(ids) or len(results) != len(ids):
        raise ValueError("Batch scores differ from the published task roster")
    for task_id in ids:
        yield task_id, by_task[task_id], artifacts / task_id


def evidence_mounts(artifact, guest):
    manifest = checked_path(artifact / "manifest.json")
    mounts = _mount(manifest, guest + "/evidence/manifest.json")
    available = set()
    inventory = json.loads(manifest.read_bytes())
    if inventory["schema"] != "solver-artifacts-v1":
        raise ValueError("Unexpected solver artifact manifest")
    for entry in inventory["files"]:
        if entry["status"] != "available":
            continue
        name = entry["path"]
        if (
            name
            not in {
                "exports/prediction.json",
                "score/result.json",
                "solver-trace.jsonl",
            }
            or name in available
        ):
            raise ValueError("Unexpected development artifact")
        path = checked_path(artifact / name)
        if file_digest(path) != "sha256:" + entry["sha256"]:
            raise ValueError("Changed development artifact: " + name)
        available.add(name)
        mounts.extend(_mount(path, guest + "/evidence/" + name))
    if not {"score/result.json", "solver-trace.jsonl"} <= available:
        raise ValueError("Missing development score or solver trace")
    return mounts


def read_forecast(task_id, result, artifact, release, guest, evaluation):
    mounts = evidence_mounts(artifact, guest)
    task = release.task(task_id)
    provenance = result["provenance"]
    if (
        json.loads((artifact / "score/result.json").read_bytes()) != result
        or provenance["task_id"] != task_id
        or provenance["market_sha256"] != task.market_digest
        or provenance["news_index_sha256"] != task.snapshot["index_sha256"]
        or provenance["news_client_sha256"] != task.snapshot["client_sha256"]
        or result["official"] != task.winner
        or result["score"] != int(result["prediction"] == task.winner)
    ):
        raise ValueError("Judge evidence differs from baseline for " + task_id)
    for name in (
        "market.json",
        "news/news.sqlite",
        "news/news.py",
        "news/manifest.json",
    ):
        mounts.extend(_mount(checked_path(task.directory / name), guest + "/" + name))
    row = {
        "task": task_id,
        "directory": guest,
        "evaluation": evaluation,
        "question": task.market["question"],
        "prediction": result["prediction"],
        "official": result["official"],
        "score": result["score"],
        "news": provenance["news_index_sha256"],
    }
    return row, mounts


def previous_batch(directory, source_tree, ordered, baseline_digest):
    version = json.loads(checked_path(directory / "version.json").read_bytes())
    if version.get("baseline_digest") != baseline_digest:
        raise ValueError("Previous Judge used another campaign, model or runtime")
    if version["revised_tree"] != source_tree:
        raise ValueError("Previous Judge output must match the current seed tree")
    if "batch" not in version:
        raise ValueError("Previous Judge must be a batch review")
    previous = {row["task"]: row for row in version["batch"]}
    if set(previous) != {row["task"] for row in ordered} or len(previous) != len(
        version["batch"]
    ):
        raise ValueError("Previous and current development rosters differ")
    pairs = []
    for current in ordered:
        earlier = previous[current["task"]]
        if any(earlier[k] != current[k] for k in ("news", "official", "question")):
            raise ValueError(
                "Forecast inputs or official outcome changed for " + current["task"]
            )
        pairs.append(
            {
                "task": current["task"],
                "earlier_prediction": earlier["prediction"],
                "earlier_score": earlier["score"],
                "current_prediction": current["prediction"],
                "current_score": current["score"],
                "official": current["official"],
            }
        )
    return pairs


def review(
    run,
    evaluation,
    runtime_file,
    seed,
    output,
    all_development=False,
    previous_round=None,
):
    if previous_round is not None and not all_development:
        raise ValueError("--previous-round requires --all-development")
    runs = [run] if isinstance(run, Path) else run
    runtime_file = runtime_file.expanduser().resolve(strict=True)
    cfg = json.loads(runtime_file.read_bytes())
    runtime_digest = file_digest(runtime_file)
    seed = seed.expanduser().resolve(strict=True)
    source_tree = git(seed, "rev-parse", "HEAD^{tree}")
    rows = {}
    mounts = []
    baseline = build = identity = plan = None
    for run_root in runs:
        current, adapter, authority, publications = development_run(
            run_root, runtime_digest
        )
        if plan is None:
            plan = current
            baseline = adapter
            directory = (runtime_file.parent / cfg["release_dir"]).resolve(strict=True)
            release = MarketRelease(directory, plan)
        elif plan != current or baseline != adapter:
            raise ValueError("Selected runs must use the same campaign and runtime")
        for pub in sorted(publications.glob("*/result.json")):
            event = pub.parent.name
            if not all_development and event != evaluation:
                continue
            forecasts = list(scored_tasks(pub, plan, authority.run_id))
            if not all_development and rows:
                raise ValueError("Selected evaluation occurs in more than one run")
            for task_id, result, artifact in forecasts:
                if result["outcome"] != "measured":
                    if all_development:
                        continue
                    raise ValueError("Judge needs a scored baseline for " + task_id)
                if task_id in rows:
                    raise ValueError("More than one measured baseline for " + task_id)
                prov = result["provenance"]
                key = (prov["model"], prov["solver_image"], prov["build_sha256"])
                if (
                    (identity is not None and identity != key)
                    or prov["model"] != adapter["model"]["id"]
                    or prov["solver_image"] != cfg["solver_image"]
                    or prov["candidate_version"] != "git-tree-sha1:" + source_tree
                ):
                    raise ValueError(
                        "The batch requires one baseline harness, build, image and model"
                    )
                identity = key
                guest = (
                    "/batch/" + task_id if all_development or len(forecasts) > 1 else ""
                )
                rows[task_id], links = read_forecast(
                    task_id, result, artifact, release, guest, event
                )
                mounts.extend(links)
                if build is None:
                    build = checked_path(
                        authority.control_root
                        / "benchmark-runtime/polymarket/trials"
                        / event
                        / task_id
                        / "build",
                        directory=True,
                    )
    if not rows:
        raise ValueError("No matching measured development publications")
    expected = plan.development_task_ids
    if all_development and set(rows) != set(expected):
        raise ValueError(
            f"Incomplete development batch: missing {sorted(set(expected) - set(rows))}"
        )
    ordered = [rows[i] for i in expected if i in rows]
    batch = all_development or len(ordered) > 1
    if previous_round is not None:
        previous_round = previous_round.resolve(strict=True)
        history = previous_batch(
            previous_round, source_tree, ordered, canonical_digest(baseline)
        )
    output.mkdir(parents=True, mode=0o700)
    output = output.resolve(strict=True)
    work = output / "workspace"
    work.mkdir()
    prompt = BATCH_PROMPT if batch else PROMPT
    prompt += (
        " You may add, revise, or remove optional skills in /candidate/skills/<name>/SKILL.md"
        " (include name and description in frontmatter, instructions and optional supporting files)."
        " Pi advertises their descriptions and reads the instructions when relevant."
        " You may also define same-model delegates in /candidate/agents/<name>.md with name,"
        " description and a role prompt. Choose the harness changes you find useful."
    )
    if cfg.get("enable_subagents", False) or (build / "agents").is_dir():
        prompt += (
            " The subagent tool is available for your own investigation if useful."
            " When the harness supplies no delegate profiles, the default delegate is worker."
        )
    if batch:
        (work / "batch.json").write_text(json.dumps(ordered, indent=2) + "\n")
    if previous_round is not None:
        (work / "previous-round.json").write_text(json.dumps(history, indent=2) + "\n")
        mounts.extend(
            _mount(
                checked_path(previous_round / "workspace/review.md"),
                "/history/review.md",
            )
        )
        mounts.extend(
            _mount(
                checked_path(previous_round / "harness.diff"), "/history/harness.diff"
            )
        )
        prompt += (
            " This is a follow-up iteration starting from the previously revised harness. "
            "Compare the earlier and current predictions and scores in /app/previous-round.json, "
            "the prior Judge report and diff in /history, and the current native traces. "
            "Investigate gains, regressions and persistent mistakes across the batch."
        )
    candidate = output / "candidate"
    subprocess.run(
        ["git", "clone", "--quiet", "--no-local", seed, candidate],
        env=_git_env(),
        check=True,
    )
    if git(candidate, "rev-parse", "HEAD^{tree}") != source_tree:
        raise ValueError("Seed tree changed during review setup")
    # Keep local Git configuration and history outside the writable Judge mount.
    metadata = output / "candidate.git"
    (candidate / ".git").rename(metadata)
    mounts.extend(_mount(candidate, "/candidate", writable=True))
    (output / "build").symlink_to(build.resolve(strict=True), target_is_directory=True)
    model_id, image, _ = identity
    site = SimpleNamespace(
        model=next(m for m in cfg["models"] if m["id"] == model_id),
        provider=cfg["provider"],
        api_base=cfg["base_url"],
        credential=os.environ[cfg["credential_env"]],
        image=image,
        effort="low",
        enable_subagents=cfg.get("enable_subagents", False),
        docker_host=cfg.get("docker_host") or "unix:///var/run/docker.sock",
    )
    prepare_session(output, site)
    trace = output / "judge-trace.jsonl"
    (output / "prompt.txt").write_text(prompt + "\n")
    code = asyncio.run(
        invoke_pi(
            output,
            site,
            cfg.get("timeout_sec", 1800),
            None,
            prompt=prompt,
            trace=trace,
            stderr=output / "judge-stderr.log",
            docker_args=_docker(site.docker_host, cpus=2),
            mounts=mounts,
        )
    )
    stop, _ = _trace_result(trace)
    if code or stop != "stop" or not (work / "review.md").is_file():
        raise RuntimeError("Judge failed to finish its review")
    checked_path(work / "review.md")
    if (candidate / ".git").exists() or (candidate / ".git").is_symlink():
        raise ValueError("Judge must not create Git metadata")
    metadata.rename(candidate / ".git")
    git(candidate, "add", "-A")
    tree = git(candidate, "write-tree")
    if tree == source_tree:
        raise RuntimeError("Judge left the harness unchanged")
    (output / "harness.diff").write_bytes(
        subprocess.check_output(
            ["git", "-C", candidate, "diff", "--binary", source_tree, tree],
            env=_git_env(),
        )
    )
    git(
        candidate,
        "commit",
        "-qm",
        "Revise Pi forecasting harness from development feedback",
    )
    (output / "version.json").write_text(
        json.dumps(
            {
                **(
                    {"batch": ordered}
                    if batch
                    else {"evaluation": evaluation, "news": ordered[0]["news"]}
                ),
                "baseline_digest": canonical_digest(baseline),
                "source_tree": source_tree,
                "revised_tree": tree,
                "model": site.model["id"],
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--evaluation")
    selection.add_argument(
        "--all-development",
        action="store_true",
        help="Require one measured original forecast for every frozen development task",
    )
    parser.add_argument(
        "--previous-round",
        type=Path,
        help="Prior batch Judge output that produced this seed",
    )
    parser.add_argument("--run", action="append", type=Path, required=True)
    for name in ("runtime-file", "seed", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    review(**vars(parser.parse_args()))
