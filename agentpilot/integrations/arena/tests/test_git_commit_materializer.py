"""Offline exact-commit transport, including intentionally incomplete history."""

from __future__ import annotations

import hashlib
import os
import subprocess

import pytest

from agentpilot_arena.runtime.arena_paired import GitCommitMaterializer


def _env():
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "LC_ALL": "C",
    }


def _git(root, *args, input=None):
    return subprocess.run(
        ("git", "-C", str(root), *args),
        input=input,
        check=True,
        capture_output=True,
        env=_env(),
        timeout=20,
    ).stdout


def _state(root):
    return {
        str(path.relative_to(root)): (
            path.lstat().st_mode,
            (
                os.readlink(path)
                if path.is_symlink()
                else hashlib.sha256(path.read_bytes()).hexdigest()
            ),
        )
        for path in root.rglob("*")
        if path.is_file() or path.is_symlink()
    }


def _commit(root, message):
    _git(root, "add", "--all")
    _git(root, "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD").decode().strip()


@pytest.fixture
def history(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "materializer fixture")
    _git(root, "config", "user.email", "fixture@example.invalid")
    (root / "deleted.txt").write_text("old history blob\n")
    first = _commit(root, "first")
    old_blob = _git(root, "rev-parse", "HEAD:deleted.txt").decode().strip()
    (root / "deleted.txt").unlink()
    (root / "solver.py").write_text("print('current')\n")
    (root / "solver.py").chmod(0o755)
    (root / "alias").symlink_to("solver.py")
    base = _commit(root, "current")
    return root, first, base, old_blob


def _snapshot(root, parent):
    (root / "solver.py").write_text("print('candidate')\n")
    _git(root, "add", "solver.py")
    tree = _git(root, "write-tree").decode().strip()
    return (
        _git(root, "commit-tree", tree, "-p", parent, input=b"anonymous\n")
        .decode()
        .strip()
    )


def _partial(root, object_id, tmp_path):
    # The local promisor has the missing object. Any accidental lazy fetch
    # would mutate source, so failure tests also detect silent hydration.
    remote = tmp_path / "promisor.git"
    _git(tmp_path, "clone", "--bare", "--no-hardlinks", str(root), str(remote))
    _git(root, "config", "remote.origin.url", str(remote))
    _git(root, "config", "remote.origin.promisor", "true")
    _git(root, "config", "remote.origin.partialclonefilter", "blob:none")
    _git(root, "config", "extensions.partialClone", "origin")
    (root / ".git" / "objects" / object_id[:2] / object_id[2:]).unlink()


def _assert_materialized(root, commit, target, *, shallow=None):
    before = _state(root)
    original_commit = _git(root, "cat-file", "commit", commit)
    original_tree = _git(root, "ls-tree", "-r", "-z", commit)
    target.mkdir(exist_ok=True)
    metadata = GitCommitMaterializer(root)(commit.encode(), target)
    assert dict(metadata) == {"materializer": "trusted-git-commit", "commit": commit}
    assert _git(target, "rev-parse", "HEAD").decode().strip() == commit
    assert _git(target, "cat-file", "commit", "HEAD") == original_commit
    assert _git(target, "ls-tree", "-r", "-z", "HEAD") == original_tree
    assert _git(target, "status", "--porcelain") == b""
    _git(target, "fsck", "--connectivity-only", "--no-reflogs", "HEAD")
    assert not (target / ".git" / "objects" / "info" / "alternates").exists()
    if shallow is not None:
        expected = [shallow] if isinstance(shallow, str) else sorted(shallow)
        assert (
            sorted((target / ".git" / "shallow").read_text().splitlines()) == expected
        )
        assert _git(target, "rev-parse", "--is-shallow-repository") == b"true\n"
    for record in original_tree.split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, kind, object_id = metadata.split()
        if kind != b"blob":
            continue
        checked_out = target / os.fsdecode(path)
        content = _git(root, "cat-file", "blob", object_id.decode())
        if mode == b"120000":
            assert os.fsencode(os.readlink(checked_out)) == content
        else:
            assert checked_out.read_bytes() == content
            assert bool(checked_out.stat().st_mode & 0o111) == (mode == b"100755")
    assert _state(root) == before
    return target


@pytest.mark.parametrize("selection", ["head", "ancestor", "branch"])
def test_materializes_published_commits_without_head_descendant_restriction(
    history, tmp_path, selection
):
    root, first, base, _ = history
    commit = base if selection == "head" else first
    if selection == "branch":
        tree = _git(root, "rev-parse", first + "^{tree}").decode().strip()
        commit = (
            _git(root, "commit-tree", tree, input=b"unrelated published branch\n")
            .decode()
            .strip()
        )
        _git(root, "update-ref", "refs/heads/other", commit)
    _assert_materialized(root, commit, tmp_path / "target", shallow=commit)


def test_true_root_commit_with_no_parent(history, tmp_path):
    root, first, _, _ = history
    _git(root, "checkout", "--detach", first)
    _assert_materialized(root, first, tmp_path / "target", shallow=first)


@pytest.mark.parametrize("anonymous", [False, True])
def test_complete_current_tree_does_not_require_historical_blobs(
    history, tmp_path, anonymous
):
    root, _, base, old_blob = history
    commit = _snapshot(root, base) if anonymous else base
    _partial(root, old_blob, tmp_path)
    _assert_materialized(root, commit, tmp_path / "target", shallow=base)


@pytest.mark.parametrize("anonymous", [False, True])
def test_shallow_source_propagates_valid_boundary(history, tmp_path, anonymous):
    root, _, base, _ = history
    shallow_source = tmp_path / "shallow-source"
    _git(tmp_path, "clone", "--depth=1", "--no-local", str(root), str(shallow_source))
    _git(shallow_source, "config", "user.name", "materializer fixture")
    _git(shallow_source, "config", "user.email", "fixture@example.invalid")
    commit = _snapshot(shallow_source, base) if anonymous else base
    _assert_materialized(shallow_source, commit, tmp_path / "target", shallow=base)


@pytest.mark.parametrize("anonymous", [False, True])
def test_missing_current_blob_fails_without_source_hydration(
    history, tmp_path, anonymous
):
    root, _, base, _ = history
    commit = _snapshot(root, base) if anonymous else base
    current_blob = _git(root, "rev-parse", commit + ":solver.py").decode().strip()
    _partial(root, current_blob, tmp_path)
    before = _state(root)
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(RuntimeError):
        GitCommitMaterializer(root)(commit.encode(), target)
    assert _state(root) == before


@pytest.mark.parametrize(
    "raw", [b"HEAD", b"-" * 40, b"a" * 39, b"A" * 40, b"\xff" * 40]
)
def test_invalid_id_is_rejected_before_destination_mutation(history, tmp_path, raw):
    root, *_ = history
    target = tmp_path / "target"
    target.mkdir()
    before = _state(root)
    with pytest.raises(ValueError, match="identity is invalid"):
        GitCommitMaterializer(root)(raw, target)
    assert not list(target.iterdir())
    assert _state(root) == before


def test_missing_commit_fails_without_source_mutation(history, tmp_path):
    root, *_ = history
    before = _state(root)
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(RuntimeError):
        GitCommitMaterializer(root)(b"0" * 40, target)
    assert _state(root) == before


def test_unadvertised_unrelated_snapshot_is_rejected(history, tmp_path):
    root, first, _, _ = history
    tree = _git(root, "rev-parse", first + "^{tree}").decode().strip()
    unrelated = (
        _git(root, "commit-tree", tree, input=b"unrelated unpublished\n")
        .decode()
        .strip()
    )
    before = _state(root)
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(RuntimeError, match="not a descendant"):
        GitCommitMaterializer(root)(unrelated.encode(), target)
    assert _state(root) == before


def test_destination_cannot_overwrite_source(history):
    root, _, base, _ = history
    before = _state(root)
    with pytest.raises(ValueError, match="destination overlaps source"):
        GitCommitMaterializer(root)(base.encode(), root)
    assert _state(root) == before


def test_materializes_into_arena_workspace_copy(history, tmp_path):
    root, _, base, _ = history
    target = tmp_path / "target"
    target.mkdir()
    (target / "solver.py").write_text("old workspace copy\n")
    (target / "untracked-old.txt").write_text("old workspace copy\n")
    _assert_materialized(root, base, target, shallow=base)
    assert not (target / "untracked-old.txt").exists()


@pytest.mark.parametrize("shape", ["empty_tree_change", "intermediate", "merge"])
def test_unpublished_snapshot_preserves_parents_without_obsolete_history(
    history, tmp_path, shape
):
    root, first, base, _ = history
    tree = _git(root, "rev-parse", base + "^{tree}").decode().strip()
    if shape == "empty_tree_change":
        commit = (
            _git(root, "commit-tree", tree, "-p", base, input=b"no tree change\n")
            .decode()
            .strip()
        )
        boundary = base
    elif shape == "merge":
        commit = (
            _git(root, "commit-tree", tree, "-p", base, "-p", first, input=b"merge\n")
            .decode()
            .strip()
        )
        boundary = (base, commit)
    else:
        (root / "obsolete.txt").write_text("intermediate only\n")
        _git(root, "add", "obsolete.txt")
        mid_tree = _git(root, "write-tree").decode().strip()
        mid_blob = _git(root, "rev-parse", mid_tree + ":obsolete.txt").decode().strip()
        intermediate = (
            _git(root, "commit-tree", mid_tree, "-p", base, input=b"intermediate\n")
            .decode()
            .strip()
        )
        commit = (
            _git(root, "commit-tree", tree, "-p", intermediate, input=b"final\n")
            .decode()
            .strip()
        )
        (root / ".git" / "objects" / mid_blob[:2] / mid_blob[2:]).unlink()
        boundary = (base, commit)
    _assert_materialized(root, commit, tmp_path / "target", shallow=boundary)


def test_empty_increment_remains_valid_after_direct_transfer_failure(
    history, tmp_path, monkeypatch
):
    root, _, base, _ = history
    fetch = GitCommitMaterializer._fetch_shallow
    calls = []

    def interrupted(self, target, commit):
        calls.append(commit)
        if len(calls) == 1:
            raise RuntimeError("one local transfer interruption")
        return fetch(self, target, commit)

    monkeypatch.setattr(GitCommitMaterializer, "_fetch_shallow", interrupted)
    _assert_materialized(root, base, tmp_path / "target", shallow=base)
    assert calls == [base, base]


def test_anonymous_snapshot_delta_object_limit(history, tmp_path):
    root, _, base, _ = history
    additions = root / "new-files"
    additions.mkdir()
    for i in range(4096):
        (additions / str(i)).write_text(f"unique blob {i}\n")
    _git(root, "add", "new-files")
    tree = _git(root, "write-tree").decode().strip()
    commit = (
        _git(root, "commit-tree", tree, "-p", base, input=b"too many objects\n")
        .decode()
        .strip()
    )
    before = _state(root)
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(RuntimeError, match="object closure is invalid"):
        GitCommitMaterializer(root)(commit.encode(), target)
    assert _state(root) == before


@pytest.mark.parametrize(
    "fault", ["oversized_pack", "pack_failure", "index_failure", "timeout"]
)
def test_snapshot_transfer_failures_are_not_admitted(
    history, tmp_path, monkeypatch, fault
):
    root, _, base, _ = history
    commit = _snapshot(root, base)
    before = _state(root)
    real_run = subprocess.run
    intercepted = []

    def run(args, **kwargs):
        if "pack-objects" in args:
            intercepted.append("pack")
            if fault == "oversized_pack":
                kwargs["stdout"].seek(64 * 1024 * 1024)
                kwargs["stdout"].write(b"x")
                return subprocess.CompletedProcess(args, 0, stderr=b"")
            if fault == "pack_failure":
                return subprocess.CompletedProcess(args, 1, stderr=b"broken pack")
            if fault == "timeout":
                assert kwargs["timeout"] == 120.0
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        if "index-pack" in args:
            intercepted.append("index")
            if fault == "index_failure":
                return subprocess.CompletedProcess(args, 1, stderr=b"broken import")
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    target = tmp_path / "target"
    target.mkdir()
    expected = subprocess.TimeoutExpired if fault == "timeout" else RuntimeError
    with pytest.raises(expected):
        GitCommitMaterializer(root)(commit.encode(), target)
    assert intercepted == (["pack", "index"] if fault == "index_failure" else ["pack"])
    assert _state(root) == before
