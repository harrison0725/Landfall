"""River floods follow the slope (goal 3, Dec 14-20 2026).

Section 13 found that a one-point flood (the ground at the click plus a depth, carried flat)
is within 2 ft only near the click on the Guadalupe River in July 2025, and typically off by
6.5 to 8 ft from half a mile out, because the water slopes about 17 ft a mile. Here the
simulator finds the river through the click on lidar and slopes the water along it
(landfall/river.py).

Test: every USGS high-water mark on the Guadalupe (STN event 357, as in section 13) is used in
turn as the click, with its own measured depth; every other mark within 2 miles is predicted
(water above its lidar ground) and compared with its measured height above ground. Success
(from the plan): typical miss (median absolute error) under 3 ft within 2 miles.

The lidar for the whole reach is fetched once (four 30 m tiles) and the river found on it; the
website does the same on a smaller map around the click.
Writes eval/research/river_slope.json and river_slope.csv.

Run: python scripts/research_river_slope.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from landfall import drainage, river, simulate  # noqa: E402

OUT = ROOT / "eval" / "research"
BANDS = ((0, 0.25), (0.25, 0.5), (0.5, 1), (1, 2), (0, 2))


def reach_map(M: pd.DataFrame) -> drainage.Basin:
    w, s, e, n = M.lon.min() - 0.02, M.lat.min() - 0.02, M.lon.max() + 0.02, M.lat.max() + 0.02
    xs = np.linspace(w, e, 5)
    tiles = [simulate.basin_dem((xs[i], s, xs[i + 1], n)) for i in range(4)]
    if any(t is None for t in tiles):
        raise RuntimeError("USGS elevation service didn't answer")
    z = np.concatenate([t["z"] for t in tiles], axis=1)
    cell = float(np.mean([t["cell_m"] for t in tiles]))
    return drainage.Basin(z, (w, s, e, n), cell)


def main() -> None:
    M = pd.read_csv(OUT / "sim_flood.csv").drop_duplicates("id")[["id", "lon", "lat", "elev_ft", "above_ground_ft", "quality", "ground_3dep"]]
    M = M.reset_index(drop=True)
    B = reach_map(M)
    k = np.cos(np.radians(M.lat.mean()))
    x, y = (M.lon * k * 69.17).to_numpy(), (M.lat * 69.17).to_numpy()
    D = np.hypot(x[:, None] - x, y[:, None] - y)
    g, hw = M.ground_3dep.to_numpy(), M.above_ground_ft.to_numpy()
    surf = g + hw
    rows, slopes, found = [], [], 0
    for i in range(len(M)):
        near = np.nonzero((D[i] <= 2) & (np.arange(len(M)) != i))[0]
        st = river.stem(B, float(M.lon[i]), float(M.lat[i]))
        rise = river.rise_ft(st, B, M.lon.to_numpy()[near], M.lat.to_numpy()[near]) if st else np.zeros(len(near))
        if st:
            found += 1
            slopes.append(-st["slope_ft_per_m"] * 1609)
        for j, r in zip(near, rise):
            rows.append({"click": int(M.id[i]), "mark": int(M.id[j]), "miles": round(float(D[i, j]), 3), "measured_ft": hw[j],
                         "flat_ft": round(max(0.0, surf[i] - g[j]), 2), "sloped_ft": round(max(0.0, surf[i] + r - g[j]), 2)})
    R = pd.DataFrame(rows)
    out = {"marks": len(M), "clicks_where_a_river_was_found": found,
           "river_slope_ft_per_mile_median": round(float(np.median(slopes)), 1) if slopes else None,
           "marks_own_water_slope_ft_per_mile": round(float(-np.polyfit(x, M.elev_ft, 1)[0]), 1),
           "lidar_ground_vs_survey_ground_median_miss_ft": round(float(np.median(np.abs(g - (M.elev_ft - hw)))), 2)}
    for name in ("flat", "sloped"):
        e = R[f"{name}_ft"] - R["measured_ft"]
        out[name] = {f"{lo}-{hi} mi": {"pairs": int(((R.miles > lo) & (R.miles <= hi)).sum()),
                                       "typical_miss_ft": round(float(e[(R.miles > lo) & (R.miles <= hi)].abs().median()), 1),
                                       "median_error_ft": round(float(e[(R.miles > lo) & (R.miles <= hi)].median()), 1),
                                       "within_2ft": round(float((e[(R.miles > lo) & (R.miles <= hi)].abs() <= 2).mean()), 2)}
                     for lo, hi in BANDS}
    R.to_csv(OUT / "river_slope.csv", index=False)
    (OUT / "river_slope.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
