"""Deterministic settlement, time boundaries and scoring without a model."""

import json
import math

import pytest
from rsi_arena.benchmarks.trading import engine

FREE = {"initial_cash": 1000, "fee_bps": 0, "slippage_bps": 0}
CASH = {"target_weights": {}, "cash_weight": 1, "reason": "Stay in cash"}
AA = {"target_weights": {"AA": 1}, "cash_weight": 0, "reason": "Test rebalance"}


def _day(date, **prices):
    return {
        "date": date,
        "bars": {
            symbol: {
                "open": opening,
                "low": min(opening, close),
                "high": max(opening, close),
                "close": close,
                "volume": 100,
            }
            for symbol, (opening, close) in prices.items()
        },
    }


def _reload(item):
    return json.loads(json.dumps(item, sort_keys=True, allow_nan=False))


def test_history_is_public_only_and_independent_of_host_state():
    day = _day("2025-01-02", AA=(50, 60))
    day["future"] = 99
    day["bars"]["AA"]["label"] = 99
    visible = engine.observation([day], None, {**FREE, "private": 99})
    assert visible["history"] == [_day("2025-01-02", AA=(50, 60))]
    assert visible["rules"] == FREE
    assert visible["account"]["cash"] == 1000
    assert visible["as_of"] == "2025-01-02"
    later = _day("2025-01-03", AA=(100, 110))
    state = engine.step(None, AA, later, FREE)
    view = engine.observation([day, later], state, FREE)
    assert view["account"]["positions"]["AA"] == 10
    assert view["account"]["previous_fills"][0]["price"] == 100
    view["account"]["positions"].clear()
    view["account"]["previous_fills"][0].clear()
    view["history"][0]["bars"]["AA"].clear()
    assert state["positions"] == {"AA": 10}
    assert state["ledger"][0]["fills"][0]["price"] == 100
    assert day["bars"]["AA"]["close"] == 60


def test_only_open_sets_shares_and_close_marks_equity():
    up = engine.step(None, AA, _day("2025-01-03", AA=(100, 110)), FREE)
    down = engine.step(None, AA, _day("2025-01-03", AA=(100, 80)), FREE)
    assert up["ledger"][0]["fills"] == down["ledger"][0]["fills"]
    assert (up["equity"], down["equity"]) == (1100, 800)
    # The existing position carries the overnight move before selling.
    settled = engine.step(up, CASH, _day("2025-01-06", AA=(90, 150)), FREE)
    assert not settled["positions"]
    assert settled["cash"] == 900
    assert settled["ledger"][-1]["fills"][0]["side"] == "sell"
    result = engine.metrics(settled, FREE)
    assert result["max_drawdown_pct"] == pytest.approx(100 * (1 - 900 / 1100))
    assert result["return_pct"] == pytest.approx(-10)
    assert result["turnover_pct"] == 190
    assert result["benchmark_return_pct"] == 50
    assert result["sessions"] == 2
    assert 0 < result["score"] < 0.5


def test_equal_weight_buys_once_and_cash_never_trades():
    first = _day("2025-01-02", AA=(50, 75), BB=(100, 100))
    last = _day("2025-01-03", AA=(75, 10), BB=(100, 120))
    state = engine.step(None, CASH, first, FREE)
    state = engine.step(state, CASH, last, FREE)
    assert state["benchmark"]["positions"] == {"AA": 10, "BB": 5}
    assert not state["ledger"][1]["benchmark_fills"]
    result = engine.metrics(state, FREE)
    assert result["filled_orders"] == result["turnover_pct"] == 0
    assert result["return_pct"] == result["cash_return_pct"] == 0
    assert result["excess_return_pct"] == pytest.approx(30)
    assert result["score"] == pytest.approx(0.5 + math.atan(30) / math.pi)


def test_fee_and_slippage_on_both_sides_and_no_phantom_orders():
    costs = {"initial_cash": 1010, "fee_bps": 30, "slippage_bps": 70}
    state = engine.step(None, AA, _day("2025-01-02", AA=(100, 100)), costs)
    assert state["cash"] == pytest.approx(0)
    assert state["positions"]["AA"] == pytest.approx(10)
    first = state["ledger"][0]
    assert first["fills"] == first["benchmark_fills"]
    assert first["fills"][0]["fee"] == pytest.approx(3)
    assert first["fills"][0]["slippage"] == pytest.approx(7)
    state = engine.step(state, AA, _day("2025-01-03", AA=(100, 100)), costs)
    assert not state["ledger"][-1]["fills"]
    assert engine.metrics(state, costs)["score"] == 0.5
    state = engine.step(state, CASH, _day("2025-01-06", AA=(100, 100)), costs)
    assert state["cash"] == pytest.approx(990)
    assert engine.metrics(state, costs)["total_cost"] == pytest.approx(20)


def test_rotation_is_self_financing_after_json_restart():
    rules = {"fee_bps": 2, "slippage_bps": 4}
    first = _day("2025-01-02", AA=(30, 40), BB=(80, 70))
    second = _day("2025-01-03", AA=(41, 10), BB=(60, 70))
    state = engine.step(None, AA, first, rules)
    previous = _reload(state)
    decision = {**AA, "target_weights": {"BB": 0.75}, "cash_weight": 0.25}
    rotated = engine.step(state, decision, second, rules)
    assert state == previous
    assert rotated == engine.step(previous, decision, second, rules) == _reload(rotated)
    assert set(rotated["positions"]) == {"BB"}
    before = previous["cash"] + previous["positions"]["AA"] * 41
    after = rotated["cash"] + rotated["positions"]["BB"] * 60
    fills = rotated["ledger"][-1]["fills"]
    assert after + sum(f["fee"] + f["slippage"] for f in fills) == pytest.approx(before)
    assert rotated["cash"] / after == pytest.approx(0.25)
    assert rotated["equity"] == pytest.approx(after + 10 * rotated["positions"]["BB"])


@pytest.mark.parametrize(
    "decision",
    [
        None,
        {},
        {**AA, "cash_weight": 0.1},
        {**AA, "target_weights": {"AA": -1, "BB": 2}},
        {**AA, "target_weights": {"CC": 1}},
        {**AA, "target_weights": {"AA": True}},
        {**AA, "target_weights": {"AA": float("inf")}},
        {**AA, "cash_weight": float("nan")},
        {**AA, "cash_weight": 10**1000},
        {**AA, "cash_weight": "0"},
        {**AA, "score": 1},
        {**AA, "action": "place_order"},
        {**AA, "reason": "   "},
        {**AA, "reason": "x" * 2001},
    ],
)
def test_invalid_decisions(decision):
    with pytest.raises(engine.InvalidDecision):
        engine.validate_decision(decision, ["AA", "BB"])


@pytest.mark.parametrize("total", [0.9999, 0.999999, 1.0001, 0.999, 1.001])
def test_rounding_normalizes_cash_and_stocks_proportionally(total):
    order = {**AA, "target_weights": {"AA": total - 0.5}, "cash_weight": 0.5}
    state = engine.step(None, order, _day("2025-01-03", AA=(100, 100)), FREE)
    row = state["ledger"][0]
    assert row["normalized"] and row["submitted_weight_sum"] == pytest.approx(total)
    assert row["decision"]["cash_weight"] == pytest.approx(0.5 / total)
    assert row["decision"]["target_weights"]["AA"] == pytest.approx(
        (total - 0.5) / total
    )
    assert order["cash_weight"] == 0.5
    assert state["cash"] == pytest.approx(500 / total)
    assert state["equity"] == pytest.approx(1000)
    assert engine.metrics(state, FREE)["normalized_decisions"] == 1


def test_rejected_order_holds_shares_through_gap_without_cost_and_can_resume():
    rules = {"initial_cash": 1000, "fee_bps": 1, "slippage_bps": 5}
    first = engine.step(None, AA, _day("2025-01-02", AA=(100, 100)), rules)
    invalid = {**AA, "cash_weight": 0.1}
    held = engine.step(first, invalid, _day("2025-01-03", AA=(120, 130)), rules)
    assert held["positions"] == first["positions"] and held["cash"] == first["cash"]
    assert held["equity"] == pytest.approx(
        first["positions"]["AA"] * 130 + first["cash"]
    )
    row = held["ledger"][-1]
    assert row["skip_reason"] and row["decision"] is None
    assert row["fills"] == [] and row["benchmark_fills"] == []
    assert (
        engine.metrics(held, rules)["total_cost"]
        == engine.metrics(first, rules)["total_cost"]
    )
    final = engine.step(held, CASH, _day("2025-01-06", AA=(130, 140)), rules)
    assert final["ledger"][-1]["fills"][0]["side"] == "sell"
    result = engine.metrics(final, rules)
    assert result["sessions"] == 3 and result["skipped_decisions"] == 1
    assert result["score"] > 0 and result["return_pct"] > 0


def test_stale_prices_and_changed_universe_or_rules_are_errors():
    day = _day("2025-01-02", AA=(100, 100))
    later = _day("2025-01-03", AA=(100, 100))
    state = engine.step(None, {**AA, "action": "finish"}, day, FREE)
    with pytest.raises(ValueError):
        engine.step(state, AA, day, FREE)
    with pytest.raises(ValueError):
        engine.step(state, AA, _day("2025-01-03", BB=(1, 1)), FREE)
    with pytest.raises(ValueError):
        engine.step(state, AA, later, {**FREE, "fee_bps": 1})
    with pytest.raises(ValueError):
        engine.observation([later], state, FREE)
    with pytest.raises(ValueError):
        engine.observation([later, day], state, FREE)
    with pytest.raises(ValueError):
        engine.metrics(state, {})
    with pytest.raises(ValueError):
        engine.step(None, AA, _day("2025-01-02", AA=(0, 100)), FREE)
    with pytest.raises(ValueError):
        engine.validate_rules({"fee_bps": 10_000})
