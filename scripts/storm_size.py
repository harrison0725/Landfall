"""How big hurricanes are at US landfall, for "Make a disaster"'s storm sizes (landfall/simulate.py SIZE).

From the NHC best tracks already in landfall/history/hurricane_tracks.json (HURDAT2, 1950 on): every
landfall fix at hurricane strength (64 kt or more) on the US Gulf or East coast that has a radius of
maximum wind. HURDAT2 carries that radius from 2021 on, and NHC added it for earlier US hurricanes in
February 2024. Each radius is divided by Willoughby and Rahn (2004)'s usual radius for the storm's
wind and latitude (climate.rmw_nm), and by the median of those ratios, so "average" stays Willoughby
and Rahn's radius and "small"/"large" are the 10th and 90th percentiles around it.

Run: PYTHONPATH=. python scripts/storm_size.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from forward_speed import us_mainland
from landfall import climate

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    d = json.loads((ROOT / "landfall" / "history" / "hurricane_tracks.json").read_text())
    r = []
    for s in d["storms"]:
        for i in s["landfall"]:
            rm = s["rmw"][i]
            if rm and rm > 0 and s["kt"][i] >= 64 and us_mainland(s["lat"][i], s["lon"][i]):
                r.append(rm / climate.rmw_nm(s["kt"][i], s["lat"][i]))
    r = np.array(r)
    p10, p50, p90 = np.percentile(r, [10, 50, 90])
    print(f"{r.size} US hurricane landfalls with a radius of maximum wind: best track / Willoughby-Rahn "
          f"10th {p10:.2f}, median {p50:.2f}, 90th {p90:.2f}; small {p10 / p50:.2f}x, large {p90 / p50:.2f}x the median")


if __name__ == "__main__":
    main()
