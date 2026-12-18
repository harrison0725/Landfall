"""How far inland NHC's worst-case surge maps reach (landfall/hazards.py SURGE_INLAND_MI).

Samples up to 3,000 wet cells of each one-degree square of the Category 5 maximum-of-maximums
depth data (landfall/history/surge/cat5.npz, from NHC's Storm Surge Risk Maps) and measures each
one's distance to the Gulf or Atlantic coast (hazards.coast_miles, Natural Earth coastline).
Prints the median, 99th and 99.9th percentile and the farthest. Bays and sounds that the coastline
leaves out (Pontchartrain, Albemarle, Chesapeake) make some wet cells look far inland.

Run: PYTHONPATH=. python scripts/surge_reach.py   (about 5 minutes)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from landfall import hazards

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    z = np.load(ROOT / "landfall" / "history" / "surge" / "cat5.npz")
    res = float(z["res"][0])
    rng = np.random.default_rng(0)
    far = []
    for k in z.files:
        if k == "res":
            continue
        x, y = map(int, k[1:].split("_"))
        a = z[k]
        rr, cc = np.nonzero((a > 0) & (a < 99))
        for i in rng.choice(rr.size, min(rr.size, 3000), replace=False) if rr.size else []:
            far.append(hazards.coast_miles(round(x + (cc[i] + .5) * res, 2), round(y + 1 - (rr[i] + .5) * res, 2)))
    far = np.array(far)
    p50, p99, p999 = np.percentile(far, [50, 99, 99.9])
    print(f"{far.size} wet Category 5 cells: miles from the coast median {p50:.1f}, 99th {p99:.1f}, 99.9th {p999:.1f}, farthest {far.max():.1f}")


if __name__ == "__main__":
    main()
