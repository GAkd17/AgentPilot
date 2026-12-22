"""Run each source in its own disposable container. Only JSON crosses stdin/stdout."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import uuid

from agentpilot.domain.common import canonical_json

IMAGE = "python:3.12-slim-bookworm"
_MAX_OUTPUT = 1024 * 1024
_STARTED = b"agentpilot: entrypoint started"


class ExecutionFailure(ValueError):
    """A source failed in the sandbox, independently of the Docker service."""

# Never pass the reference, other split, Docker socket or a checkout to a solver.
# De-serialize inputs again per invocation to isolate mutable values.
_BOOTSTRAP = f"import sys\nprint({_STARTED.decode()!r}, file=sys.stderr, flush=True)\n" + """
import contextlib, io, json, resource
resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
packet = json.load(sys.stdin)
mod = {"__name__": "program"}
with contextlib.redirect_stdout(io.StringIO()):
    exec(compile(packet["source"], "program.py", "exec"), mod)
    if packet["mode"] == "design":
        result = [mod["CONTRACT"], mod["tasks"](), mod["controls"]()]
    elif packet["mode"] == "development":
        result = [mod["CONTRACT"], mod["development"]()]
    else:
        entry = packet["mode"]
        # A blind calculation may use the public signature from the user's
        # request. Resolve the name once, before executing any example.
        if entry == "derive" and entry not in mod:
            entry = "solve"
        function = mod[entry]
        result = []
        for data in packet["inputs"]:
            try:
                value = json.loads(json.dumps(function(data), allow_nan=False))
                result.append({"answer": value})
            except Exception as exc:
                result.append({"error": type(exc).__name__ + ": " + str(exc)[:250]})
print(json.dumps(result, allow_nan=False))
"""


def resolve_image() -> str:
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    image = result.stdout.strip()
    if result.returncode or not image.startswith("sha256:"):
        raise ValueError(f"Docker needs a local {IMAGE} image. Check the daemon and image.")
    return image


def invoke(image: str, source: str, mode: str, inputs=()):
    payload = canonical_json({"source": source, "mode": mode, "inputs": inputs}).encode()
    deadline = time.monotonic() + 20
    return _run(image, mode, payload, deadline, retry=True)


def _run(image, mode, payload, deadline, *, retry):
    name = "agentpilot-" + uuid.uuid4().hex
    command = [
        "docker",
        "run",
        "--name",
        name,
        "--rm",
        "-i",
        "--pull",
        "never",
        "--network",
        "none",
        "--log-driver",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "65534:65534",
        "--pids-limit",
        "32",
        "--memory",
        "256m",
        "--cpus",
        "1",
        "--entrypoint",
        "python",
        image,
        "-IS",
        "-c",
        _BOOTSTRAP,
    ]
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.run(
                command,
                input=payload,
                stdout=out,
                stderr=err,
                timeout=deadline - time.monotonic(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["docker", "rm", "-f", name],
                capture_output=True,
                timeout=20,
                check=False,
            )
            raise ExecutionFailure(f"{mode} timed out") from None
        if process.returncode:
            # The Docker CLI can reject a launch before Python starts. Never
            # retry a program that ran, even if it exits with Docker's code.
            if retry and process.returncode == 125 and not out.tell() and err.tell() <= 8192:
                err.seek(0)
                diagnostic = err.read()
                if (
                    any(
                        line.startswith(b"docker: Error response from daemon:")
                        for line in diagnostic.splitlines()
                    )
                    and _STARTED not in diagnostic
                    and time.monotonic() < deadline
                ):
                    return _run(image, mode, payload, deadline, retry=False)
            err.seek(max(0, err.tell() - 800))
            details = err.read().removeprefix(_STARTED + b"\n").decode(errors="replace")
            message = f"{mode} container failed: {details}"
            if process.returncode in (125, 126, 127) or process.returncode < 0:
                raise ValueError(message)
            raise ExecutionFailure(message)
        if out.tell() > _MAX_OUTPUT:
            raise ExecutionFailure(f"{mode} output exceeds 1 MiB")
        out.seek(0)
        try:
            return json.load(out)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ExecutionFailure(f"invalid {mode} container response") from exc
