"""Measure a price control, both headline tilts and a shorter query window."""

import json
import subprocess
import sys
from pathlib import Path
from statistics import fmean

policy = Path("strategy.py")
seed = policy.read_text()


def evaluate(direction, days):
    code = seed.replace("DIRECTION = 0", f"DIRECTION = {direction}").replace(
        "DAYS = 7", f"DAYS = {days}"
    )
    policy.write_text(code)
    scores = []
    for task in sys.argv[1:]:
        receipt = json.loads(
            subprocess.check_output(
                [
                    "rsi-arena",
                    "run",
                    "trading",
                    task,
                    "--request-key",
                    f"news-{direction}-{days}-{task}",
                    "--json",
                ]
            )
        )
        result = receipt["result"]
        if not result.get("metrics"):
            raise RuntimeError(result.get("reason", "Incomplete trading trial"))
        scores.append(result["score"])
    score = fmean(scores)
    print(
        json.dumps(
            {
                "direction": direction,
                "days": days,
                "development": score,
                "version": receipt["candidate_version"],
            }
        ),
        flush=True,
    )
    return score, direction, code


variants = [evaluate(direction, 7) for direction in (0, 1, -1)]
best_direction = max(variants[1:], key=lambda row: row[0])[1]
variants.append(evaluate(best_direction, 3))
policy.write_text(max(variants, key=lambda row: row[0])[2])
subprocess.run(["rsi-arena", "finish", "--json"], check=True)
