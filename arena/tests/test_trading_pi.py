"""Exercise Pi isolation, usage and failure handling without Docker or a provider."""

import asyncio
import json
import os
import subprocess
import threading
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.harbor_runtime import pi_provider_route
from rsi_arena.benchmarks.trading import pi


@pytest.fixture
def solver(tmp_path, monkeypatch):
    def build(candidate, root, image, cache, docker):
        assert (candidate, cache, docker) == ("admitted", tmp_path, "unix:///test")
        (root / "build").mkdir()
        (root / "build.log").write_text("Built")
        return {"candidate_version": "v1"}

    monkeypatch.setattr(pi, "_build", build)
    monkeypatch.setenv("TRADING_TEST_MODEL_KEY", "host-only")
    runtime = {
        "solver_image": "sha256:" + "a" * 64,
        "npm_cache": str(tmp_path),
        "provider": "example",
        "model": {"id": "pinned"},
        "base_url": "https://example.invalid/v1",
        "credential_env": "TRADING_TEST_MODEL_KEY",
        "docker_host": "unix:///test",
        "timeout_sec": 10,
    }
    episode = pi.PiSolver(runtime, "admitted", tmp_path / "episode", None)
    yield episode
    episode.close()
    assert not episode.build_dir.exists()
    assert (episode.root / "build.log").read_text() == "Built"


def _message(stop="stop"):
    return (
        json.dumps(
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "provider": "example",
                    "model": "pinned",
                    "stopReason": stop,
                    "usage": {"input": 3, "cacheRead": 1, "cacheWrite": 0, "output": 2},
                },
            }
        ).encode()
        + b"\n"
    )


@pytest.mark.parametrize("with_news", [False, True])
def test_isolated_days_share_only_frozen_build_and_collect_usage(
    solver, monkeypatch, with_news
):
    observations = []
    workspaces = []

    @asynccontextmanager
    async def route(relay, *, api_base, model_id, credential):
        assert relay.is_dir() and model_id == "pinned" and credential == "host-only"
        yield SimpleNamespace(
            socket_name="chat.sock",
            chat_path="/provider/chat/completions",
            bearer="local",
        )

    async def launch(*args, env, stdout, stderr):
        assert "--network=none" in args and "--pull=never" in args
        assert "--no-session" in args and "--session" not in args
        assert "TRADING_TEST_MODEL_KEY" not in args and "host-only" not in args
        assert (
            env["ARENA_PI_ROUTE_KEY"] == "local" and "TRADING_TEST_MODEL_KEY" not in env
        )
        mounts = {}
        for i, arg in enumerate(args):
            if arg == "--volume":
                source, dest, mode = args[i + 1].split(":")
                mounts[dest] = Path(source)
                assert mode == ("rw" if dest in ("/app", "/pi-state") else "ro")
        if with_news:
            assert mounts.pop("/news") == solver.news_directory
        assert (pi.NEWS_PROMPT in args[-1]) is with_news
        assert set(mounts) == {
            "/opt/pi",
            "/opt/pi_launch.sh",
            "/app",
            "/pi-state",
            "/relay",
            "/opt/relay.mjs",
            "/observation.json",
        }
        assert mounts["/opt/pi"] == solver.build_dir
        catalog = (mounts["/pi-state"] / "models.json").read_text()
        assert "host-only" not in catalog
        observations.append(json.loads(mounts["/observation.json"].read_bytes()))
        workspace = mounts["/app"]
        assert workspace not in workspaces and not list(workspace.iterdir())
        workspaces.append(workspace)
        if len(observations) == 1:
            (workspace / "decision.json").write_text('{"cash_weight":1}')
        stdout.write(_message())

        async def wait():
            return 0

        return SimpleNamespace(returncode=0, wait=wait)

    monkeypatch.setattr(pi_provider_route, "open_pi_route", route)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    if with_news:
        solver.news_directory = solver.root / "visible-news"
        solver.news_directory.mkdir()
    assert solver.decide({"date": "day-1"}) == {"cash_weight": 1}
    assert solver.decide({"date": "day-2"}) == {}  # no stale day-1 decision
    assert observations == [{"date": "day-1"}, {"date": "day-2"}]
    assert solver.trace.read_bytes() == _message() * 2
    assert [call["input_tokens"] for call in solver.calls] == [4, 4]
    assert [call["output_tokens"] for call in solver.calls] == [2, 2]


@pytest.mark.parametrize(
    "contents",
    [
        None,
        b"[]",
        b"bad",
        b'{"w":0,"w":1}',
        b'{"w":NaN}',
        b'{"w":1e500}',
        b"x" * 1048577,
    ],
)
def test_reject_unsafe_and_invalid_files(tmp_path, contents):
    work = tmp_path / "workspace"
    work.mkdir()
    output = work / "decision.json"
    if contents is None:
        (tmp_path / "other").write_text('{"not":"public"}')
        output.symlink_to(tmp_path / "other")
    else:
        output.write_bytes(contents)
    assert pi._decision(work) == {}


@pytest.mark.parametrize("fail", ["timeout", "error", "nonzero"])
def test_interrupted_session_keeps_usage_and_rejects_decision(
    solver, monkeypatch, fail
):
    async def interrupted(day, trace):
        (day / "workspace" / "decision.json").write_text('{"cash_weight":1}')
        trace.write_bytes(_message("error" if fail == "error" else "stop"))
        if fail == "timeout":
            raise TimeoutError()
        return int(fail == "nonzero")

    monkeypatch.setattr(solver, "_launch", interrupted)
    with pytest.raises(RuntimeError, match="Trading Pi"):
        solver.decide({})
    assert len(solver.calls) == 1
    assert solver.trace.read_bytes()
    assert not solver.build_dir.exists()


def test_failed_build_discards_checkout_but_keeps_diagnostics(
    solver, tmp_path, monkeypatch
):
    def bad_build(candidate, root, *args):
        (root / "build").mkdir()
        (root / "candidate.tar").write_bytes(b"archive")
        (root / "build.log").write_text("Failed")
        raise subprocess.CalledProcessError(1, "docker")

    monkeypatch.setattr(pi, "_build", bad_build)
    run = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="Failed to build"):
        pi.PiSolver(solver.runtime, "admitted", run, None)
    assert (run / "build.log").read_text() == "Failed"
    assert not list(run.glob("checkout-*"))


def test_corrupt_trace_discards_checkout(solver, monkeypatch):
    async def corrupt(day, trace):
        trace.write_bytes(b'{"type":"message_end","message":{"role":"assistant"}}\n')
        return 0

    monkeypatch.setattr(solver, "_launch", corrupt)
    with pytest.raises(RuntimeError, match="stop=None"):
        solver.decide({})
    assert solver.trace.read_bytes()
    assert not solver.build_dir.exists()


@pytest.mark.skipif(
    not os.getenv("TRADING_PI_SMOKE_ROOT") or not os.getenv("TRADING_PI_SMOKE_IMAGE"),
    reason="Requires a local Pi seed, offline npm cache and Docker image",
)
@pytest.mark.parametrize("with_news", [False, True])
def test_real_offline_pi_with_local_provider(tmp_path, monkeypatch, with_news):
    """Score two days with a real Pi CLI and scripted local tool calls."""
    from rsi_arena.benchmarks.trading import release, trial

    base = Path(os.environ["TRADING_PI_SMOKE_ROOT"])
    seed = base / "seed"
    tree = subprocess.check_output(
        ["git", "-C", str(seed), "rev-parse", "HEAD^{tree}"], text=True
    ).strip()
    calls = []
    inspect = ("read", {"path": "/observation.json"})
    if with_news:
        inspect = (
            "bash",
            {
                "command": "cat /observation.json && python3 /news/news_tools.py search_news --query earnings --tickers TEST"
            },
        )
    decision = {
        "target_weights": {"TEST": 0.5},
        "cash_weight": 0.5,
        "reason": "fixture",
    }

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(request)
            index = (len(calls) - 1) % 3
            delta = {"role": "assistant"}
            if index < 2:
                name, args = [
                    inspect,
                    (
                        "write",
                        {"path": "/app/decision.json", "content": json.dumps(decision)},
                    ),
                ][index]
                delta["tool_calls"] = [
                    {
                        "index": 0,
                        "id": f"call_{index}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ]
            else:
                delta["content"] = "Done."
            event = {
                "id": f"stub_{len(calls)}",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": request["model"],
                "choices": [
                    {
                        "index": 0,
                        "delta": delta,
                        "finish_reason": "stop" if index == 2 else "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 11,
                    "completion_tokens": 4,
                    "total_tokens": 15,
                },
            }
            body = f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    monkeypatch.setenv("TRADING_TEST_MODEL_KEY", "local-stub")
    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            runtime = {
                "solver_image": os.environ["TRADING_PI_SMOKE_IMAGE"],
                "docker_host": os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock"),
                "npm_cache": str(base / "npm-cache"),
                "provider": "fixture",
                "model": {"id": "fixture-chat", "name": "Test Chat"},
                "base_url": f"http://127.0.0.1:{server.server_port}/v1",
                "credential_env": "TRADING_TEST_MODEL_KEY",
                "timeout_sec": 45,
            }
            candidate = SimpleNamespace(checkout_path=seed, tree_sha=tree)
            prices = tmp_path / "prices.csv"
            prices.write_text(
                "date,symbol,open,high,low,close,volume\n"
                + "".join(
                    f"2024-06-{day:02d},TEST,100,120,95,110,500\n"
                    for day in (3, 4, 5, 6, 7, 10, 11)
                )
            )
            settings = tmp_path / "runtime.json"
            settings.write_text(json.dumps(runtime))
            articles = tmp_path / "articles.jsonl"
            if with_news:
                articles.write_text(
                    "".join(
                        json.dumps(
                            {
                                "id": identifier,
                                "published_at": stamp,
                                "available_at": stamp,
                                "tickers": ["TEST"],
                                "title": "Earnings release",
                                "source": "fixture",
                            }
                        )
                        + "\n"
                        for identifier, stamp in [
                            ("before-close-article", "2024-06-03T20:00:00Z"),
                            ("after-close-article", "2024-06-03T20:00:01Z"),
                        ]
                    )
                )
            catalog = release.prepare(
                prices,
                tmp_path / "release",
                windows=(1, 1, 1),
                lookback=1,
                horizon=2,
                rules={},
                pi_runtime=settings,
                news_files=[articles] if with_news else [],
            )
            package = SimpleNamespace(
                runtime=runtime, model=runtime["model"]["id"], release=catalog
            )
            run = tmp_path / "episode"
            result = trial.run_trial(package, candidate, catalog.development[0], run)
            assert result.outcome == "measured"
            assert 0 < result.result["score"] < 0.5
            ledger = json.loads((run / "ledger.json").read_bytes())
            assert [row["date"] for row in ledger] == ["2024-06-04", "2024-06-05"]
            assert all(row["decision"] == decision for row in ledger)
            assert ledger[0]["fills"][0]["price"] == 100
            usage = result.usage["tasks"][0]["calls"]
            assert len(usage) == len(calls) == 6
            assert sum(call["output_tokens"] for call in usage) == 24
            for i, day in enumerate(("2024-06-03", "2024-06-04")):
                messages = json.dumps(calls[3 * i + 2]["messages"])
                assert day in messages and ledger[i]["date"] not in messages
                if with_news:
                    assert "before-close-article" in messages
                    assert ("after-close-article" in messages) == (i == 1)
                    assert ledger[i]["news"]["count"] == i + 1
            assert not list(run.glob("visible-*"))
            assert not list(run.glob("checkout-*"))
        finally:
            server.shutdown()
            worker.join()
