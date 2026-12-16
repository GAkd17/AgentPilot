"""Token reports read only canonical usage and never sum diagnostic fields twice."""

import json
from types import SimpleNamespace

import pytest

from rsi_arena.common import UsageLedger
from rsi_arena.run_layout import read_jsonl
from rsi_arena.webui import usage


def _replay(monkeypatch, rows):
    run = SimpleNamespace(layout=SimpleNamespace(run_id="example"), usage=tuple(rows))
    monkeypatch.setattr(usage, "open_run_replay", lambda root: (run, {}, None))


def test_report_uses_ledger_roles_and_does_not_mutate_records(tmp_path, monkeypatch, capsys):
    path = tmp_path / "usage.jsonl"
    ledger = UsageLedger(path, method="codex", run_id="example")
    try:
        # Native coding sessions use solver-agent with search spend.
        ledger.record("solver-agent", "a", spend_kind="search", tokens_in=10,
                      tokens_out=4, cache_read_tokens=3, cache_tokens=3, thinking_tokens=2)
        ledger.record("coding", "a", usage_scope="session_cumulative_cost_delta_leaf",
                      cost_usd=1.0)
        ledger.record("coding", "a", usage_scope="session_cumulative_cost_observation")
        ledger.record("solver-agent", "b", spend_kind="evaluation", tokens_in=20,
                      tokens_out=5, usage_scope="development", cache_tokens=6)
        ledger.record("verifier/judge", "c", tokens_in=2, tokens_out=0)
    finally:
        ledger.close()
    before = path.read_bytes()
    _replay(monkeypatch, read_jsonl(path))
    assert usage.main(["--run-root", str(tmp_path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["run_id"] == "example"
    assert result["total"]["records"] == 3
    assert result["total"]["total_tokens"] == 41
    assert result["total"]["observed_cache_read_tokens"] == 9
    assert result["total"]["observed_thinking_tokens"] == 2
    assert {key: value["total_tokens"] for key, value in result["by_role"].items()} == {
        "optimizer": 14, "harness": 25, "judge": 2,
    }
    assert path.read_bytes() == before


def test_partial_fields_preserve_observed_zeros_and_subtotals(monkeypatch, capsys):
    _replay(monkeypatch, [
        {"spend_kind": "search", "input_tokens": 11, "output_tokens": None},
        {"spend_kind": "search", "input_tokens": 0, "output_tokens": 0},
        {"role": "verifier/judge", "output_tokens": 3},
    ])
    summary = usage.token_usage_report("run")
    assert summary["total"]["total_tokens"] is None
    assert summary["total"]["observed_total_tokens"] == 14
    assert summary["total"]["partial_records"] == 2
    assert summary["by_role"]["optimizer"]["observed_output_tokens"] == 0
    assert summary["by_role"]["harness"]["observed_total_tokens"] is None
    assert usage.main(["--run-root", "run"]) == 0
    assert "incomplete" in capsys.readouterr().out


@pytest.mark.parametrize("metadata", [
    {"usage_scope": "observed_lower_bound"},
    {"token_status": "unverified"},
    {"provider_call_status": "in_flight"},
    {"output_token_status": "missing"},
])
def test_subtotals_are_never_reported_as_complete(monkeypatch, metadata):
    _replay(monkeypatch, [{"input_tokens": 10, "output_tokens": 1, **metadata}])
    totals = usage.token_usage_report("run")["total"]
    assert totals["total_tokens"] is None
    assert totals["observed_total_tokens"] == 11


def test_empty_run_is_unknown(monkeypatch, capsys):
    _replay(monkeypatch, [])
    assert usage.main(["--run-root", "empty"]) == 0
    assert "unknown" in capsys.readouterr().out
    totals = usage.token_usage_report("empty")["total"]
    assert totals["total_tokens"] is totals["observed_total_tokens"] is None


def test_invalid_root_is_not_created(tmp_path, capsys):
    root = tmp_path / "absent"
    assert usage.main(["--run-root", str(root)]) == 2
    assert "run authority" in capsys.readouterr().err
    assert not root.exists()
