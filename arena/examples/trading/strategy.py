"""Offline smoke policy. The optimizer changes only these two parameters."""

MODE = "equal"
DAYS = 5


def decide(observation):
    symbols = observation["symbols"]
    bars = observation["history"]
    if MODE == "equal":
        chosen = symbols
    else:
        past = bars[-min(DAYS, len(bars))]["bars"]
        now = bars[-1]["bars"]
        chosen = sorted(
            symbols,
            key=lambda s: now[s]["close"] / past[s]["close"],
            reverse=MODE == "momentum",
        )[: max(1, len(symbols) // 2)]
    return {
        "target_weights": {s: 1 / len(chosen) for s in chosen},
        "cash_weight": 0,
        "reason": f"{MODE} allocation using {min(DAYS, len(bars))} visible closes",
    }
