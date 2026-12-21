"""Offline optimizer fixture. Compare two directions, then vary the lookback."""

import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import mean

policy = Path("strategy.py")
original = policy.read_text()


def measure(mode, days):
    source = re.sub(r"^MODE = .*", f'MODE = "{mode}"', original, flags=re.MULTILINE)
    source = re.sub(r"^DAYS = .*", f"DAYS = {days}", source, flags=re.MULTILINE)
    policy.write_text(source)
    values = []
    for task in sys.argv[1:]:
        receipt = json.loads(
            subprocess.check_output(
                [
                    "rsi-arena",
                    "run",
                    "trading",
                    task,
                    "--request-key",
                    f"{mode}-{days}-{task}",
                    "--json",
                ]
            )
        )
        if receipt["result"]["score"] is None:
            raise RuntimeError(receipt["result"].get("reason"))
        values.append(receipt["result"]["score"])
    score = mean(values)
    print(json.dumps({"mode": mode, "days": days, "development": score}), flush=True)
    return score, mode, source


options = [measure(mode, 5) for mode in ("equal", "momentum", "reversal")]
direction = max(options[1:], key=lambda row: row[0])[1]
options.append(measure(direction, 15))
policy.write_text(max(options, key=lambda row: row[0])[2])
subprocess.run(["rsi-arena", "finish", "--json"], check=True)
