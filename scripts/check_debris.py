"""Check the Corps debris model as Landfall runs it against reported debris after three storms.

For each storm and county: households per census block group (ACS 5-year B11001, the 2022 block
groups, scaled to the county's total in the storm's year), the storm's category where it passed each block group
(the NHC best-track wind at the hour the eye came closest, as the Corps model takes the storm's
category, and as the app takes the storm's strength after inland decay at a square), and tree cover from the USFS/NLCD tree canopy map the year before
(median over block groups, weighted by households). Businesses are taken as light (x1.0); the band
shown runs to medium-heavy business (x1.3) and a wet storm (x1.3), and the Corps' +/-30% around both.

Reported totals (what counts differs; each is named in eval/debris_check.md):
  Michael 2018, Bay County FL: FEMA fact sheet "more than 10 million cubic yards"; county officials
    15 million, later nearly 17 million from all county right of ways.
  Ian 2022, Lee County FL: Lee County, 5 million cubic yards collected in unincorporated areas by
    Dec 19 2022; about 10 million estimated countywide with the six cities (WGCU, Dec 2022).
  Irma 2017, Lee County FL: 1,749,948 cubic yards in 111 days, unincorporated areas only (Lee County
    release, Nov 4 2022).

Writes eval/debris_check.json and eval/debris_check.md.
Run: PYTHONPATH=. python scripts/check_debris.py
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
RAW = ROOT / "data" / "research_raw"

from landfall import climate, debris, trees  # noqa: E402

CASES = [
    {"storm": "Michael", "id": "AL142018", "year": 2018, "county": "12005", "name": "Bay County",
     "reported": {"low": 10_000_000, "high": 17_000_000, "what": "countywide: FEMA 'more than 10 million'; county officials 15 to nearly 17 million"}},
    {"storm": "Ian", "id": "AL092022", "year": 2022, "county": "12071", "name": "Lee County",
     "reported": {"low": 5_000_000, "high": 10_000_000, "what": "5 million collected in unincorporated areas by Dec 19 2022; about 10 million estimated countywide"}},
    {"storm": "Irma", "id": "AL112017", "year": 2017, "county": "12071", "name": "Lee County",
     "reported": {"low": 1_749_948, "high": None, "what": "1,749,948 collected in unincorporated areas only (a floor for the county)"}},
]


def households(year: int) -> pd.Series:
    d = json.loads((RAW / f"acs{year}_B11001_fl_bg.json").read_text())["response"]["data"]
    t = pd.DataFrame(d[1:], columns=d[0])
    return pd.Series(pd.to_numeric(t["B11001_001E"], errors="coerce").fillna(0).to_numpy(), index=t["GEO_ID"].str[-12:])


def main() -> None:
    pts = pd.read_csv(RAW / "fl_block_group_points.csv", dtype={"GEOID": str}).set_index("GEOID")
    h22 = households(2022)
    storms = {s["id"]: s for s in climate.tracks()["storms"]}
    out = []
    for c in CASES:
        bg = pts[pts.index.str[:5] == c["county"]].copy()
        bg["h"] = h22.reindex(bg.index).fillna(0)
        hy = households(c["year"]) if c["year"] != 2022 else h22
        scale = hy[hy.index.str[:5] == c["county"]].sum() / bg["h"].sum()
        bg["h"] *= scale
        s = storms[c["id"]]
        hr = list(climate._hourly(s))
        kts = []
        for lo_, la_ in zip(bg["INTPTLON"], bg["INTPTLAT"]):
            k = math.cos(math.radians(la_))
            kts.append(min(hr, key=lambda q: math.hypot((q[1] - lo_) * k, q[0] - la_))[2])
        bg["gust"] = [kt * debris.MPH_PER_KT * debris.GUST for kt in kts]  # the storm's top wind there, as a gust
        bg["cat"] = [debris.category(x) for x in bg["gust"]]
        cover = trees.cover_at([(float(lo), float(la)) for lo, la in zip(bg["INTPTLON"], bg["INTPTLAT"])], year=c["year"] - 1)
        bg["cover"] = [np.nan if v is None else v for v in cover]
        ok = bg["cover"].notna()
        w = bg.loc[ok, "h"].to_numpy()
        order = np.argsort(bg.loc[ok, "cover"].to_numpy())
        cum = np.cumsum(w[order])
        med_cover = float(bg.loc[ok, "cover"].to_numpy()[order][np.searchsorted(cum, cum[-1] / 2)])
        v = debris.VEGETATION[debris.band(med_cover, debris.TREE_THIRDS)]
        base = float(sum(h * debris.CY_PER_HOUSEHOLD.get(k, 0) for h, k in zip(bg["h"], bg["cat"]))) * v
        lo, mid, hi = base * (1 - debris.ACCURACY), base, base * debris.COMMERCIAL["heavy"] * debris.RAIN["wet"] * (1 + debris.ACCURACY)
        r = c["reported"]
        overlaps = hi >= r["low"] and (r["high"] is None or lo <= r["high"])
        cats = bg.groupby("cat")["h"].sum().round().astype(int).to_dict()
        out.append({"storm": f"{c['storm']} {c['year']}", "county": c["name"], "households": round(bg["h"].sum()),
                    "households_by_category_here": {str(k): v for k, v in cats.items()}, "gust_mph_median": round(float(bg["gust"].median())),
                    "gust_mph_max": round(float(bg["gust"].max())), "tree_cover_pct": round(med_cover), "vegetation": debris.band(med_cover, debris.TREE_THIRDS),
                    "landfall_cy": round(mid), "band_cy": [round(lo), round(hi)], "reported": r, "overlaps": bool(overlaps),
                    "mid_to_reported_low": round(mid / r["low"], 2),
                    "mid_to_reported_high": round(mid / r["high"], 2) if r["high"] else None})
        print(json.dumps(out[-1]), flush=True)
    # what was reported, as a multiple of Landfall's middle number: the widest spread over the storms
    # (a reported floor counts as its own top end)
    ratios = [x for o in out for x in (o["reported"]["low"] / o["landfall_cy"], (o["reported"]["high"] or o["reported"]["low"]) / o["landfall_cy"])]
    res = {"made": "2026-12-18", "cases": out, "passes": all(o["overlaps"] for o in out),
           "reported_to_landfall": [round(min(ratios), 2), round(max(ratios), 2)],
           "bar": "Landfall's band (Corps' +/-30%, light to heavy business, dry to wet) overlaps what was reported", "script": "scripts/check_debris.py"}
    (ROOT / "eval" / "debris_check.json").write_text(json.dumps(res, indent=1) + "\n")
    rows = "\n".join(f"| {o['storm']} | {o['county']} | {o['households']:,} | {o['gust_mph_median']} (max {o['gust_mph_max']}) | {o['tree_cover_pct']}% ({o['vegetation']}) | "
                     f"{o['landfall_cy'] / 1e6:.1f}M ({o['band_cy'][0] / 1e6:.1f}-{o['band_cy'][1] / 1e6:.1f}M) | {o['reported']['what']} | {'yes' if o['overlaps'] else 'no'} |" for o in out)
    (ROOT / "eval" / "debris_check.md").write_text(f"""# Storm debris: the Corps model as Landfall runs it, against reported debris

Made by `scripts/check_debris.py` (Dec 18 2026). The model is `landfall/debris.py`.
Bar, set before running: {res['bar']}.

| Storm | County | Households | Storm's top wind as a gust where it passed (mph, median) | Tree cover | Landfall, cubic yards (band) | Reported | Overlaps |
|---|---|---|---|---|---|---|---|
{rows}

Sources for the reported totals: FEMA "Recovery at a Glance - Bay County" fact sheet (2021) and county
officials as quoted by Government Technology (2019); Lee County Solid Waste news releases (Oct 24, Nov 4,
Dec 5 2022) and its Pine Island debris page (Dec 19 2022), WGCU (Dec 22 2022). Reported totals count
different things (right of ways, unincorporated areas, county estimates), so the check is an overlap,
not a match. Passes: {'yes' if res['passes'] else 'no'}.

What was reported came to {res['reported_to_landfall'][0]} to {res['reported_to_landfall'][1]} times Landfall's middle number
across the three storms. The panel shows that spread as the honest range (`debris.CHECKED`), not the Corps' +/-30%.
""")


if __name__ == "__main__":
    main()
