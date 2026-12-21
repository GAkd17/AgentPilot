"""Host-side daily paper trading. A decision fixes weights before the next open.

At that open, rebalance fractional shares against post-cost equity. Both fees
and slippage are cash debits on absolute open-price notional. Mark at the close
without liquidating. The benchmark buys equal weights at the first such open
and holds. Cash earns no interest and prices are used on their supplied basis.
"""

from __future__ import annotations

import math
from datetime import date
from itertools import pairwise
from sys import float_info

DEFAULT_RULES = {"initial_cash": 100_000.0, "fee_bps": 1.0, "slippage_bps": 5.0}
# Eleven portfolio components rounded to four decimals can drift by up to 0.00055.
WEIGHT_TOLERANCE = 0.001


class InvalidDecision(ValueError):
    """A completed submission violates the public action contract."""


def _number(value):
    return type(value) in (float, int) and -float_info.max <= value <= float_info.max


def validate_rules(rules: dict) -> dict:
    if not isinstance(rules, dict):
        raise TypeError("Expected a trading rules object")
    result = {k: rules.get(k, default) for k, default in DEFAULT_RULES.items()}
    if not all(_number(x) and x >= 0 for x in result.values()):
        raise ValueError("Trading parameters must be finite and nonnegative")
    if (
        result["initial_cash"] <= 0
        or result["fee_bps"] + result["slippage_bps"] >= 10_000
    ):
        raise ValueError("Require positive capital and one-way costs below 100%")
    return result


def validate_decision(decision: dict, symbols) -> dict:
    """Omitted symbols have zero weight. No leverage, shorts or unknown fields."""
    fields = {"action", "target_weights", "cash_weight", "reason"}
    if not isinstance(decision, dict) or set(decision) - fields:
        raise InvalidDecision(
            "Expected a decision object with only the documented fields"
        )
    if decision.get("action", "finish") != "finish":
        raise InvalidDecision("The optional action must be finish")
    reason = decision.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise InvalidDecision("Give a nonblank reason of at most 2000 characters")
    targets = decision.get("target_weights")
    cash = decision.get("cash_weight")
    if not isinstance(targets, dict) or set(targets).difference(symbols):
        raise InvalidDecision("target_weights must map only symbols in the universe")
    weights = [cash, *targets.values()]
    if not all(_number(w) and 0 <= w <= 1 for w in weights):
        raise InvalidDecision("Each weight must be a finite number in [0, 1]")
    total = math.fsum(weights)
    if not 1 - WEIGHT_TOLERANCE <= total <= 1 + WEIGHT_TOLERANCE:
        raise InvalidDecision(f"Total weight {total:g} outside the rounding tolerance")
    return {
        **decision,
        "target_weights": {s: w / total for s, w in targets.items()},
        "cash_weight": cash / total,
    }


def _day(day: dict, symbols: list[str]) -> dict:
    stamp = day["date"]
    if date.fromisoformat(stamp).isoformat() != stamp or set(day["bars"]) != set(
        symbols
    ):
        raise ValueError("Expected ISO trading date and unchanged symbol universe")
    bars = {}
    for symbol in symbols:
        source = day["bars"][symbol]
        bar = {k: source[k] for k in ("open", "high", "low", "close", "volume")}
        if not (
            all(map(_number, bar.values()))
            and bar["volume"] >= 0
            and 0 < bar["low"] <= bar["open"] <= bar["high"]
            and bar["low"] <= bar["close"] <= bar["high"]
        ):
            raise ValueError(f"Invalid OHLCV for {symbol} on {stamp}")
        bars[symbol] = bar
    return {"date": stamp, "bars": bars}


def _book(cash: float) -> dict:
    return {"cash": cash, "equity": cash, "positions": {}}


def observation(history: list[dict], state: dict | None, rules: dict) -> dict:
    """The caller supplies only completed bars through the decision close."""
    rules = validate_rules(rules)
    if not history or not history[-1]["bars"]:
        raise ValueError("Need a nonempty market history")
    symbols = sorted(history[-1]["bars"]) if state is None else state["symbols"]
    days = [_day(day, symbols) for day in history]
    if any(a["date"] >= b["date"] for a, b in pairwise(days)):
        raise ValueError("Market history must be strictly chronological")
    as_of = days[-1]["date"]
    if state is not None and (state["date"] != as_of or state["rules"] != rules):
        raise ValueError(
            "Decision close or trading rules differ from the settled state"
        )
    book = _book(rules["initial_cash"]) if state is None else state
    return {
        "as_of": as_of,
        "symbols": list(symbols),
        "history": days,
        "rules": rules,
        "account": {
            "cash": book["cash"],
            "equity": book["equity"],
            "positions": dict(book["positions"]),
            "previous_fills": (
                [] if state is None else [dict(f) for f in state["ledger"][-1]["fills"]]
            ),
        },
    }


def _rebalance(book, weights, bars, rules):
    if weights is None:
        return {"cash": book["cash"], "positions": dict(book["positions"])}, []
    opening = {s: book["positions"].get(s, 0.0) * b["open"] for s, b in bars.items()}
    gross = book["cash"] + math.fsum(opening.values())
    if not math.isfinite(gross) or gross <= 0:
        raise ValueError("Unrepresentable opening equity")

    # E + cost * sum(abs(target_i * E - existing_i)) is increasing since
    # cost < 1. The lower endpoint gives a self-financing post-cost budget.
    rate = (rules["fee_bps"] + rules["slippage_bps"]) / 10_000
    budget, upper = (gross if rate == 0 else 0.0), gross
    while budget < upper:
        mid = budget + (upper - budget) / 2
        if mid == budget or mid == upper:
            break
        traded = math.fsum(abs(weights[s] * mid - opening[s]) for s in bars)
        if mid + rate * traded <= gross:
            budget = mid
        else:
            upper = mid

    positions, fills = {}, []
    for s, bar in bars.items():
        target = budget * weights[s]
        price = bar["open"]
        # Already at the target within solver precision. Avoid phantom orders.
        if math.isclose(target, opening[s], rel_tol=1e-14):
            if s in book["positions"]:
                positions[s] = book["positions"][s]
            continue
        if target:
            positions[s] = target / price
        delta = target - opening[s]
        amount = abs(delta)
        fills.append(
            {
                "symbol": s,
                "side": "buy" if delta > 0 else "sell",
                "quantity": amount / price,
                "price": price,
                "notional": amount,
                "fee": amount * (rules["fee_bps"] / 10_000),
                "slippage": amount * (rules["slippage_bps"] / 10_000),
            }
        )
    invested = math.fsum(positions[s] * bars[s]["open"] for s in positions)
    costs = math.fsum(f["fee"] + f["slippage"] for f in fills)
    cash = max(0.0, gross - invested - costs) if fills else book["cash"]
    return {"cash": cash, "positions": positions}, fills


def _mark(book, bars):
    equity = book["cash"] + math.fsum(
        qty * bars[s]["close"] for s, qty in book["positions"].items()
    )
    if not math.isfinite(equity) or equity <= 0:
        raise ValueError("Unrepresentable portfolio value")
    book["equity"] = equity


def step(
    state: dict | None,
    decision: dict | None,
    next_day: dict,
    rules: dict,
    *,
    skip_reason: str | None = None,
) -> dict:
    """Settle a day. Rejected orders leave share counts and cash unchanged."""
    rules = validate_rules(rules)
    first = state is None
    symbols = sorted(next_day["bars"]) if first else state["symbols"]
    if not symbols:
        raise ValueError("Empty trading universe")
    applied = None
    weights = None
    submitted_total = None
    if skip_reason is None:
        try:
            applied = validate_decision(decision, symbols)
        except InvalidDecision as exc:
            skip_reason = str(exc)
        else:
            submitted_total = math.fsum(
                [decision["cash_weight"], *decision["target_weights"].values()]
            )
            weights = {s: applied["target_weights"].get(s, 0) for s in symbols}
    day = _day(next_day, symbols)
    bars = day["bars"]
    if first:
        book = benchmark = _book(rules["initial_cash"])
        ledger = []
    else:
        if day["date"] <= state["date"] or state["rules"] != rules:
            raise ValueError("Settlement requires a later date and unchanged rules")
        book, benchmark, ledger = state, state["benchmark"], state["ledger"]
    book, fills = _rebalance(book, weights, bars, rules)
    equal = {s: 1 / len(symbols) for s in symbols} if first else None
    benchmark, benchmark_fills = _rebalance(benchmark, equal, bars, rules)
    _mark(book, bars)
    _mark(benchmark, bars)
    row = {
        "date": day["date"],
        "decision": applied,
        "skip_reason": skip_reason,
        "submitted_weight_sum": submitted_total,
        "normalized": submitted_total is not None and submitted_total != 1.0,
        "fills": fills,
        "cash": book["cash"],
        "equity": book["equity"],
        "benchmark_equity": benchmark["equity"],
        "benchmark_fills": benchmark_fills,
    }
    return {
        **book,
        "symbols": list(symbols),
        "date": day["date"],
        "rules": rules,
        "benchmark": benchmark,
        "ledger": [*ledger, row],
    }


def metrics(state: dict, rules: dict) -> dict:
    """Score the entire marked-to-market path, including days without a trade."""
    rules = validate_rules(rules)
    if state["rules"] != rules:
        raise ValueError("Scoring rules changed")
    initial = peak = rules["initial_cash"]
    drawdown = 0.0
    for row in state["ledger"]:
        peak = max(peak, row["equity"])
        drawdown = max(drawdown, 1.0 - row["equity"] / peak)
    fills = [f for row in state["ledger"] for f in row["fills"]]
    net = 100 * (state["equity"] / initial - 1)
    baseline = 100 * (state["benchmark"]["equity"] / initial - 1)
    excess = net - baseline
    # Preserve the strict score floor even when atan rounds to -pi/2.
    result = {
        "score": max(float_info.epsilon, 0.5 + math.atan(excess) / math.pi),
        "sessions": len(state["ledger"]),
        "normalized_decisions": sum(bool(r.get("normalized")) for r in state["ledger"]),
        "skipped_decisions": sum(
            r.get("skip_reason") is not None for r in state["ledger"]
        ),
        "final_equity": state["equity"],
        "return_pct": net,
        "benchmark_return_pct": baseline,
        "cash_return_pct": 0.0,
        "excess_return_pct": excess,
        "max_drawdown_pct": drawdown * 100,
        "turnover_pct": math.fsum(f["notional"] for f in fills) / initial * 100,
        "total_cost": math.fsum(f["fee"] + f["slippage"] for f in fills),
        "filled_orders": len(fills),
    }
    if not all(map(_number, result.values())):
        raise ValueError("Unrepresentable trading metrics")
    return result
