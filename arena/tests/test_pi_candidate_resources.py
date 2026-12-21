import asyncio
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.harbor_runtime import native_pi, pi_checkout
from rsi_arena.benchmarks.harbor_runtime.pi_provider_route import open_pi_route


@pytest.mark.parametrize("resources", ["none", "skills", "agents", "operator"])
def test_pi_launch_resources_follow_the_frozen_checkout(tmp_path, resources):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    # Capture the argv immediately before exec; no provider or installed Pi is needed.
    node = tmp_path / "node"
    node.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    node.chmod(0o755)
    extension = checkout / "packages/coding-agent/examples/extensions/subagent/index.ts"
    extension.parent.mkdir(parents=True)
    extension.touch()
    if resources == "skills":
        skill = checkout / "skills" / "audit" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("Verify the primary source.")
    if resources == "agents":
        (checkout / "agents").mkdir()
        (checkout / "agents" / "audit.md").write_text("Use the parent model.")
    env = {
        **os.environ,
        "PATH": str(tmp_path) + ":" + os.environ["PATH"],
        "PI_CODING_AGENT_DIR": str(state),
        "ARENA_PI_ENABLE_SUBAGENTS": "1" if resources == "operator" else "0",
    }
    script = Path(pi_checkout.__file__).with_name("pi_launch.sh")
    argv = subprocess.check_output(
        ["bash", script, checkout, "/relay.mjs", "--", "one task"], env=env, text=True
    ).splitlines()
    assert argv[:3] == [
        "--import",
        "/relay.mjs",
        str(checkout / "packages/coding-agent/dist/cli.js"),
    ]
    assert argv[-2:] == ["--", "one task"]
    assert argv[3:-2] == (
        ["--extension", str(extension)] if resources in ("agents", "operator") else []
    )
    assert (state / "skills").exists() == (resources == "skills")
    if resources == "skills":
        assert (state / "skills" / "audit" / "SKILL.md").samefile(skill)
    if resources == "agents":
        assert (state / "agents" / "audit.md").samefile(
            checkout / "agents" / "audit.md"
        )
    if resources == "operator":
        assert "name: worker" in (state / "agents" / "worker.md").read_text()


def test_final_child_turns_count_once_without_changing_parent_stop(tmp_path):
    message = {
        "role": "assistant",
        "provider": "p",
        "model": "m",
        "stopReason": "stop",
        "usage": {"input": 2, "cacheRead": 1, "cacheWrite": 0, "output": 4},
    }
    child = {**message, "stopReason": "toolUse"}
    result = {"details": {"results": [{"messages": [child, {"role": "user"}]}]}}
    events = [
        {"type": "message_end", "message": message},
        {
            "type": "tool_execution_update",
            "toolName": "subagent",
            "partialResult": result,
        },
        {"type": "tool_execution_end", "toolName": "subagent", "result": result},
        {"type": "message_end", "message": {"role": "toolResult", **result}},
        {"type": "agent_end"},
    ]
    trace = tmp_path / "trace.jsonl"
    trace.write_text("".join(json.dumps(event) + "\n" for event in events))
    stop, calls = pi_checkout._trace_result(trace)
    assert stop == "stop" and len(calls) == 2
    assert sum(call["input_tokens"] for call in calls) == 6
    assert sum(call["output_tokens"] for call in calls) == 8
    assert sum(call["cache_read_tokens"] for call in calls) == 2


def test_partial_trace_and_failed_model_turn(tmp_path):
    trace = tmp_path / "trace.jsonl"
    error = {
        "role": "assistant",
        "provider": "fixture",
        "model": "m",
        "stopReason": "error",
        "usage": {"output": 0},
    }
    event = {"type": "message_end", "message": error}
    trace.write_text(json.dumps(event) + '\n{"unfinished"')
    stop, calls = pi_checkout._trace_result(trace)
    assert stop == "error"
    assert calls == [
        {"provider": "fixture", "model": "m", "status": "transport_failed"}
    ]


def test_solver_container_receives_only_trial_route_and_private_workspace(
    tmp_path, monkeypatch
):
    pytest.importorskip("aiohttp")
    site = SimpleNamespace(
        api_base="https://example.invalid/v1",
        provider="fixture",
        model={"id": "m"},
        effort="low",
        credential="host-only-test-key",
        enable_subagents=True,
        image="sha256:" + "f" * 64,
        docker_host="unix:///var/run/docker.sock",
    )
    monkeypatch.setenv("HOST_MODEL_KEY", site.credential)
    (tmp_path / "build").mkdir()
    (tmp_path / "workspace").mkdir()
    native_pi.prepare_session(tmp_path, site)
    catalog = (tmp_path / "pi-state/models.json").read_text()
    assert site.credential not in catalog
    assert "$ARENA_PI_ROUTE_KEY" in catalog

    async def launch(*argv, env, stdout, stderr):
        assert "--network=none" in argv and "--pull=never" in argv
        assert site.credential not in repr((argv, env))
        assert env["ARENA_PI_ROUTE_KEY"] and env["ARENA_PI_ENABLE_SUBAGENTS"] == "1"
        assert env["RSI_PI_ROUTE_PREFIX"] == "/example.invalid/v1"
        assert env["ARENA_PI_ROUTE_KEY"] not in argv
        mounts = {
            arg.split(":")[-2]: arg.split(":")[-1]
            for arg in argv
            if arg.endswith((":ro", ":rw"))
        }
        assert mounts == {
            "/opt/pi": "ro",
            "/opt/pi_launch.sh": "ro",
            "/app": "rw",
            "/pi-state": "rw",
            "/relay": "ro",
            "/opt/relay.mjs": "ro",
        }
        return SimpleNamespace(wait=lambda: asyncio.sleep(0, result=0), returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    code = asyncio.run(
        native_pi.invoke_pi(
            tmp_path,
            site,
            5,
            None,
            prompt="test",
            trace=tmp_path / "trace.jsonl",
            stderr=tmp_path / "stderr.log",
            docker_args=pi_checkout._docker(site.docker_host),
        )
    )
    assert code == 0 and not any((tmp_path / "relay").iterdir())


def test_private_provider_route_pins_model_and_streams_without_host_key(tmp_path):
    aiohttp = pytest.importorskip("aiohttp")
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    async def exercise():
        calls = []
        finish = asyncio.Event()

        async def upstream(request):
            calls.append((await request.json(), request.headers["Authorization"]))
            assert "Cookie" not in request.headers
            if len(calls) == 2:
                return web.Response(status=429, text="host-only-test-key")
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            await response.write(b"data: first\n\n")
            await finish.wait()
            await response.write(b"data: [DONE]\n\n")
            return response

        app = web.Application()
        app.router.add_post("/v1/chat/completions", upstream)
        body = {"model": "m", "messages": [], "stream": True}
        async with (
            TestServer(app) as server,
            open_pi_route(
                tmp_path,
                api_base=str(server.make_url("/v1")),
                model_id="m",
                credential="host-only-test-key",
            ) as route,
        ):
            url = "http://localhost" + route.chat_path
            headers = {"Authorization": "Bearer " + route.bearer, "Cookie": "ignored=1"}
            fd = os.open(tmp_path, os.O_DIRECTORY)
            try:
                connector = aiohttp.UnixConnector(
                    path=f"/proc/self/fd/{fd}/{route.socket_name}"
                )
                async with aiohttp.ClientSession(connector=connector) as client:
                    async with client.post(url, json=body) as reply:
                        assert reply.status == 401
                    async with client.post(
                        url, json={"model": "other"}, headers=headers
                    ) as reply:
                        assert reply.status == 400
                    assert not calls
                    async with asyncio.timeout(5):
                        async with client.post(
                            url, json=body, headers=headers
                        ) as reply:
                            assert reply.content_type == "text/event-stream"
                            assert (
                                await reply.content.readuntil(b"\n\n")
                                == b"data: first\n\n"
                            )
                            finish.set()
                            assert await reply.read() == b"data: [DONE]\n\n"
                        async with client.post(
                            url, json=body, headers=headers
                        ) as reply:
                            assert reply.status == 429
                            assert "host-only-test-key" not in await reply.text()
            finally:
                finish.set()
                os.close(fd)
        assert calls == [(body, "Bearer host-only-test-key")] * 2
        assert not (tmp_path / route.socket_name).exists()

    asyncio.run(exercise())


def test_build_timeout_removes_only_this_container_on_configured_host(
    tmp_path, monkeypatch
):
    cache = tmp_path / "npm-cache"
    cache.mkdir()
    host = "unix:///run/example/docker.sock"
    candidate = SimpleNamespace(checkout_path=tmp_path, tree_sha="a" * 40)
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "git":
            assert argv[-2:] == ["archive", candidate.tree_sha]
            return
        assert argv[:3] == ["docker", "--host", host]
        if argv[3] == "run":
            assert "--network=none" in argv
            assert f"{cache}:/npm-cache:ro" in argv
            assert f"{tmp_path}/candidate.tar:/candidate.tar:ro" in argv
            assert f"{tmp_path}/build:/opt/pi:rw" in argv
            assert kwargs["timeout"] == 4
            raise subprocess.TimeoutExpired(argv, 4)
        name = calls[1][calls[1].index("--name") + 1]
        assert name.startswith("arena-pi-build-")
        assert argv[3:] == ["rm", "-f", name]

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(TimeoutError, match="build timed out"):
        pi_checkout._build(candidate, tmp_path, "image", cache, host, 4)
    assert len(calls) == 3
