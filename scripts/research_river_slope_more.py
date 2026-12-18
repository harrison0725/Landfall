"""The river slope rule on rivers it was not chosen on (goal 3, Dec 21-27 2026).

Section 16 chose the one-point flood's sloped water (landfall/river.py) on the Guadalupe's own
high-water marks, so its 3.0 ft typical miss within 2 miles is optimistic. Here the same test
runs on other rivers, using exactly what the website runs for a one-point flood
(simulate.river_slope on a map around the click).

Rivers, picked by how many usable USGS high-water marks they have (NAVD88 heights, quality
"poor" or better, a height above ground), before any were run:
  * Amite River, Louisiana, August 2016 (STN event 129): the most marks of any river flood
    besides the Guadalupe, and flat country, unlike the Guadalupe. This is the test.
  * Greenbrier River, West Virginia, June 2016 (event 125): steep, like the Guadalupe.
  * Saluda River, South and North Carolina, Helene September 2024 (event 346).

Each mark in turn is the click, with its own measured depth; every other mark within 2 miles
is predicted (water above its lidar ground) and compared with its measured height above
ground. Bar, set before running: typical miss (median absolute error) under 3.5 ft within
2 miles on the Amite. The other two are reported the same way.

Writes eval/research/river_slope_more.json and river_slope_more.csv.

  PYTHONPATH=. python scripts/research_river_slope_more.py
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import simulate  # noqa: E402

OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
UA = {"User-Agent": "landfall-research (river slope)"}
RIVERS = {"Amite River, LA, Aug 2016": (129, {"amite", "amite river"}),
          "Greenbrier River, WV, Jun 2016": (125, {"greenbrier", "greenbrier river"}),
          "Saluda River, SC/NC, Helene 2024": (346, {"saluda river"})}
TEST = "Amite River, LA, Aug 2016"
BAR_FT = 3.5
BANDS = ((0, 0.25), (0.25, 0.5), (0.5, 1), (1, 2), (0, 2))


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def marks(event: int, names: set[str]) -> pd.DataFrame:
    p = RAW / f"stn_hwm_{event}.json"
    if not p.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        p.write_text(requests.get(f"https://api.waterdata.usgs.gov/stnservices/hwms/?event={event}", headers=UA, timeout=180).text)
    h = json.loads(p.read_text())
    rows = [{"id": x["id"], "lon": float(x["longitude_dd"]), "lat": float(x["latitude_dd"]), "elev_ft": _f(x["elev_ft"]),
             "above_ground_ft": _f(x["height_above_ground"]), "quality": x["hwm_quality"]}
            for x in h if (x.get("waterbody") or "").strip().lower() in names and _f(x.get("height_above_ground")) is not None
            and x.get("vdatum") == 2 and (x.get("hwm_quality") or 9) <= 4 and _f(x.get("elev_ft")) is not None]
    M = pd.DataFrame(rows).drop_duplicates("id").sort_values("lon").reset_index(drop=True)
    for attempt in range(5):  # the lidar point service sometimes answers with an error page
        try:
            M["ground_3dep"] = simulate.ground_ft(list(zip(M.lon, M.lat)))
            break
        except ValueError:
            if attempt == 4:
                raise
            time.sleep(20)
    return M[M.ground_3dep.notna()].reset_index(drop=True)


def one_river(name: str, event: int, names: set[str]) -> tuple[pd.DataFrame, dict]:
    M = marks(event, names)
    k = np.cos(np.radians(M.lat.mean()))
    x, y = (M.lon * k * 69.17).to_numpy(), (M.lat * 69.17).to_numpy()
    D = np.hypot(x[:, None] - x, y[:, None] - y)
    g, hw = M.ground_3dep.to_numpy(), M.above_ground_ft.to_numpy()
    surf = g + hw

    def click(i: int):
        near = np.nonzero((D[i] <= 2) & (np.arange(len(M)) != i))[0]
        if not len(near):
            return i, near, None
        return i, near, simulate.river_slope({"lon": float(M.lon[i]), "lat": float(M.lat[i])}, M.lon.to_numpy()[near], M.lat.to_numpy()[near])

    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(click, range(len(M))))
    rows, slopes, clicks = [], [], 0
    for i, near, rs in got:
        if not len(near):
            continue
        clicks += 1
        rise = rs["rise_ft"] if rs else np.zeros(len(near))
        if rs:
            slopes.append(rs["ft_per_mile"])
        for j, r in zip(near, rise):
            rows.append({"river": name, "click": int(M.id[i]), "mark": int(M.id[j]), "miles": round(float(D[i, j]), 3),
                         "measured_ft": hw[j], "flat_ft": round(max(0.0, surf[i] - g[j]), 2),
                         "sloped_ft": round(max(0.0, surf[i] + r - g[j]), 2), "river_found": rs is not None})
    R = pd.DataFrame(rows)
    out = {"event": event, "marks": len(M), "clicks_with_a_mark_within_2_mi": clicks, "clicks_where_a_river_was_found": len(slopes),
           "river_slope_ft_per_mile_median": round(float(np.median(slopes)), 1) if slopes else None,
           "marks_own_water_slope_ft_per_mile": round(float(abs(np.polyfit(np.hypot(x - x[0], y - y[0]), M.elev_ft, 1)[0])), 1),
           "lidar_ground_vs_survey_ground_median_miss_ft": round(float(np.median(np.abs(g - (M.elev_ft - hw)))), 2)}
    for kind in ("flat", "sloped"):
        e = R[f"{kind}_ft"] - R["measured_ft"]
        out[kind] = {f"{lo}-{hi} mi": {"pairs": int(((R.miles > lo) & (R.miles <= hi)).sum()),
                                       "typical_miss_ft": round(float(e[(R.miles > lo) & (R.miles <= hi)].abs().median()), 1),
                                       "median_error_ft": round(float(e[(R.miles > lo) & (R.miles <= hi)].median()), 1),
                                       "within_2ft": round(float((e[(R.miles > lo) & (R.miles <= hi)].abs() <= 2).mean()), 2)}
                     for lo, hi in BANDS}
    return R, out


def main() -> None:
    res, parts = {"bar": f"typical miss within 2 miles under {BAR_FT} ft on the {TEST}", "rivers": {}}, []
    for name, (event, names) in RIVERS.items():
        R, out = one_river(name, event, names)
        parts.append(R)
        res["rivers"][name] = out
        print(name, json.dumps(out["sloped"]["0-2 mi"]), json.dumps(out["flat"]["0-2 mi"]), flush=True)
    res["test_typical_miss_ft"] = res["rivers"][TEST]["sloped"]["0-2 mi"]["typical_miss_ft"]
    res["passes"] = bool(res["test_typical_miss_ft"] < BAR_FT)
    pd.concat(parts).to_csv(OUT / "river_slope_more.csv", index=False)
    (OUT / "river_slope_more.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
