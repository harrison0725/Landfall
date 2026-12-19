"""Fallen-tree risk at 60-100 mph: fit on one storm's homes, tested on others.

Section "House by house at 60-90 mph" found that at 60-70 mph near Valdosta (Idalia 2023)
Landfall expected 11 damaged homes where county teams rated at least 115 major or destroyed,
and that tree cover around the home ranked the damaged homes better than the building odds.

Fit (Lowndes County GA only): among homes within 400 m of a rated home, the share rated minor
or worse, as logit(p) = a + b x (tree cover share at the home) + c x (mobile home).
Tree cover is the USFS/NLCD tree canopy layer (30 m) for the year before the storm.
This is a floor (homes the teams missed count as undamaged), so the tree risk is too.

How it joins the wind odds: chance damaged = 1 - (1 - wind) x (1 - w(gust) x tree).
w(gust) rises from 0 at 48 mph to 1 at 61 mph, the lowest gusts at which the Enhanced Fujita
scale's tree indicator (DI 27, hardwood trees; SPC / Texas Tech 2006) puts small limbs broken
(degree 1, 48-72 mph) and large branches broken (degree 2, 61-88 mph), stays 1 to 70 mph, then fades to 0 at 100 mph, the same fade the survey correction uses
(CAL_ZERO_MPH-CAL_FROM_MPH), because at 100+ mph the survey-corrected odds already include
damage from trees.

Tests, with bars set before running (none of these homes are in the fit):
  1. Idalia in Florida, FEMA inspections by block group (scripts/build_idalia_check.py): at
     60-70 and 70-80 mph, expected damaged homes at least the FEMA floor and no more than the
     homes whose owners asked FEMA for help; at 80-100 mph still no more than that.
  2. The surveyed houses at 60-80 mph (Irma and Harvey 2017, 50 houses, 12 roofs damaged):
     expected count closer to 12 than now, and log loss on them better.
  3. All 3,992 wind-only surveyed houses: log loss no worse than today (site odds).

Writes eval/research/tree_risk.json, eval/research/survey_tree_cover.csv (tree cover at each surveyed
house, the year before its storm) and landfall/history/tree_risk.json (the fitted numbers).

  PYTHONPATH=. python scripts/research_tree_risk.py
"""
from __future__ import annotations

import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
CANOPY = "https://imagery.geoplatform.gov/iipp/rest/services/Vegetation/USFS_EDW_NLCD_TCC_CONUS/ImageServer"
# EF scale DI 27 (hardwood trees), lower-bound 3-second gusts: degree 1 (small limbs broken) 48 mph,
# degree 2 (large branches broken) 61 mph. The fade 70-100 mph is hazards.CAL_ZERO_MPH-CAL_FROM_MPH.
FROM_MPH, FULL_MPH, ZERO_MPH, GONE_MPH = 48.0, 61.0, 70.0, 100.0
FLOOR_SHARE = 0.045  # the FEMA floor's repair bar, as in build_idalia_check.py


def raster_id(year: int) -> int:
    """NLCD tree canopy rasters on the service: 2010 -> 65 ... 2024 -> 79, 2025 -> 80."""
    return min(max(year, 1985), 2025) - 1945


def canopy(lon, lat, year: int) -> np.ndarray:
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)

    def batch(i: int) -> list[float]:
        pts = [[float(a), float(b)] for a, b in zip(lon[i:i + 800], lat[i:i + 800])]
        for attempt in range(4):
            try:
                r = requests.post(CANOPY + "/getSamples", data={
                    "geometry": json.dumps({"points": pts, "spatialReference": {"wkid": 4326}}), "geometryType": "esriGeometryMultipoint",
                    "returnFirstValueOnly": "true", "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [raster_id(year)]}),
                    "f": "json"}, timeout=180)
                out = [math.nan] * len(pts)
                for s in r.json()["samples"]:
                    v = float(s["value"]) if s.get("value") not in (None, "", "NoData") else math.nan
                    out[s["locationId"]] = v if v <= 100 else math.nan
                return out
            except (requests.RequestException, ValueError, KeyError):
                if attempt == 3:
                    raise
    with ThreadPoolExecutor(4) as ex:
        parts = list(ex.map(batch, range(0, len(lon), 800)))
    return np.array([v for p in parts for v in p])


def weight(g) -> np.ndarray:
    g = np.asarray(g, float)
    up = np.clip((g - FROM_MPH) / (FULL_MPH - FROM_MPH), 0, 1)
    down = np.clip((GONE_MPH - g) / (GONE_MPH - ZERO_MPH), 0, 1)
    return up * down


def p_tree(params: dict, cover_pct, mobile) -> np.ndarray:
    """Tree odds as the app uses them: the Valdosta fit plus the Florida level shift (hazards.TREE_LEVEL_SHIFT,
    scripts/research_low_wind_count.py)."""
    from landfall import hazards

    c = np.nan_to_num(np.asarray(cover_pct, float), nan=params["typical_cover_pct"]) / 100
    z = params["a"] + hazards.TREE_LEVEL_SHIFT + params["b"] * c + params["c"] * np.asarray(mobile, float)
    return 1 / (1 + np.exp(-z))


def fit() -> dict:
    import statsmodels.api as sm

    v = pd.read_csv(RAW / "idalia_visited_homes.csv")  # from research_idalia_houses.py
    v = v[(v["county"] == "Lowndes") & v["canopy_pct"].notna()]
    X = sm.add_constant(np.c_[v["canopy_pct"] / 100, v["mobile"].astype(float)])
    m = sm.Logit(v["rated_minor_plus"].astype(float), X).fit(disp=0)
    lo, hi = np.asarray(m.conf_int(0.1))[1]
    a, b, c = (float(x) for x in np.asarray(m.params))
    return {"a": round(a, 4), "b": round(b, 4), "c": round(c, 4), "b_90": [round(float(lo), 3), round(float(hi), 3)],
            "homes": len(v), "rated": int(v["rated_minor_plus"].sum()), "typical_cover_pct": round(float(v["canopy_pct"].median()), 1),
            "gust_weight": {"from_mph": FROM_MPH, "full_mph": FULL_MPH, "fade_from_mph": ZERO_MPH, "gone_mph": GONE_MPH},
            "source": "Lowndes County GA damage assessments after Idalia (Aug 31 2023) + NLCD tree canopy 2022"}


def florida_homes() -> pd.DataFrame:
    """NSI houses and mobile homes in the Florida block groups of the Idalia check (60-100 mph)."""
    p = RAW / "idalia_nsi_fl_blockgroups.csv"
    if p.exists():
        return pd.read_csv(p, dtype={"cbfips": str})
    from landfall.structures import _query

    bg = pd.read_csv(OUT / "idalia_fema.csv", dtype={"block_group": str})
    bg = bg[(bg["gust_mph"] >= 60) & (bg["gust_mph"] < 100)]
    tiles = sorted({(math.floor(x / 0.1) * 0.1, math.floor(y / 0.1) * 0.1) for x, y in zip(bg["lon"], bg["lat"])})
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(lambda t: _query((round(t[0], 4), round(t[1], 4), round(t[0] + 0.1, 4), round(t[1] + 0.1, 4)), timeout=180), tiles))
    keep = ("fd_id", "x", "y", "cbfips", "occtype")
    d = pd.DataFrame([{k: q.get(k) for k in keep} for g in got for q in g]).drop_duplicates("fd_id")
    d["cbfips"] = d["cbfips"].astype(str)
    d["bg"] = d["cbfips"].str[:12]
    d = d[d["bg"].isin(set(bg["block_group"])) & d["occtype"].astype(str).str.startswith(("RES1", "RES2"))]
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")
    d["canopy_pct"] = canopy(d["x"], d["y"], 2022)
    d.to_csv(p, index=False)
    return d


def test_florida(params: dict) -> list[dict]:
    bg = pd.read_csv(OUT / "idalia_fema.csv", dtype={"block_group": str})
    h = florida_homes()
    h["p_tree"] = p_tree(params, h["canopy_pct"], h["mobile"])
    per = h.groupby(["bg", "mobile"])["p_tree"].mean().unstack()
    rows = []
    for lo, hi in ((60, 70), (70, 80), (80, 90), (90, 100)):
        g = bg[(bg["gust_mph"] >= lo) & (bg["gust_mph"] < hi)]
        w = weight(g["gust_mph"])
        typ = float(p_tree(params, [np.nan], [0])[0]), float(p_tree(params, [np.nan], [1])[0])
        pt_h = g["block_group"].map(per.get(False, pd.Series(dtype=float))).fillna(typ[0]).to_numpy()
        pt_m = g["block_group"].map(per.get(True, pd.Series(dtype=float))).fillna(typ[1]).to_numpy()
        pw_h = (g["expected_house_no_trees"] / g["houses"].replace(0, np.nan)).fillna(0).to_numpy()
        pw_m = (g["expected_mobile_no_trees"] / g["mobile_homes"].replace(0, np.nan)).fillna(0).to_numpy()
        new = (g["houses"] * (1 - (1 - pw_h) * (1 - w * pt_h)) + g["mobile_homes"] * (1 - (1 - pw_m) * (1 - w * pt_m))).sum()
        floor = int((g["damaged_house"] + g["damaged_mobile"]).sum())
        asked = int((g["asked_house"] + g["asked_mobile"]).sum())
        old = float((g["expected_house_no_trees"] + g["expected_mobile_no_trees"]).sum())
        r = {"from": lo, "to": hi, "homes": int((g["houses"] + g["mobile_homes"]).sum()), "floor": floor, "asked": asked,
             "landfall_now": round(old, 1), "with_trees": round(float(new), 1)}
        r["passes"] = bool((new >= floor if hi <= 80 else True) and new <= asked)
        rows.append(r)
    return rows


def test_surveys(params: dict) -> dict:
    import build_evidence as be
    import research_eval as re_

    from landfall import hazards

    hazards.USE_TREES = False  # "now" = the odds before this change
    t = re_.load()
    d = t[be.wind_only(t)].copy()
    d["p_now"] = [be.odds(r["gust_mph"], be.building(r), r["state"], True) for _, r in d.iterrows()]
    year = d["event"].str[-4:].astype(int) - 1
    d["canopy_pct"] = np.nan
    for yy in sorted(year.unique()):
        m = year == yy
        d.loc[m, "canopy_pct"] = canopy(d.loc[m, "lon"], d.loc[m, "lat"], int(yy))
    d[["id", "canopy_pct"]].rename(columns={"canopy_pct": "tree_cover"}).to_csv(OUT / "survey_tree_cover.csv", index=False)  # read by research_eval.load
    mobile = d["material"].astype(str).str.contains("manufactured|mobile", case=False)
    d["p_new"] = 1 - (1 - d["p_now"]) * (1 - weight(d["gust_mph"]) * p_tree(params, d["canopy_pct"], mobile))
    y = d["obs_roof_damaged"]
    low = d[(d["gust_mph"] >= 60) & (d["gust_mph"] < 80)]
    sc = lambda g, c: {"expected": round(float(g[c].sum()), 1), "logloss": round(re_.logloss(g["obs_roof_damaged"], g[c]), 4)}  # noqa: E731
    out = {"60-80 mph": {"houses": len(low), "found": int(low["obs_roof_damaged"].sum()), "now": sc(low, "p_now"), "with_trees": sc(low, "p_new"),
                         "canopy_damaged": round(float(low.loc[low["obs_roof_damaged"] == 1, "canopy_pct"].mean()), 1),
                         "canopy_undamaged": round(float(low.loc[low["obs_roof_damaged"] == 0, "canopy_pct"].mean()), 1)},
           "all": {"houses": len(d), "found": int(y.sum()), "now": sc(d, "p_now"), "with_trees": sc(d, "p_new"),
                   "auc_now": round(re_.auc(y, d["p_now"]), 3), "auc_with_trees": round(re_.auc(y, d["p_new"]), 3)}}
    for lo, hi in ((80, 90), (90, 100)):
        g = d[(d["gust_mph"] >= lo) & (d["gust_mph"] < hi)]
        out[f"{lo}-{hi} mph"] = {"houses": len(g), "found": int(g["obs_roof_damaged"].sum()), "now": sc(g, "p_now"), "with_trees": sc(g, "p_new")}
    L = out["60-80 mph"]
    L["passes"] = bool(abs(L["with_trees"]["expected"] - L["found"]) < abs(L["now"]["expected"] - L["found"])
                       and L["with_trees"]["logloss"] < L["now"]["logloss"])
    out["all"]["passes"] = bool(out["all"]["with_trees"]["logloss"] <= out["all"]["now"]["logloss"])
    return out


def repair_share() -> dict:
    """What tree-band damage costs: FEMA-verified repairs (OpenFEMA IHP, owners, Idalia DR-4734) of
    inspected homes with no flooding at 60-80 mph gusts whose repair reached the FEMA floor
    (4.5% of value), over Landfall's own rebuild value there (median NSI structure value of the
    block group's houses x 1.25, hazards.rebuild_value). IHP pays for repairs to make a home safe
    and livable, so this is a low estimate of the full repair."""
    o = pd.read_csv(RAW / "idalia_fema_owners.csv", dtype={"censusGeoid": str})
    o["bg"] = o["censusGeoid"].str[:12]
    bg = pd.read_csv(OUT / "idalia_fema.csv", dtype={"block_group": str})[["block_group", "gust_mph"]]
    n = pd.read_csv(RAW / "idalia_nsi_7_counties.csv", dtype={"cbfips": str})
    n = n[n["occtype"].str.startswith("RES1") | n["occtype"].str.startswith("RES2")]
    val = (n.assign(bg=n["cbfips"].str[:12]).groupby("bg")["val_struct"].median() * 1.25).rename("rebuild")
    o = o.merge(bg, left_on="bg", right_on="block_group").join(val, on="bg")
    o = o[o["inspnReturned"] & ~o["floodDamage"] & o["rebuild"].notna() & (o["rpfvl"] > 0)
          & (o["gust_mph"] >= 60) & (o["gust_mph"] < 80)]
    sh = (o["rpfvl"] / o["rebuild"]).clip(upper=1.0)
    d = sh[sh >= FLOOR_SHARE]
    return {"homes": int(d.size), "inspected_with_repairs": int(sh.size), "mean": round(float(d.mean()), 3),
            "median": round(float(d.median()), 3), "p25_p75": [round(float(d.quantile(.25)), 3), round(float(d.quantile(.75)), 3)],
            "source": "OpenFEMA IHP Valid Registrations v2 (DR-4734, owners, inspected, no flood, verified repair rpfvl) "
                      "over median NSI structure value x 1.25 of the block group's homes, 60-80 mph gusts (NIST/ARA)"}


def main() -> None:
    params = fit()
    params["repair"] = repair_share()
    print("fit", params, flush=True)
    fl = test_florida(params)
    print("florida", fl, flush=True)
    sv = test_surveys(params)
    print("surveys", json.dumps(sv), flush=True)
    res = {"made": "2026-12-18", "fit": params, "florida_idalia": fl, "surveys": sv,
           "passes": bool(all(r["passes"] for r in fl) and sv["60-80 mph"]["passes"] and sv["all"]["passes"])}
    (OUT / "tree_risk.json").write_text(json.dumps(res, indent=1) + "\n")
    keep = ("a", "b", "c", "b_90", "homes", "rated", "typical_cover_pct", "gust_weight", "repair", "source")
    (ROOT / "landfall" / "history" / "tree_risk.json").write_text(json.dumps(
        {**{k: params[k] for k in keep}, "made": res["made"], "script": "scripts/research_tree_risk.py"}, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
