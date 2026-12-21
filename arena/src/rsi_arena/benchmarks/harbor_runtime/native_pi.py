"""Run a native Pi checkout with a task workspace and isolated provider relay."""

import asyncio
from pathlib import Path
from uuid import uuid4

from . import pi_provider_route
from .execution import _trusted_docker_env
from .pi_checkout import _json, _mount, _remove_container

SESSION_FILE = Path("sessions/--app--/solver.jsonl")


def prepare_session(root, site):
    state, relay = root / "pi-state", root / "relay"
    state.mkdir(mode=0o700)
    relay.mkdir(mode=0o700)
    _json(
        state / "settings.json",
        {"httpIdleTimeoutMs": 900000, "retry": {"provider": {"timeoutMs": 900000}}},
    )
    model = site.model
    _json(
        state / "models.json",
        {
            "providers": {
                site.provider: {
                    "api": "openai-completions",
                    "baseUrl": site.api_base,
                    "apiKey": "$ARENA_PI_ROUTE_KEY",
                    "models": [model],
                }
            }
        },
    )
    session = state / SESSION_FILE
    session.parent.mkdir(parents=True)
    return session


async def invoke_pi(
    root,
    site,
    timeout,
    ticket,
    *,
    prompt,
    trace,
    stderr,
    docker_args,
    mounts=(),
    build_dir: Path | None = None,
    persist_session: bool = True,
):
    """Run native Pi using the workspace and session configured for this task."""
    model = site.model
    state, relay = root / "pi-state", root / "relay"
    async with pi_provider_route.open_pi_route(
        relay,
        api_base=site.api_base,
        model_id=model["id"],
        credential=site.credential,
    ) as route:
        env = {
            "PI_CODING_AGENT_DIR": "/pi-state",
            "RSI_PI_PROVIDER_SOCKET": "/relay/" + route.socket_name,
            "RSI_PI_MODEL_PROVIDER": site.provider,
            "RSI_PI_ROUTE_PREFIX": route.chat_path.removesuffix("/chat/completions"),
            "ARENA_PI_ROUTE_KEY": route.bearer,
        }
        if getattr(site, "enable_subagents", False):
            env["ARENA_PI_ENABLE_SUBAGENTS"] = "1"
        name = "arena-pi-" + uuid4().hex
        session_args = (
            ["--session", str(Path("/pi-state") / SESSION_FILE)]
            if persist_session
            else ["--no-session"]
        )
        args = [
            *docker_args,
            *mounts,
            "--name",
            name,
            "--workdir=/app",
            *_mount(build_dir or root / "build", "/opt/pi"),
            *_mount(
                Path(pi_provider_route.__file__).with_name("pi_launch.sh"),
                "/opt/pi_launch.sh",
            ),
            *_mount(root / "workspace", "/app", writable=True),
            *_mount(state, "/pi-state", writable=True),
            *_mount(relay, "/relay"),
            *_mount(
                Path(pi_provider_route.__file__).with_name("pi_provider_relay.mjs"),
                "/opt/relay.mjs",
            ),
        ]
        for key in env:
            args.extend(["-e", key])
        args.extend(
            [
                site.image,
                "bash",
                "/opt/pi_launch.sh",
                "/opt/pi",
                "/opt/relay.mjs",
                "--provider",
                site.provider,
                "--model",
                model["id"],
                "--thinking",
                site.effort,
                *session_args,
                "--print",
                "--mode",
                "json",
                "--",
                prompt,
            ]
        )
        with trace.open("xb") as out, stderr.open("xb") as err:
            proc = await asyncio.create_subprocess_exec(
                *args, env={**_trusted_docker_env(), **env}, stdout=out, stderr=err
            )
            try:
                if ticket is not None:
                    ticket.start()
                return await asyncio.wait_for(proc.wait(), timeout)
            finally:
                if proc.returncode is None:
                    try:
                        await asyncio.to_thread(
                            _remove_container, site.docker_host, name
                        )
                    finally:
                        if proc.returncode is None:
                            proc.kill()
                        await proc.wait()
