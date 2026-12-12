"""Check the whole "Make a disaster" simulator against a real storm.

Goal 3 of the December 2026 plan. Every piece of the simulator was checked
on its own (eval/assumption_checks.md, rain and creek checks), but no drawn
storm had been compared with a field survey as a whole. This draws Hurricane
Helene the way a user would (the NHC best track, its top winds, its forward
speed, a large storm), runs it over the one-mile squares that hold the
surveyed buildings of Cedar Key and Horseshoe Beach, exactly as the website
does, and compares the result with the engineers' survey (DesignSafe
PRJ-6245): how many buildings were damaged, and whether the real count falls
inside the simulator's 90% range.

Each surveyed building is matched to the simulator's nearest building within
30 m (the simulator's buildings come from the national building database,
the survey's from the field, so a few don't line up). Only matched buildings
are compared.

Run: python scripts/sim_helene_check.py   (writes eval/sim_helene_check.json)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import climate, simulate  # noqa: E402

OUT = ROOT / "eval" / "sim_helene_check.json"
MATCH_M = 30
HOURS_BEFORE, HOURS_AFTER = 24, 12  # the part of the track drawn: the Gulf approach and the first half day inland


def helene_path() -> tuple[list[dict], float]:
    s = next(s for s in climate.tracks()["storms"] if s["id"] == "AL092024")
    lf = s["landfall"][0]
    t0 = s["t"][lf]
    keep = [k for k, t in enumerate(s["t"]) if t0 - HOURS_BEFORE <= t <= t0 + HOURS_AFTER]
    path = [{"lon": s["lon"][k], "lat": s["lat"][k], "mph": round(s["kt"][k] * 1.15078)} for k in keep]
    # forward speed over the 12 hours before landfall, as a user would set it
    k0 = min(keep, key=lambda k: abs(s["t"][k] - (t0 - 12)))
    dx = (s["lon"][lf] - s["lon"][k0]) * 69.17 * math.cos(math.radians(s["lat"][lf]))
    dy = (s["lat"][lf] - s["lat"][k0]) * 69.17
    fwd = math.hypot(dx, dy) / max(t0 - s["t"][k0], 1)
    return path, round(fwd, 1)


def main() -> None:
    t = pd.read_csv(ROOT / "eval" / "research" / "buildings.csv", low_memory=False)
    t = t[t["event"] == "Helene 2024"]
    path, fwd = helene_path()
    lat0 = float(t["lat"].mean())
    res = {"what": "Helene drawn in the simulator (NHC best track, forward speed from the track) vs the PRJ-6245 survey; "
                   "'large' is how a user would set Helene, 'average' shows how much the size choice matters",
           "path": path, "forward_mph": fwd, "sizes": {}}
    for size in ("large", "average"):
        res["sizes"][size] = check(t, path, fwd, size, lat0)
    OUT.write_text(json.dumps(res, indent=1, default=float))
    print("wrote", OUT)


def check(t, path, fwd, size, lat0) -> dict:
    towns = {}
    for town, g in t.groupby("town"):
        cells = {}
        for lon, lat in zip(g["lon"], g["lat"]):
            ring = simulate.mile_cell(lon, lat, lat0)
            cells[json.dumps(ring)] = ring
        squares = [{"label": f"{town} {k + 1}", "polygon": r} for k, r in enumerate(cells.values())][: simulate.MAX_SQUARES]
        out = simulate.run({"kind": "hurricane", "path": path, "squares": squares, "forward_mph": fwd, "size": size, "rain": "typical"})
        pts = out["points"]
        px = np.array([p["lon"] for p in pts])
        py = np.array([p["lat"] for p in pts])
        k_lon = 111320 * math.cos(math.radians(lat0))
        matched, used = [], set()
        for r in g.itertuples():
            d = np.hypot((px - r.lon) * k_lon, (py - r.lat) * 111320)
            j = int(np.argmin(d)) if len(d) else -1
            if j >= 0 and d[j] <= MATCH_M and j not in used:
                used.add(j)
                matched.append((r, pts[j]))
        ps = [p["chance_damaged"] for _, p in matched]
        pb = [p["chance_severe"] for _, p in matched]
        found = int(sum(r.obs_damaged for r, _ in matched))
        found_bad = int(sum(r.obs_severe for r, _ in matched))
        rng = simulate.likely_range(ps, out["range_sd_log"])
        rng_b = simulate.likely_range(pb, out["range_sd_log"])
        gust = [p["hit"].get("gust_mph", 0) for _, p in matched]
        water = [p["hit"].get("water_ft", 0) for _, p in matched]
        y = np.array([r.obs_damaged for r, _ in matched], float)
        q = np.array(ps)
        from sklearn.metrics import roc_auc_score

        towns[town] = {
            "surveyed": int(len(g)), "simulator_buildings_in_squares": len(pts), "matched": len(matched),
            "damaged": {"found": found, "predicted": round(sum(ps), 1), "range_90": rng, "inside": bool(rng and rng[0] <= found <= rng[1])},
            "badly_damaged": {"found": found_bad, "predicted": round(sum(pb), 1), "range_90": rng_b, "inside": bool(rng_b and rng_b[0] <= found_bad <= rng_b[1])},
            "ratio_predicted_to_found": round(sum(ps) / max(found, 1), 2),
            "auc": round(float(roc_auc_score(y, q)), 3) if 0 < y.sum() < len(y) else None,
            "simulator_gust_mph_median": float(np.median(gust)) if gust else None,
            "survey_gust_mph_median": round(float(np.median([r.gust_mph for r, _ in matched])), 1) if matched else None,
            "simulator_water_ft_median": float(np.median(water)) if water else None,
            "survey_water_ft_median": round(float(np.nanmedian([r.water_ft for r, _ in matched])), 1) if matched else None,
        }
        print(size, town, json.dumps(towns[town]), flush=True)
    return towns


if __name__ == "__main__":
    main()
