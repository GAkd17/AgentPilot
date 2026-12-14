from __future__ import annotations

import asyncio
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType, ModuleType, SimpleNamespace

import pytest

from rsi_arena.benchmarks.harbor_runtime import frozen_mini_agent
from rsi_arena.benchmarks.harbor_runtime.agent_bridge import (
    AGENT_IMPORT_PATH,
    CANDIDATE_RUNTIME_FAILURE_KEY,
    ArtifactValidationError,
    IsolatedTerminus2Agent,
    TreeSnapshotCodec,
    candidate_owned_runtime_failure_marker,
    harbor_agent_bridge_identity,
    verify_signed_envelope,
)
from rsi_arena.benchmarks.harbor_runtime.agent_worker import AgentExecutionContext
from rsi_arena.benchmarks.harbor_runtime.frozen_mini_agent import (
    AGENT_IMPORT_PATH as FROZEN_MINI_AGENT_IMPORT_PATH,
    HarborFrozenMiniAgent,
)
from rsi_arena.benchmarks.swe import composition as swe_composition
from rsi_arena.benchmarks.swe import harbor_backend
from rsi_arena.benchmarks.swe.campaign import TrustedSweTaskSpec
from rsi_arena.benchmarks.swe.composition import (
    FrozenSweBenchmark,
    freeze_swe_benchmark,
    resume_swe_benchmark,
)
from rsi_arena.benchmarks.swe.harbor_backend import (
    SWE_PROVIDER_BASE_URL_ENV,
    TREE_PAYLOAD_NAME,
    HarborSweTaskCellRunner,
    SweHarborCellError,
    harbor_swe_cell_command,
    harbor_timeout_budget,
)
from rsi_arena.benchmarks.swe.runtime import (
    FrozenTaskSnapshot,
    HarborModelDelivery,
    freeze_exported_task_snapshot,
)
from rsi_arena.evaluation_gateway import GatewayCandidate
from rsi_arena.contracts import ScopeSpec, TaskRef
from rsi_arena.inner_agent_runtime import FrozenInnerAgentSelection
from rsi_arena.manifests import (
    CampaignConfig,
    CampaignFreeze,
    DatasetBoundary,
    freeze_development_set,
    freeze_held_out_set_for_evaluator,
)
from rsi_arena.run_layout import RunValidationError


def _model(name: str = "swe-model") -> HarborModelDelivery:
    return HarborModelDelivery.provider(
        model_name=name,
        model_revision="revision-swe",
        api_base_url="https://openrouter.ai/api/v1",
        provider_name="openrouter",
        credential_source_env="SWE_SOURCE_API_KEY",
        credential_delivery_env="SWE_DELIVERY_API_KEY",
    )


def _private_file(path: Path, value: str) -> Path:
    path.write_text(value, encoding="utf-8")
    path.chmod(0o600)
    return path


def _agent_kwarg_values(command: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        command[index + 1]
        for index, value in enumerate(command[:-1])
        if value == "--agent-kwarg"
    )


def _install_harbor_agent_context(monkeypatch: pytest.MonkeyPatch) -> None:
    class LocalAgentContext:
        @classmethod
        def model_validate(cls, payload: object) -> object:
            assert isinstance(payload, dict)
            validated = SimpleNamespace(model_fields=dict(payload))
            for key, value in payload.items():
                setattr(validated, key, value)
            return validated

    harbor = ModuleType("harbor")
    models = ModuleType("harbor.models")
    agent = ModuleType("harbor.models.agent")
    context = ModuleType("harbor.models.agent.context")
    context.AgentContext = LocalAgentContext
    harbor.models = models
    models.agent = agent
    agent.context = context
    monkeypatch.setitem(sys.modules, "harbor", harbor)
    monkeypatch.setitem(sys.modules, "harbor.models", models)
    monkeypatch.setitem(sys.modules, "harbor.models.agent", agent)
    monkeypatch.setitem(sys.modules, "harbor.models.agent.context", context)


class _LocalTreeEnvironment:
    default_user = None

    def __init__(self, tree: Path, *, fail_download: bool = False) -> None:
        self.tree = tree
        self.fail_download = fail_download
        self.stop_calls: list[str] = []
        self.download_calls: list[str] = []

    async def stop_service(self, service: str) -> None:
        self.stop_calls.append(service)

    async def download_dir(self, source: str, target: Path) -> None:
        self.download_calls.append(source)
        if self.fail_download:
            raise OSError("local tree download failed")
        shutil.copytree(self.tree, target, symlinks=True)


def _tree_bridge(tmp_path: Path) -> IsolatedTerminus2Agent:
    logs_dir = tmp_path / "trial" / "agent"
    logs_dir.mkdir(parents=True)
    bridge = object.__new__(IsolatedTerminus2Agent)
    bridge.logs_dir = logs_dir
    bridge._codec = TreeSnapshotCodec(payload_name=TREE_PAYLOAD_NAME)
    bridge._source = "/testbed"
    bridge._nonce = "swe-failure-0123456789abcdef"
    bridge._candidate_tree_digest = "git-tree:" + "a" * 40
    bridge._task_public_digest = "sha256:" + "b" * 64
    bridge._bridge_identity_digest = harbor_agent_bridge_identity()
    bridge._hmac_key = bytes(32)
    bridge._credential_forbidden_literal = None
    bridge._cleanup_grace_seconds = 1.0
    return bridge


def _candidate_failure_payload() -> tuple[dict[str, object], dict[str, str]]:
    marker = candidate_owned_runtime_failure_marker(
        ModuleNotFoundError("candidate custom module is unavailable")
    )
    assert marker is not None
    return {"metadata": {CANDIDATE_RUNTIME_FAILURE_KEY: marker}}, marker


def _set_worker_payload(
    monkeypatch: pytest.MonkeyPatch,
    bridge: IsolatedTerminus2Agent,
    payload: dict[str, object],
) -> None:
    async def worker(_instruction: str, _environment: object) -> dict[str, object]:
        return payload

    monkeypatch.setattr(bridge, "_run_candidate_worker", worker)


def _git(command: list[str], *, cwd: Path | None = None) -> str:
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _swe_base_and_candidate_tree(tmp_path: Path) -> tuple[Path, str, Path]:
    source = tmp_path / "base-source"
    source.mkdir()
    _git(["git", "init", "-q"], cwd=source)
    _git(["git", "config", "user.name", "SWE IA1 Test"], cwd=source)
    _git(
        ["git", "config", "user.email", "swe-ia1@example.invalid"],
        cwd=source,
    )
    (source / "solution.py").write_text("value = 'base'\n", encoding="utf-8")
    _git(["git", "add", "solution.py"], cwd=source)
    _git(["git", "commit", "-q", "-m", "base"], cwd=source)
    base_commit = _git(["git", "rev-parse", "HEAD^{commit}"], cwd=source)
    base_bare = tmp_path / "base.git"
    _git(
        [
            "git",
            "clone",
            "--quiet",
            "--bare",
            "--no-hardlinks",
            "--",
            str(source),
            str(base_bare),
        ]
    )
    candidate_tree = tmp_path / "candidate-testbed"
    shutil.copytree(source, candidate_tree, ignore=shutil.ignore_patterns(".git"))
    (candidate_tree / "solution.py").write_text(
        "value = 'candidate failure state'\n", encoding="utf-8"
    )
    return base_bare, base_commit, candidate_tree


def _command_inputs(tmp_path: Path) -> dict[str, object]:
    candidate = tmp_path / "candidate"
    task = tmp_path / "task"
    jobs = tmp_path / "jobs"
    trusted_harbor = tmp_path / "trusted-harbor"
    for directory in (candidate, task, jobs, trusted_harbor):
        directory.mkdir()
    return {
        "harbor_bin": trusted_harbor / ".venv/bin/harbor",
        "task_dir": task,
        "jobs_dir": jobs,
        "candidate_checkout": candidate,
        "trusted_harbor_root": trusted_harbor,
        "candidate_tree_digest": "git-tree:" + "a" * 40,
        "task_public_digest": "sha256:" + "b" * 64,
        "backend_digest": "sha256:" + "c" * 64,
        "nonce": "swe-cell-0123456789abcdef",
        "envelope_key_file": _private_file(
            tmp_path / "envelope.key", "00" * 32 + "\n"
        ),
        "model": _model(),
        "worker_timeout_seconds": 120,
        "candidate_harvest_grace_seconds": 12,
        "agent_timeout_multiplier": 2.0,
        "verifier_timeout_multiplier": 3.0,
    }


def test_swe_mini_empty_config_keeps_native_agent_command(tmp_path: Path) -> None:
    inputs = _command_inputs(tmp_path)

    command = harbor_swe_cell_command(**inputs, agent_config={})

    agent_index = command.index("--agent")
    assert command[agent_index + 1] == FROZEN_MINI_AGENT_IMPORT_PATH
    assert AGENT_IMPORT_PATH not in command
    assert json.loads(command[command.index("--mounts") + 1]) == [
        {
            "type": "bind",
            "source": str(inputs["candidate_checkout"]),
            "target": str(frozen_mini_agent.GUEST_CANDIDATE_ROOT),
            "read_only": True,
        }
    ]
    assert "--agent-env" in command
    assert "agent_ref=builtin:mini-swe-agent" not in _agent_kwarg_values(command)
    assert "agent_config_json={}" not in _agent_kwarg_values(command)
    assert "codec=tree_snapshot" in _agent_kwarg_values(command)
    assert "source=/testbed" in _agent_kwarg_values(command)
    assert f"payload_name={TREE_PAYLOAD_NAME}" in _agent_kwarg_values(command)


def test_frozen_mini_agent_has_one_shared_owner_and_no_swe_import_cycle() -> None:
    assert HarborFrozenMiniAgent.__module__ == (
        "rsi_arena.benchmarks.harbor_runtime.frozen_mini_agent"
    )
    assert not hasattr(harbor_backend, "HarborFrozenMiniAgent")
    assert not hasattr(harbor_backend, "HARBOR_AGENT_IMPORT_PATH")
    shared_source = Path(str(frozen_mini_agent.__file__)).read_text(encoding="utf-8")
    assert "rsi_arena.benchmarks.swe" not in shared_source
    assert '"/testbed"' not in __import__("inspect").getsource(
        HarborFrozenMiniAgent
    )
    constructor_fields = __import__("inspect").signature(
        HarborFrozenMiniAgent.__init__
    ).parameters
    assert not {"cwd", "workdir", "canonical_task_workdir"}.intersection(
        constructor_fields
    )
    assert {"codec", "source", "payload_name"}.issubset(constructor_fields)


def test_swe_mini_rejects_any_nonempty_config_before_command(
    tmp_path: Path,
) -> None:
    inputs = _command_inputs(tmp_path)

    with pytest.raises(
        ValueError,
        match="current native mini runner does not support inner-agent config",
    ):
        harbor_swe_cell_command(
            **inputs,
            agent_config={"ordinary_option": "unsupported"},
        )


@pytest.mark.parametrize("extra", ["artifact_source", "artifact_payload_name", "typo"])
def test_frozen_mini_rejects_unknown_constructor_kwargs(
    tmp_path: Path, extra: str
) -> None:
    command = harbor_swe_cell_command(**_command_inputs(tmp_path))
    kwargs = dict(arg.split("=", 1) for arg in _agent_kwarg_values(command))
    kwargs[extra] = "unexpected"
    credential = _private_file(tmp_path / "credential-handle", "credential")
    with pytest.raises(TypeError, match=f"unexpected keyword argument '{extra}'"):
        HarborFrozenMiniAgent(
            logs_dir=tmp_path,
            model_name="swe-model",
            extra_env={frozen_mini_agent.CREDENTIAL_HANDLE_ENV: str(credential)},
            **kwargs,
        )


@pytest.mark.parametrize(
    ("codec", "native_exit"),
    [
        ("tree_snapshot", 0),
        ("tree_snapshot", 1),
        ("tree_snapshot", TimeoutError),
        ("tree_snapshot", asyncio.CancelledError),
        ("native_state", 0),
    ],
)
def test_frozen_mini_runs_in_task_workdir_and_collects_selected_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    codec: str,
    native_exit: int | type[BaseException],
) -> None:
    base_bare, base_commit, candidate_tree = _swe_base_and_candidate_tree(tmp_path)
    logs_dir = tmp_path / "trial" / "agent"
    logs_dir.mkdir(parents=True)
    credential = _private_file(tmp_path / "credential-handle", "credential")
    inputs = _command_inputs(tmp_path)
    command = harbor_swe_cell_command(**inputs)
    kwargs = dict(arg.split("=", 1) for arg in _agent_kwarg_values(command))
    if codec == "native_state":
        kwargs.update(codec=codec, source="/workspace")
        del kwargs["payload_name"]

    def init_harbor_base(agent, *, logs_dir, model_name, logger):
        agent.logs_dir = logs_dir
        agent.model_name = model_name

    monkeypatch.setattr(HarborFrozenMiniAgent.__base__, "__init__", init_harbor_base)
    agent = HarborFrozenMiniAgent(
        logs_dir=logs_dir,
        model_name="swe-model",
        extra_env={frozen_mini_agent.CREDENTIAL_HANDLE_ENV: str(credential)},
        **kwargs,
    )
    commands: list[str] = []

    class Environment(_LocalTreeEnvironment):
        async def upload_file(self, _source: Path, _target: str) -> None:
            return None

        async def exec(
            self, *, command: str, timeout_sec: int, user: str | None = None
        ) -> SimpleNamespace:
            commands.append(command)
            if "minisweagent.run.mini" in command:
                upstream = (
                    frozen_mini_agent.GUEST_CANDIDATE_ROOT
                    / "src/harbor/agents/mini_swe_agent/upstream"
                )
                assert f"export PYTHONPATH={upstream / 'src'}" in command
                if isinstance(native_exit, int):
                    return SimpleNamespace(return_code=native_exit)
                raise native_exit()
            return SimpleNamespace(return_code=0)

        async def stop_service(self, service: str) -> None:
            assert "kill -TERM" in commands[-2]
            assert commands[-1].startswith("rm -f ")
            await super().stop_service(service)

    environment = Environment(candidate_tree)
    context = SimpleNamespace()
    run = agent.run("public task instruction", environment, context)
    if native_exit is asyncio.CancelledError:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(run)
    else:
        asyncio.run(run)
        execution = context.metadata["native_execution"]
        if isinstance(native_exit, int):
            assert execution["return_code"] == native_exit
        else:
            assert execution["exception_type"] == native_exit.__name__
        assert context.metadata["native_entrypoint"] == (
            "python -m minisweagent.run.mini"
        )
    assert not credential.exists()
    assert any("minisweagent.run.mini" in command for command in commands)

    model_delivery = __import__("yaml").safe_load(
        (logs_dir / "model-delivery.yaml").read_text(encoding="utf-8")
    )
    assert model_delivery["environment"] == {
        "environment_class": "local",
        "timeout": 30,
        "env": {
            "PAGER": "cat",
            "MANPAGER": "cat",
            "PIP_PROGRESS_BAR": "off",
        },
    }
    artifacts = logs_dir.parent / "artifacts" / "logs" / "artifacts"
    if codec == "native_state":
        assert environment.stop_calls == environment.download_calls == []
        assert not artifacts.exists()
        return
    assert environment.stop_calls == ["main"]
    assert environment.download_calls == ["/testbed"]
    envelope = verify_signed_envelope(
        json.loads((artifacts / "rsi-arena-envelope.json").read_bytes()), bytes(32)
    )
    assert envelope["candidate_tree_digest"] == inputs["candidate_tree_digest"]
    assert envelope["task_public_digest"] == inputs["task_public_digest"]
    assert envelope["bridge_identity_digest"] == inputs["backend_digest"]
    assert envelope["nonce"] == inputs["nonce"]
    snapshot = freeze_exported_task_snapshot(
        task_id="public-task",
        exported_tree_path=artifacts / TREE_PAYLOAD_NAME,
        base_bare=base_bare,
        base_commit=base_commit,
        destination=tmp_path / "measurement",
    )
    assert b"+value = 'candidate failure state'" in snapshot.patch_path.read_bytes()


def test_swe_terminus_selection_calls_shared_bridge_seam(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = _command_inputs(tmp_path)
    credential = _private_file(tmp_path / "credential", "credential")
    bridge_identity = harbor_agent_bridge_identity()
    observed: dict[str, object] = {}

    def fake_shared_bridge(**kwargs: object) -> tuple[str, ...]:
        observed.update(kwargs)
        return ("--agent", AGENT_IMPORT_PATH, "--agent-kwarg", "shared=true")

    monkeypatch.setattr(harbor_backend, "harbor_cli_agent_args", fake_shared_bridge)
    command = harbor_swe_cell_command(
        **inputs,
        agent_ref="builtin:terminus-2",
        agent_config={"nested": {"value": [1, True, None]}},
        bridge_identity_digest=bridge_identity,
        bwrap_path="/usr/bin/bwrap",
        credential_handle=credential,
    )

    assert command[command.index("--agent") + 1] == AGENT_IMPORT_PATH
    assert observed == {
        "agent_ref": "builtin:terminus-2",
        "agent_config": {"nested": {"value": [1, True, None]}},
        "benchmark_id": "swe",
        "candidate_checkout": inputs["candidate_checkout"],
        "trusted_harbor_root": inputs["trusted_harbor_root"],
        "codec": "tree_snapshot",
        "source": "/testbed",
        "payload_name": TREE_PAYLOAD_NAME,
        "nonce": inputs["nonce"],
        "candidate_tree_digest": inputs["candidate_tree_digest"],
        "task_public_digest": inputs["task_public_digest"],
        "bridge_identity_digest": bridge_identity,
        "envelope_key_file": inputs["envelope_key_file"],
        "worker_timeout_seconds": inputs["worker_timeout_seconds"],
        "cleanup_grace_seconds": inputs["candidate_harvest_grace_seconds"],
        "bwrap_path": "/usr/bin/bwrap",
        "credential_handle": credential,
        "credential_env_name": "SWE_DELIVERY_API_KEY",
        "provider_name": "openrouter",
        "provider_base_url": "https://openrouter.ai/api/v1",
        "provider_base_url_env_name": SWE_PROVIDER_BASE_URL_ENV,
    }


def test_swe_custom_ref_uses_shared_physical_serialization(tmp_path: Path) -> None:
    inputs = _command_inputs(tmp_path)
    credential = _private_file(tmp_path / "credential", "credential")
    config = {
        "object": {"z": 2, "a": [1, None]},
        "array": [1, "two", False],
        "json_looking_string": "true",
    }
    ref = "python:my_package.my_agent:run_agent"

    command = harbor_swe_cell_command(
        **inputs,
        agent_ref=ref,
        agent_config=config,
        bridge_identity_digest=harbor_agent_bridge_identity(),
        credential_handle=credential,
    )
    wire = _agent_kwarg_values(command)

    assert command[command.index("--agent") + 1] == AGENT_IMPORT_PATH
    assert "--mounts" not in command
    assert f"agent_ref={ref}" in wire
    assert "benchmark_id=swe" in wire
    assert "codec=tree_snapshot" in wire
    assert "source=/testbed" in wire
    assert f"payload_name={TREE_PAYLOAD_NAME}" in wire
    assert f"candidate_tree_digest={inputs['candidate_tree_digest']}" in wire
    encoded = next(
        value.split("=", 1)[1]
        for value in wire
        if value.startswith("agent_config_json=")
    )
    assert json.loads(encoded) == config
    assert f"provider_name={_model().provider_name}" in wire
    assert f"provider_base_url_env_name={SWE_PROVIDER_BASE_URL_ENV}" in wire
    assert "-m" in command and command[command.index("-m") + 1] == "swe-model"


def test_swe_bridge_context_has_no_verifier_or_private_authority() -> None:
    assert tuple(AgentExecutionContext.__dataclass_fields__) == (
        "benchmark_id",
        "instruction",
        "environment",
    )


def test_candidate_failure_run_exports_tree_and_swe_freezes_real_patch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_harbor_agent_context(monkeypatch)
    base_bare, base_commit, candidate_tree = _swe_base_and_candidate_tree(tmp_path)
    bridge = _tree_bridge(tmp_path)
    payload, marker = _candidate_failure_payload()
    _set_worker_payload(monkeypatch, bridge, payload)
    environment = _LocalTreeEnvironment(candidate_tree)
    context = SimpleNamespace(metadata=None)

    asyncio.run(
        bridge.run("public SWE instruction", environment, context)
    )

    assert context.metadata[CANDIDATE_RUNTIME_FAILURE_KEY] == marker
    assert environment.stop_calls == ["main"]
    assert environment.download_calls == ["/testbed"]
    exported_tree = (
        Path(bridge.logs_dir).parent
        / "artifacts"
        / "logs"
        / "artifacts"
        / TREE_PAYLOAD_NAME
    )
    assert exported_tree.is_file()
    envelope = verify_signed_envelope(
        json.loads((exported_tree.parent / "rsi-arena-envelope.json").read_bytes()),
        bridge._hmac_key,
    )
    assert envelope["nonce"] == bridge._nonce
    assert envelope["candidate_tree_digest"] == bridge._candidate_tree_digest
    assert envelope["task_public_digest"] == bridge._task_public_digest
    assert envelope["bridge_identity_digest"] == bridge._bridge_identity_digest
    snapshot = freeze_exported_task_snapshot(
        task_id="public-task",
        exported_tree_path=exported_tree,
        base_bare=base_bare,
        base_commit=base_commit,
        destination=tmp_path / "measurement",
    )
    assert snapshot.tree_path.is_file()
    assert snapshot.patch_path.is_file()
    assert b"+value = 'candidate failure state'" in snapshot.patch_path.read_bytes()


def test_tree_snapshot_timeout_harvests_then_preserves_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _base_bare, _base_commit, candidate_tree = _swe_base_and_candidate_tree(
        tmp_path
    )
    bridge = _tree_bridge(tmp_path)

    async def cancelled_worker(
        _instruction: str, _environment: object
    ) -> dict[str, object]:
        raise asyncio.CancelledError

    monkeypatch.setattr(bridge, "_run_candidate_worker", cancelled_worker)
    environment = _LocalTreeEnvironment(candidate_tree)
    context = SimpleNamespace(metadata={"existing": "unchanged"})

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            bridge.run("public SWE instruction", environment, context)
        )

    assert context.metadata == {"existing": "unchanged"}
    assert environment.stop_calls == ["main"]
    assert environment.download_calls == ["/testbed"]
    exported_tree = (
        Path(bridge.logs_dir).parent
        / "artifacts"
        / "logs"
        / "artifacts"
        / TREE_PAYLOAD_NAME
    )
    assert exported_tree.is_file()
    assert (exported_tree.parent / "rsi-arena-envelope.json").is_file()


def test_candidate_failure_tree_export_error_remains_infrastructure_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_harbor_agent_context(monkeypatch)
    _base_bare, _base_commit, candidate_tree = _swe_base_and_candidate_tree(
        tmp_path
    )
    bridge = _tree_bridge(tmp_path)
    payload, marker = _candidate_failure_payload()
    _set_worker_payload(monkeypatch, bridge, payload)
    environment = _LocalTreeEnvironment(candidate_tree, fail_download=True)
    context = SimpleNamespace(metadata=None)

    with pytest.raises(
        ArtifactValidationError,
        match="trusted tree download failed after environment stop",
    ):
        asyncio.run(
            bridge.run("public SWE instruction", environment, context)
        )

    assert context.metadata[CANDIDATE_RUNTIME_FAILURE_KEY] == marker
    assert environment.stop_calls == ["main"]
    assert environment.download_calls == ["/testbed"]
    exported_tree = (
        Path(bridge.logs_dir).parent
        / "artifacts"
        / "logs"
        / "artifacts"
        / TREE_PAYLOAD_NAME
    )
    assert not exported_tree.exists()


def test_integer_answer_candidate_failure_still_returns_without_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_harbor_agent_context(monkeypatch)
    bridge = _tree_bridge(tmp_path)
    payload, marker = _candidate_failure_payload()
    _set_worker_payload(monkeypatch, bridge, payload)

    class TrackingIntegerCodec:
        name = "integer_answer"

        def __init__(self) -> None:
            self.export_calls = 0

        async def export(self, *_args: object, **_kwargs: object) -> None:
            self.export_calls += 1

    codec = TrackingIntegerCodec()
    bridge._codec = codec
    context = SimpleNamespace(metadata=None)

    asyncio.run(
        bridge.run("public AIME instruction", object(), context)
    )

    assert context.metadata[CANDIDATE_RUNTIME_FAILURE_KEY] == marker
    assert codec.export_calls == 0


def test_integer_answer_timeout_harvest_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = _tree_bridge(tmp_path)

    class TrackingIntegerCodec:
        name = "integer_answer"

        def __init__(self) -> None:
            self.export_calls = 0

        async def export(self, *_args: object, **_kwargs: object) -> None:
            self.export_calls += 1

    async def cancelled_worker(
        _instruction: str, _environment: object
    ) -> dict[str, object]:
        raise asyncio.CancelledError

    codec = TrackingIntegerCodec()
    bridge._codec = codec
    monkeypatch.setattr(bridge, "_run_candidate_worker", cancelled_worker)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            bridge.run("public AIME instruction", object(), SimpleNamespace())
        )

    assert codec.export_calls == 1


def _swe_freeze_config(tmp_path: Path) -> dict[str, object]:
    snapshot = tmp_path / "snapshot"
    task = snapshot / "public-task"
    task.mkdir(parents=True)
    (task / "instruction.md").write_text("public instruction", encoding="utf-8")
    campaign = CampaignConfig.from_mapping(
        {
            "schema": "campaign-config",
            "campaign_id": "swe-ia1",
            "benchmarks": {
                "swe": {
                    "source_reference": "local-swe-snapshot",
                    "task_catalog_ref": "local-swe-catalog",
                }
            },
            "cells": {
                "cell": {
                    "method": "codex",
                    "benchmarks": ["swe"],
                }
            },
        }
    )
    boundary = DatasetBoundary(
        development_set=freeze_development_set(
            [TaskRef("public-task", cluster="owner/repo", benchmark_id="swe")]
        ),
        held_out_set=freeze_held_out_set_for_evaluator(
            "swe-held-out", ["held-out-task"]
        ),
    )
    freeze = CampaignFreeze.create(campaign, {"swe": boundary})
    return {
        "campaign_freeze": freeze.as_dict(),
        "cell_id": "cell",
        "backend": {
            "snapshot_root": str(snapshot),
            "trusted_harbor_root": str(tmp_path / "trusted-harbor"),
            "model": {
                "model_name": "swe-model",
                "model_revision": "revision-swe",
                "api_base_url": "https://provider.invalid/v1",
                "provider_name": "openrouter",
                "credential_source_env": "SWE_SOURCE_API_KEY",
                "credential_delivery_env": "SWE_DELIVERY_API_KEY",
            },
        },
    }


def test_swe_mini_empty_config_freezes(tmp_path: Path) -> None:
    config = _swe_freeze_config(tmp_path)
    selection = FrozenInnerAgentSelection(
        "builtin:mini-swe-agent", MappingProxyType({})
    )

    package = freeze_swe_benchmark(
        config,
        control_root=tmp_path / "control",
        inner_agent_selection=selection,
    )

    assert dict(package.inner_agent_selection.config) == {}


def test_swe_integration_rejects_task_timeout_budget_during_construction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir = tmp_path / "task"
    task_dir.mkdir()
    (task_dir / "task.toml").write_text(
        """
[task]
name = "public-task"
[agent]
timeout_sec = 3000.0
[verifier]
timeout_sec = 3000.0
[environment]
build_timeout_sec = 1800.0
""".strip()
        + "\n",
        encoding="utf-8",
    )
    valid_budget = harbor_timeout_budget(
        task_dir,
        worker_timeout_seconds=1800.0,
        candidate_harvest_grace_seconds=60.0,
        verifier_timeout_seconds=3000.0,
        harbor_wall_timeout_seconds=9600.0,
        cleanup_grace_seconds=30.0,
    )
    assert valid_budget.required_harbor_wall_seconds == 9180.0

    spec = SimpleNamespace(task_dir=task_dir)
    monkeypatch.setattr(
        swe_composition,
        "prepare_swe_attempt_evaluation_tasks",
        lambda *_args, **_kwargs: (spec,),
    )
    monkeypatch.setattr(
        swe_composition,
        "prepare_swe_development_task",
        lambda *_args, **_kwargs: spec,
    )
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    plan = SimpleNamespace(
        development_task_ids=("public-task",),
        freeze_id="sha256:" + "a" * 64,
    )
    package = FrozenSweBenchmark(
        freeze=SimpleNamespace(freeze_id=plan.freeze_id),
        plan=plan,
        config=MappingProxyType(
            {
                "backend": {
                    "trusted_harbor_root": str(tmp_path / "harbor"),
                    "worker_timeout_seconds": 1800.0,
                    "candidate_harvest_grace_seconds": 60.0,
                    "verifier_timeout_seconds": 3000.0,
                    "harbor_wall_timeout_seconds": 7800.0,
                    "cleanup_grace_seconds": 30.0,
                    "model": {
                        "model_name": "swe-model",
                        "model_revision": "revision-swe",
                        "api_base_url": "https://provider.invalid/v1",
                        "provider_name": "openrouter",
                        "credential_source_env": "SWE_SOURCE_API_KEY",
                        "credential_delivery_env": "SWE_DELIVERY_API_KEY",
                    },
                }
            }
        ),
        control_root=tmp_path / "control",
        snapshot_root=tmp_path / "snapshot",
        authority_relative="benchmark-runtime/swe/task-authority",
        authority_digest="sha256:" + "b" * 64,
        task_tree_digest="sha256:" + "c" * 64,
        inner_agent_selection=FrozenInnerAgentSelection(
            "builtin:mini-swe-agent", MappingProxyType({})
        ),
    )
    layout = SimpleNamespace(root=tmp_path / "run", trusted_runtime_root=runtime_root)

    with pytest.raises(
        SweHarborCellError,
        match=r"Harbor wall timeout \(7800s\).*\(9180s\)",
    ):
        package.integration_factory(
            trusted_root=tmp_path / "trusted",
            scope=ScopeSpec(editable=("src/**",)),
            layout=layout,
            gateway=object(),
            development_concurrency=1,
        )


def test_swe_mini_rejects_any_nonempty_config_before_freeze(
    tmp_path: Path,
) -> None:
    config = _swe_freeze_config(tmp_path)
    selection = FrozenInnerAgentSelection(
        "builtin:mini-swe-agent",
        MappingProxyType({"ordinary_option": "unsupported"}),
    )
    control_root = tmp_path / "control"

    with pytest.raises(
        ValueError,
        match="current native mini runner does not support inner-agent config",
    ):
        freeze_swe_benchmark(
            config,
            control_root=control_root,
            inner_agent_selection=selection,
        )

    assert not control_root.exists()


def test_swe_ref_and_model_drift_are_resume_errors(tmp_path: Path) -> None:
    config = _swe_freeze_config(tmp_path)
    selection = FrozenInnerAgentSelection(
        "builtin:terminus-2", MappingProxyType({"mode": "trusted"})
    )
    control_root = tmp_path / "control"
    package = freeze_swe_benchmark(
        config,
        control_root=control_root,
        inner_agent_selection=selection,
    )

    resumed = resume_swe_benchmark(
        config,
        package.resolved_identity,
        control_root=control_root,
        inner_agent_selection=selection,
    )
    assert resumed.resolved_identity == package.resolved_identity

    drifted_ref = FrozenInnerAgentSelection(
        "python:my_package.my_agent:run_agent",
        MappingProxyType({"mode": "trusted"}),
    )
    with pytest.raises(RunValidationError, match="benchmark identity"):
        resume_swe_benchmark(
            config,
            package.resolved_identity,
            control_root=control_root,
            inner_agent_selection=drifted_ref,
        )

    drifted_model = copy.deepcopy(config)
    drifted_model["backend"]["model"]["model_name"] = "different-swe-model"
    with pytest.raises(RunValidationError, match="benchmark identity"):
        resume_swe_benchmark(
            drifted_model,
            package.resolved_identity,
            control_root=control_root,
            inner_agent_selection=selection,
        )


def test_shared_bridge_outcome_stays_inside_swe_patch_and_verifier_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout_root = tmp_path / "run"
    trusted_runtime = layout_root / ".trusted"
    trusted_runtime.mkdir(parents=True)
    task_dir = tmp_path / "task"
    candidate_dir = tmp_path / "candidate"
    task_dir.mkdir()
    candidate_dir.mkdir()
    (task_dir / "task.toml").write_text("[task]\nname = 'public-task'\n")

    runner = object.__new__(HarborSweTaskCellRunner)
    runner.layout = SimpleNamespace(
        root=layout_root, trusted_runtime_root=trusted_runtime
    )
    runner.trusted_harbor_root = tmp_path / "trusted-harbor"
    runner.harbor_bin = runner.trusted_harbor_root / ".venv/bin/harbor"
    runner.docker = tmp_path / "docker"
    runner.model = _model("swe-only-model")
    runner.agent_ref = "python:my_package.my_agent:run_agent"
    runner.agent_config = MappingProxyType({"shared": {"depth": 2}})
    runner.bridge_identity_digest = harbor_agent_bridge_identity()
    runner.bwrap_path = "/usr/bin/bwrap"
    runner.worker_timeout_seconds = 120.0
    runner.candidate_harvest_grace_seconds = 12.0
    runner.verifier_timeout_seconds = 180.0
    runner.harbor_wall_timeout_seconds = 900.0
    runner.cleanup_grace_seconds = 7.0
    runner.key_path = _private_file(
        trusted_runtime / "envelope.key", "00" * 32 + "\n"
    )
    runner.hmac_key = bytes(32)
    runner._backend_digest = "sha256:" + "d" * 64
    runner.harbor_executable_sha256 = "sha256:" + "e" * 64
    runner.credential_value = "credential"
    runner.harbor_controller = None

    candidate = GatewayCandidate(
        checkout_path=candidate_dir,
        commit_sha="1" * 40,
        tree_sha="2" * 40,
        root_commit_sha="3" * 40,
        scope_digest="sha256:" + "4" * 64,
        gateway_id="gateway",
        issue_id="issue",
    )
    spec = TrustedSweTaskSpec(
        task_id="public-task",
        task_dir=task_dir,
        instruction="public instruction only",
        repo="owner/repo",
        base_commit="5" * 40,
        source_image="image@sha256:" + "6" * 64,
        public_material_digest="sha256:" + "7" * 64,
        evaluator_material_digest="sha256:" + "8" * 64,
        static_evaluator_digest="sha256:" + "9" * 64,
        task_snapshot_digest="sha256:" + "a" * 64,
        split_digest="sha256:" + "b" * 64,
        operation="attempt-evaluation",
        official_task_identity=SimpleNamespace(),
    )
    events: list[str] = []
    command_values: dict[str, object] = {}
    validated_values: dict[str, object] = {}

    timeout_budget = SimpleNamespace(
        agent_timeout_multiplier=2.0,
        verifier_timeout_multiplier=3.0,
        as_dict=lambda: {"agent_phase_seconds": 132.0},
    )
    monkeypatch.setattr(
        harbor_backend,
        "harbor_timeout_budget",
        lambda *_a, **_k: timeout_budget,
    )
    material_snapshots: dict[Path, object] = {}

    def fake_materials(path: Path) -> object:
        resolved = Path(path).resolve()
        material_snapshots.setdefault(
            resolved,
            SimpleNamespace(
                public_digest=spec.public_material_digest,
                evaluator_digest=spec.evaluator_material_digest,
            ),
        )
        return material_snapshots[resolved]

    monkeypatch.setattr(harbor_backend, "snapshot_task_materials", fake_materials)

    class FakeSourceExport:
        runtime_image_ref = "image@sha256:" + "6" * 64
        repo_head = "5" * 40
        digest = "sha256:" + "c" * 64

        @staticmethod
        def runtime_identity() -> SimpleNamespace:
            return SimpleNamespace(as_dict=lambda: {"schema": "runtime"})

        @staticmethod
        def binding() -> dict[str, object]:
            return {"schema": "source-export"}

    class FakeSource:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        @staticmethod
        def export_fresh_repo(destination: Path) -> FakeSourceExport:
            destination.mkdir()
            return FakeSourceExport()

        @staticmethod
        def revalidate_runtime_identity(*_args: object, **_kwargs: object) -> None:
            return None

    monkeypatch.setattr(harbor_backend, "OfficialSweTaskSource", FakeSource)

    def fake_materialize(
        _source: Path, destination: Path, **_kwargs: object
    ) -> dict[str, object]:
        destination.mkdir()
        (destination / "task.toml").write_text("[task]\nname = 'public-task'\n")
        return {"schema": "content-pinned"}

    monkeypatch.setattr(
        harbor_backend,
        "materialize_content_pinned_task_package",
        fake_materialize,
    )

    def fake_subprocess_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        Path(command[-1]).mkdir()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(harbor_backend.subprocess, "run", fake_subprocess_run)

    def fake_command(**kwargs: object) -> tuple[str, ...]:
        events.append("bridge-command")
        command_values.update(kwargs)
        return ("harbor", "run")

    monkeypatch.setattr(harbor_backend, "harbor_swe_cell_command", fake_command)

    def fake_stage(cell_root: Path) -> Path:
        return _private_file(cell_root / "credential", "credential")

    runner._stage_credential_handle = fake_stage

    class FakeProcess:
        returncode = 0

        @staticmethod
        def wait(*, timeout: float) -> None:
            assert timeout == 900.0

    runner._start_harbor_process = lambda *_a, **_k: FakeProcess()
    monkeypatch.setattr(
        harbor_backend,
        "_stop_scoped_compose_containers",
        lambda *_a, **_k: None,
    )

    trial_dir = layout_root / "trial"
    runtime_marker = {
        "kind": "candidate_runtime_failure",
        "exception_type": "RuntimeError",
        "message": "credential failed while running public-task",
    }

    def fake_validated_result(_job: Path, **kwargs: object) -> dict[str, object]:
        events.append("verifier-result-validated")
        validated_values.update(kwargs)
        (trial_dir / "artifacts/logs/artifacts").mkdir(parents=True)
        tree_payload = (
            trial_dir / "artifacts/logs/artifacts" / TREE_PAYLOAD_NAME
        )
        tree_payload.write_bytes(b"tree")
        (trial_dir / "agent").mkdir()
        (trial_dir / "agent/trajectory.json").write_text("{}")
        (trial_dir / "agent/agent-context.json").write_text("{}")
        return {
            "agent_result": {
                "n_input_tokens": 11,
                "n_output_tokens": 7,
                "n_cache_tokens": 3,
                "cost_usd": 0.25,
                "metadata": {CANDIDATE_RUNTIME_FAILURE_KEY: runtime_marker},
            },
            "verifier_result": {"rewards": {"reward": 0.0}},
        }

    monkeypatch.setattr(
        harbor_backend, "load_validated_trial_result", fake_validated_result
    )
    monkeypatch.setattr(harbor_backend, "_trial_directory", lambda _job: trial_dir)

    def fake_freeze_snapshot(**kwargs: object) -> FrozenTaskSnapshot:
        events.append("swe-patch-collected")
        destination = Path(kwargs["destination"])
        destination.mkdir()
        tree = destination / "tree.tar"
        patch = destination / "candidate.patch"
        tree.write_bytes(b"tree")
        patch.write_bytes(b"patch")
        return FrozenTaskSnapshot(
            task_id="public-task",
            base_commit="5" * 40,
            tree_path=tree,
            tree_digest="sha256:" + "d" * 64,
            patch_path=patch,
            patch_digest="sha256:" + "e" * 64,
            file_count=1,
            total_bytes=4,
        )

    monkeypatch.setattr(
        harbor_backend, "freeze_exported_task_snapshot", fake_freeze_snapshot
    )

    measurement = runner._run_physical_cell(
        candidate,
        spec,
        runtime_use={},
        started=0.0,
        cell_id="swe-cell-test",
    )

    assert events == [
        "bridge-command",
        "verifier-result-validated",
        "swe-patch-collected",
    ]
    assert command_values["agent_ref"] == runner.agent_ref
    assert command_values["agent_config"] == runner.agent_config
    assert command_values["candidate_checkout"] == candidate_dir.resolve()
    assert command_values["candidate_tree_digest"] == candidate.tree_sha
    assert command_values["task_public_digest"] == spec.public_material_digest
    assert "instruction" not in command_values
    assert "verifier" not in command_values
    assert "answer" not in command_values
    assert validated_values["expected_agent_name"] == AGENT_IMPORT_PATH
    assert validated_values["expected_model"] == "swe-only-model"
    assert validated_values["require_separate_verifier"] is True
    envelope = validated_values["artifact_expectation"]
    assert envelope.bridge_identity_digest == runner.bridge_identity_digest
    assert measurement.score == 0.0
    assert measurement.input_tokens == 11
    assert measurement.output_tokens == 7
    assert measurement.cost_usd == 0.25
    assert set(measurement.artifact_refs) >= {
        "tree",
        "patch",
        "trajectory",
        "agent_context",
        "harbor_job",
    }
    assert measurement.provenance["inner_agent_ref"] == runner.agent_ref
    assert measurement.provenance["agent_import_path"] == AGENT_IMPORT_PATH
    assert measurement.provenance["verifier_environment_mode"] == "separate"
    recorded_marker = measurement.provenance[CANDIDATE_RUNTIME_FAILURE_KEY]
    assert recorded_marker["kind"] == "candidate_runtime_failure"
    assert recorded_marker["exception_type"] == "RuntimeError"
    assert "credential" not in recorded_marker["message"]
    assert "public-task" not in recorded_marker["message"]
