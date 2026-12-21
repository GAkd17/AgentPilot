"""Exercise the Judge against real Arena publications, with Pi stubbed offline."""

import json
import runpy
from contextlib import closing
from pathlib import Path

import pytest
from rsi_arena.benchmarks.polymarket import trial
from rsi_arena.benchmarks.polymarket.store import freeze, open_cache
from rsi_arena.contracts import TaskRef
from rsi_arena.experiment import (
    experiment_digest,
    load_experiment_toml,
    resolve_experiment,
    write_experiment,
)
from rsi_arena.manifests import (
    CampaignConfig,
    CampaignFreeze,
    DatasetBoundary,
    freeze_development_set,
    freeze_held_out_set_for_evaluator,
)
from rsi_arena.product_composition import compose_new_generic_run
from rsi_arena.run_layout import file_digest

EXAMPLES = Path(__file__).parents[1] / "examples"
JUDGE = runpy.run_path(str(EXAMPLES / "polymarket_review.py"))
git = JUDGE["git"]
review = JUDGE["review"]
IDS = ("pm-2", "pm-1")
CUTOFF = "2026-11-02T23:59:59+00:00"


def release_fixture(directory):
    cache = directory / "operator.sqlite"
    with closing(open_cache(cache, "2026-11-01", CUTOFF)) as db:
        db.execute(
            "INSERT INTO documents VALUES(1,'url',?,'archive','title','article')",
            (CUTOFF,),
        )
        db.commit()
    tasks = {}
    for task_id in IDS:
        folder = directory / task_id
        freeze(cache, folder / "news")
        market = {
            "market_id": task_id[3:],
            "condition_id": task_id,
            "question": f"Will {task_id} happen?",
            "rules": "Resolve after November 3.",
            "outcomes": ["Yes", "No"],
            "as_of": CUTOFF,
            "scheduled_end": "2026-11-04T00:00:00Z",
        }
        resolution = {
            "condition_id": task_id,
            "closed": True,
            "tokens": [
                {"outcome": "Yes", "winner": True, "price": 1},
                {"outcome": "No", "winner": False, "price": 0},
            ],
        }
        (folder / "market.json").write_text(json.dumps(market))
        (folder / "resolution.json").write_text(json.dumps(resolution))
        tasks[task_id] = {
            "split": "development",
            **{
                name: file_digest(folder / name)
                for name in ("market.json", "resolution.json", "news/manifest.json")
            },
        }
    tasks["pm-3"] = {"split": "held_out"}
    roster = directory / "roster.json"
    roster.write_text(json.dumps({"tasks": tasks}))
    campaign = CampaignConfig.from_mapping(
        {
            "schema": "campaign-config",
            "campaign_id": "forecast",
            "benchmarks": {
                "polymarket": {
                    "source_reference": file_digest(roster),
                    "task_catalog_ref": "fixture",
                }
            },
            "cells": {
                "pi-polymarket": {"method": "codex", "benchmarks": ["polymarket"]}
            },
        }
    )
    boundary = DatasetBoundary(
        freeze_development_set([TaskRef(i, cluster="test") for i in IDS]),
        freeze_held_out_set_for_evaluator("private", ["pm-3"]),
    )
    return CampaignFreeze.create(campaign, {"polymarket": boundary}).as_dict()


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    seed = tmp_path / "pi"
    seed.mkdir()
    git(seed, "init", "-q")
    (seed / "index.js").write_text("initial\n")
    git(seed, "add", "index.js")
    git(seed, "commit", "-qm", "seed")
    runtime = tmp_path / "runtime.json"
    (tmp_path / "npm").mkdir()
    runtime.write_text(
        json.dumps(
            {
                "solver_image": "sha256:" + "a" * 64,
                "models": [{"id": "model"}],
                "npm_cache": "npm",
                "release_dir": "release",
                "provider": "fixture",
                "base_url": "https://example.invalid/v1",
                "credential_env": "JUDGE_FIXTURE_KEY",
            }
        )
    )
    monkeypatch.setenv("JUDGE_FIXTURE_KEY", "fixture")
    experiment = load_experiment_toml(EXAMPLES / "polymarket.toml")
    experiment["benchmarks"][0]["config"].update(
        model="model",
        runtime_file=str(runtime),
        cell_id="pi-polymarket",
        campaign_freeze=release_fixture(tmp_path / "release"),
    )

    def build(candidate, root, *_):
        (root / "build").mkdir()
        return {
            "candidate_version": "git-tree-sha1:" + candidate.tree_sha,
            "build_sha256": "e" * 64,
        }

    async def simulate(root, *args, trace, mounts, **kwargs):
        if trace.name == "judge-trace.jsonl":
            paths = mounts[1::2]
            assert not (root / "candidate/.git").exists()
            assert all(p.endswith((":ro", ":/candidate:rw")) for p in paths)
            assert all(
                "resolution.json" not in p and "runtime.json" not in p for p in paths
            )
            (root / "workspace/review.md").write_text("Use stronger evidence")
            with (root / "candidate/index.js").open("a") as script:
                script.write("revision\n")
        else:
            (root / "workspace/prediction.json").write_text('{"prediction":"Yes"}')
        trace.write_text(
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "stopReason": "stop",
                        "model": "model",
                        "provider": "fixture",
                    },
                }
            )
            + "\n"
        )
        return 0

    monkeypatch.setattr(trial, "_build", build)
    monkeypatch.setattr(trial, "invoke_pi", simulate)
    monkeypatch.setitem(review.__globals__, "invoke_pi", simulate)

    def publish(name, ids=IDS, source=seed):
        root = tmp_path / name
        resolved = resolve_experiment(experiment)
        with closing(
            compose_new_generic_run(resolved, run_root=root, workspace_source=source)
        ) as composition:
            write_experiment(root, resolved)
            composition.bind_experiment(experiment_digest(resolved))
            composition.spine.developments["polymarket"].run_set(ids)
            pubs = composition.layout.root / "development/publications"
            (publication,) = pubs.glob("*/result.json")
            return root, publication

    return publish, {
        "runtime_file": runtime,
        "seed": seed,
        "output": tmp_path / "review",
    }


def test_judge_reviews_single_publication(scenario):
    publish, options = scenario
    root, publication = publish("single", IDS[:1])
    evaluation = publication.parent.name
    review(root, evaluation, **options)
    version = json.loads((options["output"] / "version.json").read_bytes())
    assert version["evaluation"] == evaluation
    assert version["source_tree"] != version["revised_tree"]


def test_batch_judge_requires_complete_paired_roster(scenario):
    publish, options = scenario
    first, _ = publish("first", IDS[:1])
    second, _ = publish("second", IDS[1:])
    with pytest.raises(ValueError, match="Incomplete development batch"):
        review(first, None, all_development=True, **options)
    with pytest.raises(ValueError, match="More than one measured baseline"):
        review([first, first], None, all_development=True, **options)
    assert not options["output"].exists()
    review([second, first], None, all_development=True, **options)
    batch = json.loads((options["output"] / "workspace/batch.json").read_bytes())
    assert tuple(item["task"] for item in batch) == IDS


def test_followup_judge_pairs_previous_batch_by_task(scenario, tmp_path):
    publish, options = scenario
    root, publication = publish("first")
    review(root, publication.parent.name, **options)
    previous = options["output"]
    candidate = previous / "candidate"
    version = json.loads((previous / "version.json").read_bytes())
    assert version["revised_tree"] == git(candidate, "rev-parse", "HEAD^{tree}")
    root, _ = publish("second", IDS[::-1], source=candidate)
    options.update(seed=candidate, output=tmp_path / "next")
    review(root, None, all_development=True, previous_round=previous, **options)
    history = json.loads((tmp_path / "next/workspace/previous-round.json").read_bytes())
    assert [
        (item["task"], item["earlier_score"], item["current_score"]) for item in history
    ] == [("pm-2", 1, 1), ("pm-1", 1, 1)]
    pairs = JUDGE["previous_batch"]
    tree, batch, identity = (
        version["revised_tree"],
        version["batch"],
        version["baseline_digest"],
    )
    with pytest.raises(ValueError, match="another campaign"):
        pairs(previous, tree, batch, "other")
    with pytest.raises(ValueError, match="seed tree"):
        pairs(previous, "other", batch, identity)
    with pytest.raises(ValueError, match="rosters"):
        pairs(previous, tree, batch[:1], identity)
    with pytest.raises(ValueError, match="inputs"):
        pairs(previous, tree, [batch[0], {**batch[1], "news": "changed"}], identity)


@pytest.mark.parametrize(
    "change", ["held_out", "trace", "link", "build", "runtime", "run_id", "manifest"]
)
def test_judge_rejects_mixed_or_changed_evidence(scenario, change):
    publish, options = scenario
    root, pub = publish("run")
    receipt = json.loads(pub.read_bytes())
    trace = pub.parent / "artifacts" / IDS[0] / "solver-trace.jsonl"
    if change == "held_out":
        receipt["task_ids"][0] = "pm-3"
        pub.write_text(json.dumps(receipt))
    elif change == "run_id":
        receipt["run_id"] = "other"
        pub.write_text(json.dumps(receipt))
    elif change == "manifest":
        manifest = trace.with_name("manifest.json")
        inventory = json.loads(manifest.read_bytes())
        inventory["files"][0]["path"] = "../other"
        manifest.write_text(json.dumps(inventory))
    elif change == "trace":
        trace.write_bytes(b"changed")
    elif change == "link":
        trace.unlink()
        trace.symlink_to(options["runtime_file"])
    elif change == "build":
        receipt["result"]["task_results"][1]["provenance"]["build_sha256"] = "bad"
        pub.write_text(json.dumps(receipt))
    else:
        with options["runtime_file"].open("a") as stream:
            stream.write("\n")
    with pytest.raises(ValueError):
        review(root, None, all_development=True, **options)
    assert not options["output"].exists()
