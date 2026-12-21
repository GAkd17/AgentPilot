"""Offline benchmark fixture using a simple headline heuristic."""

import re

from news_tools import search_news

DIRECTION = 0
DAYS = 7
POSITIVE = {
    "beat",
    "beats",
    "growth",
    "gain",
    "gains",
    "rises",
    "upgrade",
    "upgrades",
    "record",
    "raises",
    "profit",
}
NEGATIVE = {
    "miss",
    "misses",
    "cut",
    "cuts",
    "loss",
    "losses",
    "falls",
    "downgrade",
    "downgrades",
    "slump",
    "warning",
}


def decide(observation):
    symbols = observation["symbols"]
    scores = {}
    evidence = []
    if DIRECTION:
        for ticker in symbols:
            items = search_news(tickers=[ticker], days=DAYS, top_k=12)
            score = 0
            for item in items:
                words = set(re.findall("[a-z]+", item["title"].lower()))
                delta = len(words & POSITIVE) - len(words & NEGATIVE)
                if delta:
                    score += delta
                    evidence.append(item["id"])
            scores[ticker] = DIRECTION * score / max(1, len(items))
    # Identical baseline portfolio in the absence of news signals.
    weights = {s: max(0.5, min(1.5, 1 + scores.get(s, 0))) for s in symbols}
    total = sum(weights.values())
    reason = "Daily equal weights"
    if DIRECTION:
        ids = list(dict.fromkeys(evidence))[:5]
        reason = f"Headline tilt {DIRECTION}, {DAYS} days. Sample evidence {ids}"
    return {
        "target_weights": {s: w / total for s, w in weights.items()},
        "cash_weight": 0,
        "reason": reason,
    }
