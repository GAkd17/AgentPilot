"""Prospective paired decisions across Thanksgiving and a shortened session."""

import json
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

import pytest
from rsi_arena.benchmarks.trading import paper
from rsi_arena.contracts import canonical_digest
from rsi_arena.run_layout import RunValidationError

pytest.importorskip("exchange_calendars")


def _day(stamp, opening, close):
    return {
        "date": stamp,
        "bars": {
            "ABC": {
                "open": opening,
                "high": max(opening, close),
                "low": min(opening, close),
                "close": close,
                "volume": 10_000,
            }
        },
    }


@pytest.fixture
def market(tmp_path, monkeypatch):
    days = [
        _day("2026-11-24", 80, 90),
        _day("2026-11-25", 90, 95),
        _day("2026-11-27", 100, 110),
        _day("2026-11-30", 110, 121),
        _day("2026-12-01", 121, 122),
    ]
    env = SimpleNamespace(
        days=days,
        release=SimpleNamespace(
            days=deepcopy(days[:2]),
            lookback=2,
            horizon=2,
            digest="historical-release",
            rules={"initial_cash": 1000, "fee_bps": 0, "slippage_bps": 0},
        ),
        selection={"seed": "original", "selected": "winner"},
        called=[],
        now="2026-11-25T21:00:00Z",
    )
    monkeypatch.setattr(paper, "_now", lambda: datetime.fromisoformat(env.now))

    def decide(tree, obs):
        env.called.append((tree, obs))
        return {
            "job": f"job-{len(env.called)}",
            "decision": {
                "target_weights": {"ABC": int(tree == "winner")},
                "cash_weight": int(tree == "original"),
                "reason": "Fixed fixture",
            },
        }

    def advance(size, provider="yahoo", policy=decide):
        return paper._book(
            tmp_path, env.release, env.selection, env.days[:size], provider, policy
        )

    env.advance = advance
    env.decide = decide
    return env


def test_pair_visible_close_next_open_and_completion(market, tmp_path):
    waiting = market.advance(2)
    assert waiting["status"] == "waiting_for_close"
    assert waiting["pending_execution"] == "2026-11-27"
    assert waiting["metrics"] == {"original": None, "winner": None}
    assert [tree for tree, _ in market.called] == ["original", "winner"]
    for _, obs in market.called:
        assert obs["as_of"] == "2026-11-25"
        assert obs["history"] == market.days[:2]
        assert obs["account"]["equity"] == 1000

    market.now = "2026-11-27T17:59:59Z"
    with pytest.raises(ValueError):
        market.advance(3)  # The early close has not arrived yet.
    assert market.advance(2) == waiting
    assert len(market.called) == 2

    market.now = "2026-11-27T18:00:00Z"
    rolling = market.advance(3)
    assert rolling["pending_execution"] == "2026-11-30"
    assert rolling["metrics"]["winner"]["final_equity"] == 1100
    assert market.advance(3) == rolling
    assert len(market.called) == 4
    winner = dict(market.called[-2:])["winner"]
    assert winner["history"] == market.days[1:3]
    assert winner["account"]["positions"] == {"ABC": 10}
    assert winner["account"]["previous_fills"][0]["price"] == 100

    market.now = "2026-11-30T21:00:00Z"
    final = market.advance(4)
    assert final["status"] == "complete"
    assert final["pending_execution"] is None
    assert final["metrics"]["original"]["final_equity"] == 1000
    assert final["metrics"]["winner"]["final_equity"] == 1210
    assert final["metrics"]["winner"]["sessions"] == 2
    assert market.advance(4) == final
    assert len(market.called) == 4
    assert len(list(tmp_path.glob("orders-*.json"))) == 2
    assert len(list(tmp_path.glob("settled-*.json"))) == 2

    market.now = "2026-12-01T21:00:00Z"
    for size in (
        2,
        3,
        5,
    ):  # Stale snapshots and past-horizon feeds must not regress results.
        with pytest.raises(ValueError):
            market.advance(size)
    assert json.loads((tmp_path / "summary.json").read_bytes()) == final


@pytest.mark.parametrize("instant", ["2026-11-25T20:59:59Z", "2026-11-27T14:30:00Z"])
def test_first_decision_rejects_unfinished_close_or_late_order(
    market, tmp_path, instant
):
    market.now = instant
    with pytest.raises(ValueError):
        market.advance(2)
    assert not market.called
    assert not list(tmp_path.glob("orders-*.json"))


def test_pair_missing_deadline_during_solver_is_not_committed(market, tmp_path):
    market.now = "2026-11-27T14:29:59Z"

    def slow_pair(tree, observation):
        result = market.decide(tree, observation)
        if tree == "winner":
            market.now = "2026-11-27T14:30:00Z"
        return result

    with pytest.raises(ValueError):
        market.advance(2, policy=slow_pair)
    assert not list(tmp_path.glob("orders-*.json"))
    assert market.advance(2)["status"] == "missed_decision"
    assert len(market.called) == 2


def test_missed_pair_preserves_last_settlement_and_never_backfills(market, tmp_path):
    market.advance(2)
    market.now = "2026-11-30T21:00:00Z"
    missed = market.advance(4)
    assert missed["status"] == "missed_decision"
    assert missed["metrics"]["winner"]["sessions"] == 1
    assert missed["metrics"]["winner"]["final_equity"] == 1100
    assert not (tmp_path / "orders-2026-11-27.json").exists()
    assert not (tmp_path / "settled-2026-11-30.json").exists()
    assert market.advance(4) == missed
    assert len(market.called) == 2


def test_same_winning_tree_only_runs_once(market):
    market.selection["selected"] = "original"
    market.advance(2)
    market.now = "2026-11-27T18:00:00Z"
    market.advance(3)
    market.now = "2026-11-30T21:00:00Z"
    final = market.advance(4)
    assert final["status"] == "complete"
    assert set(final["metrics"]) == {"original"}
    assert len(market.called) == 2


def test_reject_missing_session_unexpected_holiday_and_stale_data(market):
    market.now = "2026-11-30T21:00:00Z"
    # The decision window would be open for the final bar in both altered feeds.
    market.days[2]["date"] = "2026-11-26"
    with pytest.raises(ValueError):
        market.advance(4)
    del market.days[2]
    with pytest.raises(ValueError):
        market.advance(3)
    with pytest.raises(ValueError):
        market.advance(1)
    assert not market.called


@pytest.mark.parametrize("change", ["input", "winner", "provider", "release"])
def test_first_commit_pins_campaign_and_warmup(market, change):
    market.advance(2)
    provider = "yahoo"
    if change == "winner":
        market.selection["selected"] = "new-tree"
    elif change == "input":
        market.days[0]["bars"]["ABC"]["volume"] += 1
    elif change == "provider":
        provider = "kaggle"
    else:
        market.release.digest = "other-release"
    with pytest.raises((ValueError, RunValidationError)):
        market.advance(2, provider)
    assert len(market.called) == 2


def test_settled_prices_and_order_time_are_rechecked(market, tmp_path):
    market.advance(2)
    market.now = "2026-11-27T18:00:00Z"
    market.advance(3)
    market.days[2]["bars"]["ABC"]["volume"] += 1
    with pytest.raises((ValueError, RunValidationError)):
        market.advance(3)
    market.days[2]["bars"]["ABC"]["volume"] -= 1
    path = tmp_path / "orders-2026-11-27.json"
    receipt = json.loads(path.read_bytes())
    del receipt["receipt_digest"]
    receipt["recorded_at"] = "2026-11-30T14:30:00+00:00"
    receipt["receipt_digest"] = canonical_digest(receipt)
    path.write_text(json.dumps(receipt))
    with pytest.raises((ValueError, RunValidationError)):
        market.advance(3)
    assert len(market.called) == 4


def test_pending_order_cannot_be_changed_before_settlement(market, tmp_path):
    market.advance(2)
    path = tmp_path / "orders-2026-11-25.json"
    receipt = json.loads(path.read_bytes())
    receipt["orders"]["winner"]["decision"].update(
        target_weights={"ABC": 0.5}, cash_weight=0.5
    )
    path.write_text(json.dumps(receipt))
    market.now = "2026-11-27T18:00:00Z"
    with pytest.raises(ValueError, match="digest mismatch"):
        market.advance(3)
    assert not (tmp_path / "settled-2026-11-27.json").exists()
    assert len(market.called) == 2


def test_paper_feed_must_cover_release_lookback_and_match_universe(market):
    market.release.days = market.days[:3]
    with pytest.raises(ValueError, match="stale"):
        market.advance(2)
    market.release.days = [_day("2026-11-25", 12, 13)]
    market.release.days[0]["bars"]["XYZ"] = market.release.days[0]["bars"].pop("ABC")
    with pytest.raises(ValueError, match="universe"):
        market.advance(2)
    assert not market.called


def test_advance_checks_source_before_opening_the_run(tmp_path, monkeypatch):
    prices = tmp_path / "prices.csv"
    prices.write_bytes(b"edited")
    metadata = tmp_path / "prices.csv.json"
    monkeypatch.setattr(paper, "winner", lambda _: pytest.fail("unexpected run access"))
    metadata.write_text(json.dumps({"sha256": "wrong", "source": {"kind": "yahoo"}}))
    with pytest.raises(ValueError, match="manifest"):
        paper.advance(tmp_path, prices)
    metadata.write_text(
        json.dumps(
            {
                "sha256": paper.digest(prices.read_bytes()).removeprefix("sha256:"),
                "source": {"kind": "ai-trader-v1"},
            }
        )
    )
    with pytest.raises(ValueError, match="daily feed"):
        paper.advance(tmp_path, prices)
