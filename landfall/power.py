"""Power outages after a hurricane: the share of homes that lose power and how long they wait.

Fit on Oak Ridge National Laboratory's EAGLE-I county outage archive for eleven Florida hurricanes, 2016-2024
(scripts/research_power.py -> history/power.json, eval/research/power.md), against the county's gust from Landfall's
storm model:
  share out = 1 / (1 + exp(-(a + b x gust)))       most customers out at once / customers
  hours out = exp(c + d x gust)                    customer-hours without power / most customers out at once
Florida's grid only: other places harden and restore their lines differently.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

HISTORY = Path(__file__).resolve().parent / "history"


@lru_cache(maxsize=1)
def fit() -> dict:
    return json.loads((HISTORY / "power.json").read_text())


def share_out(gust: float) -> float:
    f = fit()
    return 1 / (1 + math.exp(-(f["share_a"] + f["share_b"] * gust)))


def hours_out(gust: float) -> float:
    f = fit()
    return math.exp(f["hours_c"] + f["hours_d"] * gust)


def square(households: float, gusts: dict[str, float], state: str | None) -> dict | None:
    """Homes losing power for each hurricane category the square's menu offers (gusts: category id -> gust here, mph)."""
    if households <= 0 or not gusts:
        return None
    by = {cid: {"gust": round(g), "share": round(share_out(g), 3), "homes": round(households * share_out(g)),
                "hours": round(hours_out(g))} for cid, g in gusts.items()}
    f = fit()
    return {"households": round(households), "by_category": by, "florida": state == "FL", "source": f["source"], "checked": f["checked"]}
