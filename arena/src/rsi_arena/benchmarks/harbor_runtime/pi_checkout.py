"""Build an admitted Pi checkout offline and read its native usage trace."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from rsi_arena.evaluation_gateway import GatewayCandidate, _git_env

from .execution import _trusted_docker_env
from .pi_usage import subagent_turns
from .trial_files import read_bounded_trial_file


def _json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def _mount(host: Path, guest: str, *, writable: bool = False) -> list[str]:
    return [
        "--volume",
        f"{host.resolve(strict=True)}:{guest}:{'rw' if writable else 'ro'}",
    ]


def _docker_cli(host: str | None) -> list[str]:
    return ["docker", "--host", host] if host else ["docker"]


def _docker(host: str | None = None, *, cpus: int = 8) -> list[str]:
    return [
        *_docker_cli(host),
        "run",
        "--rm",
        "--init",
        "--network=none",
        "--pull=never",
        f"--cpus={cpus}",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--env",
        "HOME=/tmp",
    ]


def _remove_container(host: str | None, name: str) -> None:
    subprocess.run(
        [*_docker_cli(host), "rm", "-f", name],
        env=_trusted_docker_env(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
        check=False,
    )


def _build(
    candidate: GatewayCandidate,
    root: Path,
    image: str,
    npm_cache: Path,
    docker_host: str | None = None,
    timeout: float = 1800,
) -> dict:
    """Build the exact admitted Git tree with the pinned toolchain and no host credentials."""
    build = root / "build"
    build.mkdir()
    archive = root / "candidate.tar"
    with archive.open("xb") as stream:
        subprocess.run(
            ["git", "-C", str(candidate.checkout_path), "archive", candidate.tree_sha],
            env=_git_env(),
            stdout=stream,
            check=True,
        )
    # Match the frozen Pi runner's build and digest over transitive compiled workspaces.
    command = """
set -euo pipefail
tar --no-same-owner -xf /candidate.tar
npm ci --offline --cache /npm-cache --logs-dir /tmp/npm-logs --ignore-scripts --no-audit --no-fund
npm run build:offline
test -f packages/coding-agent/dist/cli.js
export LC_ALL=C
find packages -path '*/dist/*' -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1
node --version
npm --version
"""
    name = "arena-pi-build-" + uuid4().hex
    args = [
        *_docker(docker_host),
        "--name",
        name,
        *_mount(archive, "/candidate.tar"),
        *_mount(build, "/opt/pi", writable=True),
        *_mount(npm_cache, "/npm-cache"),
        "--workdir=/opt/pi",
        image,
        "bash",
        "-c",
        command,
    ]
    with (root / "build.log").open("xb") as stream:
        try:
            subprocess.run(
                args,
                env=_trusted_docker_env(),
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            # Stopping the local Docker client alone leaves the build running.
            _remove_container(docker_host, name)
            raise TimeoutError("Pi build timed out") from exc
    digest, node, npm = (root / "build.log").read_text().splitlines()[-3:]
    if len(bytes.fromhex(digest)) != 32:
        raise ValueError("Pi build digest is invalid")
    return {
        "candidate_version": "git-tree-sha1:" + candidate.tree_sha,
        "build_sha256": digest,
        "node": node,
        "npm": npm,
        "lockfile_sha256": hashlib.sha256(
            read_bounded_trial_file(
                build, "package-lock.json", maximum=32 * 1024 * 1024
            )
        ).hexdigest(),
    }


def _trace_result(trace: Path) -> tuple[str | None, list[dict]]:
    """Use one record per completed model turn, even when tool events are streamed."""
    calls = []
    last_stop = None
    if trace.is_file():
        with trace.open("rb") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    continue  # A stopped process may leave an incomplete final event.
                if not isinstance(event, dict):
                    continue
                calls.extend(_model_call(child) for child in subagent_turns(event))
                message = event.get("message", {})
                if (
                    event.get("type") == "message_end"
                    and isinstance(message, dict)
                    and message.get("role") == "assistant"
                ):
                    last_stop = message.get("stopReason")
                    calls.append(_model_call(message))
    return last_stop, calls


def _model_call(message):
    call = {
        "provider": message.get("provider") or "unknown",
        "model": message.get("model") or "unknown",
    }
    if message.get("stopReason") in {"aborted", "error"}:
        call["status"] = "transport_failed"
    else:
        usage = message.get("usage")
        if not isinstance(usage, dict):
            return call
        # Pi reports uncached input, cache reads and cache writes separately.
        parts = [usage.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        if all(type(n) is int and n >= 0 for n in parts):
            call["input_tokens"] = sum(parts)
        for src, dest in (
            ("output", "output_tokens"),
            ("cacheRead", "cache_read_tokens"),
            ("cacheWrite", "cache_write_tokens"),
            ("reasoning", "thinking_tokens"),
        ):
            if type(usage.get(src)) is int and usage[src] >= 0:
                call[dest] = usage[src]
    return call
