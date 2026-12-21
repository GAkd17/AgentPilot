"""Paired binary evidence for the deterministic project adapter only."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from math import comb

from agentpilot.domain.common import require_text

SIGN_LEVEL = 0.05


def sign_probability(wins, losses, *, two_sided=False):
    n = wins + losses
    tail = min(wins, losses) if two_sided else losses
    mass = sum(comb(n, i) for i in range(tail + 1))
    return min(1.0, (2 if two_sided else 1) * mass / (1 << n))


def paired_signs(changes, *, two_sided):
    """One sign per declared family. Exact under independent symmetric null signs.

    Templates from the same family do not multiply support. Distinct labels
    cannot guarantee independent sampling, especially during adaptive search.
    """
    families = Counter()
    for name, delta in changes:
        family = " ".join(require_text(name, "family").casefold().split())
        families[family] += delta
    wins = sum(net > 0 for net in families.values())
    losses = sum(net < 0 for net in families.values())
    return {
        "families": len(families),
        "wins": wins,
        "losses": losses,
        "two_sided": two_sided,
        "p": sign_probability(wins, losses, two_sided=two_sided),
        "level": SIGN_LEVEL,
    }


def screen_feedback(outcome, control, challenger):
    """Preserve admission and measured deltas. Withhold an unresolved reward."""
    if (
        outcome.constraints_pass is not True
        or outcome.signed_effectiveness_statistic is None
    ):
        return outcome
    if control.keys() != challenger.keys():
        raise ValueError("paired measurements differ")
    signs = paired_signs(
        (
            (row["dimension"], challenger[key]["passed"] - row["passed"])
            for key, row in control.items()
        ),
        two_sided=True,
    )
    positive = signs["wins"] > signs["losses"] and outcome.primary_delta_lower > 0
    negative = signs["wins"] < signs["losses"] and outcome.primary_delta_mean < 0
    resolved = signs["p"] <= SIGN_LEVEL and (positive or negative)
    return replace(
        outcome,
        estimator_identity={
            **outcome.estimator_identity,
            "feedback": {**signs, "resolved": resolved},
        },
        signed_effectiveness_statistic=outcome.signed_effectiveness_statistic
        if resolved
        else None,
    )
