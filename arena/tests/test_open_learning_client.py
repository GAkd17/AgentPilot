"""Exercise the optimizer's staged client over a real run-private Unix socket."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from rsi_arena.agentic import ArenaAgenticRunner
from rsi_arena.client import ARENA_CLIENT_STATE_ENV
from rsi_arena.dto import ArenaResponse


@contextmanager
def _staged(tmp_path, **options):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    requests = []

    def handle(request):
        requests.append((request.op, dict(request.payload)))
        if request.payload.get("run_id") == "unknown":
            return ArenaResponse.failure(
                request.request_id, kind="not_found", summary="unknown run"
            )
        if request.payload.get("run_id") == "pending":
            return ArenaResponse.success(
                request.request_id, state="IN_PROGRESS", result=None
            )
        return ArenaResponse.success(
            request.request_id, state="TERMINAL", result={"run_id": "run-1"}
        )

    service = SimpleNamespace(
        layout=SimpleNamespace(run_id="test", method="optimizer"),
        campaign_controller=None,
        workspace=workspace,
        public_workspace=workspace,
        handle_request=handle,
        record_response_published=lambda request, response: None,
    )
    runner = ArenaAgenticRunner(service)
    # Keep the socket short and avoid leaving client state in the shared run root.
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        runner._server.socket_path = Path(root) / "ipc" / "arena.sock"
        command = runner.install(bin_dir, tmp_path / "ipc", **options)
        runner.start()
        try:
            yield (
                command,
                requests,
                Path(runner.client_environment[ARENA_CLIENT_STATE_ENV]),
            )
        finally:
            runner.stop()


def _invoke(command, *args, code=0):
    # Ignore the checkout, user site and any globally installed Arena package.
    completed = subprocess.run(
        [sys.executable, "-I", "-S", command, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == code, (completed.stdout, completed.stderr)
    return completed.stdout


def test_learning_commands_use_terminal_results_and_exact_payloads(tmp_path):
    with _staged(tmp_path, open_learning=True) as (command, requests, state):
        package = command.parent / ".rsi-arena-lib" / "rsi_arena"
        assert not (package / "agentic_cli.py").exists()
        assert not (package / "cli.py").exists()
        assert not (state / "a-operation.lock").exists()
        assert json.loads(_invoke(command, "context")) == {"run_id": "run-1"}
        for args in (
            ("run", "trading", "day-1", "--request-key", "k1"),
            ("feedback", "trading", "run-1"),
            ("finish", "seed"),
            ("finish",),
        ):
            assert _invoke(command, *args, "--json") == '{"run_id":"run-1"}\n'
        assert requests == [
            ("context", {}),
            (
                "learning.run",
                {"benchmark_id": "trading", "task_id": "day-1", "request_key": "k1"},
            ),
            ("learning.feedback", {"benchmark_id": "trading", "run_id": "run-1"}),
            ("learning.finish", {"checkpoint": "seed"}),
            ("learning.finish", {}),
        ]


def test_learning_cli_rejects_non_learning_operations_and_invalid_inputs(tmp_path):
    with _staged(tmp_path, open_learning=True) as (command, requests, _):
        for args in (
            ("a", "run-set", "--all"),
            ("submit",),
            ("result", "--occurrence-key", "k1", "--wait"),
            ("launch",),
            ("run", "trading", "day-1"),
            ("run", "trading", "day-1", "--request-key", ""),
            ("finish", "seed", "other"),
        ):
            _invoke(command, *args, code=2)
        assert requests == []
        error = _invoke(command, "feedback", "trading", "unknown", "--json", code=2)
        assert json.loads(error) == {
            "status": "ERROR",
            "error": {"kind": "not_found", "summary": "unknown run"},
        }
        pending = _invoke(command, "feedback", "trading", "pending", "--json", code=2)
        assert json.loads(pending)["error"]["kind"] == "client_error"


def test_default_staged_client_retains_a_b_commands(tmp_path):
    with _staged(tmp_path) as (command, requests, state):
        assert (state / "a-operation.lock").exists()
        assert not (
            command.parent / ".rsi-arena-lib/rsi_arena/learning_cli.py"
        ).exists()
        assert "--all" in _invoke(command, "a", "run-set", "--help")
        assert "--occurrence-key" in _invoke(command, "submit", "--help")
        assert "--wait" in _invoke(command, "result", "--help")
        _invoke(command, "finish", "seed", code=2)
        _invoke(command, "run", "trading", "day-1", "--request-key", "k1", code=2)
        _invoke(command, "feedback", "trading", "run-1", code=2)
        _invoke(command, "context", "--json")
        assert requests == [("context", {})]
