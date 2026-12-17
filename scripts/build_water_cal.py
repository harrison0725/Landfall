"""Calibrate Landfall's water repair dollars to what flood insurance adjusters found, on storms other than
Helene and Ian, so the town check on Cedar Key, Horseshoe Beach (Helene) and Fort Myers Beach (Ian) stays held out.

Two parts, each fit only on training storms:

1. Repair share of rebuild cost at a depth (surge only). OpenFEMA NfipClaims v3: Florida single-family claims
   (occupancy 1 or 11) since 2016 with building damage, a replacement cost and water inside. For each claim the
   adjuster's building damage / the policy's replacement cost is set against the FEMA Hazus Flood FIA curve read
   at the measured water depth inside (interiorWaterDepth, inches above the floor). For tidal water (cause 1, storm
   surge) the curve runs low, more so where water stood deeper outside (exteriorWaterDepth, a stand-in for waves
   and moving water). Fit: multiplier m = a + b ln(1 + ft outside, at most 20), least squares over depth bins
   weighted by claims. Rain and river claims (cause 2 and 4) sit near the curve (multiplier near 1), so floods keep
   the plain curve.

2. Rebuild cost. The National Structure Inventory's structure value is a depreciated replacement value in its own
   base-year dollars (1% a year for the first 20 years, USACE NSI technical notes), while repairs are paid at full
   replacement cost in the year of the storm. For the 30 training zips with the most claims, the median NFIP
   replacement cost of single-family claims is set against the median NSI value of single-family homes (RES1)
   inside the zip (Census ZCTA outline). Fit: ln(ratio) on the year of loss; the factor used is the one for the
   latest storm year in the data, 2024.

Run: python scripts/build_water_cal.py   (fetches into eval/research/nfip_fl_single_family.csv.gz and
eval/research/nsi_zip_values.csv once). Writes landfall/history/water_cal.json.
"""

from __future__ import annotations

import json
import math
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CLAIMS = ROOT / "eval" / "research" / "nfip_fl_single_family.csv.gz"
ZIPS = ROOT / "eval" / "research" / "nsi_zip_values.csv"
OUT = ROOT / "landfall" / "history" / "water_cal.json"
API = "https://www.fema.gov/api/open/v3/NfipClaims"
HELD_OUT = ["Hurricane Helene", "Hurricane Ian"]  # the town check's storms: never used to fit
TEST_ZIPS = {"32625", "32648", "33931"}  # the town check's zips (Cedar Key, Horseshoe Beach, Fort Myers Beach): no storm of theirs fits the rebuild cost
KEEP = ["reportedZipCode", "yearOfLoss", "floodEvent", "causeOfDamage", "buildingDamageAmount", "buildingReplacementCost",
        "amountPaidOnBuildingClaim", "interiorWaterDepth", "exteriorWaterDepth", "numberOfFloorsInTheInsuredBuilding", "ratedFloodZone"]
EDGES = [0, 1, 2, 3, 4, 6, 8, 12, 40]  # ft of water outside
VALUE_YEAR = 2024


def fetch_claims() -> pd.DataFrame:
    rows, skip = [], 0
    flt = "state eq 'FL' and yearOfLoss ge 2016 and (occupancyType eq 1 or occupancyType eq 11)"
    while True:
        q = urllib.parse.urlencode({"$filter": flt, "$select": ",".join(KEEP), "$top": 10000, "$skip": skip})
        with urllib.request.urlopen(f"{API}?{q}", timeout=300) as r:
            b = json.load(r)["NfipClaims"]
        rows += b
        skip += len(b)
        if len(b) < 10000:
            break
    d = pd.DataFrame(rows)[KEEP]
    d = d[(d["buildingDamageAmount"] > 0) & (d["buildingReplacementCost"] > 0)]
    d.to_csv(CLAIMS, index=False)
    return d


def fetch_zips(zips: list[str]) -> pd.DataFrame:
    import requests
    from shapely.geometry import Point, shape
    from shapely.prepared import prep

    tw = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/PUMA_TAD_TAZ_UGA_ZCTA/MapServer/1/query"
    out = []
    for z in zips:
        g = requests.get(tw, params={"where": f"ZCTA5='{z}'", "outFields": "ZCTA5", "f": "geojson", "outSR": 4326}, timeout=120).json()
        if not g.get("features"):
            continue
        poly = shape(g["features"][0]["geometry"])
        pp = prep(poly)
        w, s, e, n = poly.bounds
        for attempt in range(3):
            try:
                r = requests.get("https://nsi.sec.usace.army.mil/nsiapi/structures",
                                 params={"bbox": f"{w},{s},{e},{s},{e},{n},{w},{n},{w},{s}"}, timeout=300)
                feats = r.json()["features"]
                break
            except Exception:  # the inventory's server drops connections now and then
                time.sleep(5 * (attempt + 1))
        else:
            continue
        vals = [f["properties"]["val_struct"] for f in feats
                if str(f["properties"].get("occtype", "")).startswith("RES1") and (f["properties"].get("val_struct") or 0) > 5000
                and pp.contains(Point(f["properties"]["x"], f["properties"]["y"]))]
        if vals:
            out.append({"zip": z, "nsi_homes": len(vals), "nsi_median_value": round(float(np.median(vals)))})
    d = pd.DataFrame(out)
    d.to_csv(ZIPS, index=False)
    return d


def fia(ft: float, two: bool, v: bool, t: dict) -> float:
    xs, ps = t[("two_floors" if two else "one_floor") + ("_v" if v else "")]
    return float(np.interp(ft, xs, ps))


def fit_mult(g: pd.DataFrame) -> tuple[list[float], list[dict]]:
    g = g.assign(b=pd.cut(g["ext"], EDGES, include_lowest=True))
    rows = []
    for b, h in g.groupby("b", observed=True):
        rows.append({"outside_ft": f"{b.left:g}-{b.right:g}", "claims": int(len(h)), "mid_ft": float(h["ext"].median()),
                     "found_share": round(float(h["r"].mean()), 3), "curve_share": round(float(h["fia"].mean()), 3),
                     "multiplier": round(float(h["r"].mean() / h["fia"].mean()), 3)})
    w = np.sqrt([r["claims"] for r in rows])
    a = np.vstack([np.ones(len(rows)), np.log1p([r["mid_ft"] for r in rows])]).T
    coef = np.linalg.lstsq(a * w[:, None], np.array([r["multiplier"] for r in rows]) * w, rcond=None)[0]
    return [round(float(c), 4) for c in coef], rows


def mult(coef: list[float], ext) -> np.ndarray:
    return coef[0] + coef[1] * np.log1p(np.clip(ext, 0, 20))


def main() -> dict:
    t = json.loads((ROOT / "landfall" / "history" / "flood_floors.json").read_text())["fia_structure_loss"]
    d = pd.read_csv(CLAIMS, dtype={"reportedZipCode": str, "causeOfDamage": str}) if CLAIMS.exists() else fetch_claims()
    d["causeOfDamage"] = d["causeOfDamage"].astype(str).str[0]
    w = d[(d["interiorWaterDepth"] > 0) & (d["interiorWaterDepth"] < 400) & (d["buildingReplacementCost"] > 20000)].copy()
    w["r"] = (w["buildingDamageAmount"] / w["buildingReplacementCost"]).clip(upper=1)
    w["ft"] = w["interiorWaterDepth"] / 12
    w["ext"] = w["exteriorWaterDepth"] / 12
    w["two"] = w["numberOfFloorsInTheInsuredBuilding"] >= 2
    w["v"] = w["ratedFloodZone"].fillna("").str.startswith("V")
    w["fia"] = [fia(a, b, c, t) for a, b, c in zip(w["ft"], w["two"], w["v"])]
    test = w["floodEvent"].isin(HELD_OUT)
    tidal = (w["causeOfDamage"] == "1") & w["ext"].notna()
    train, held = w[~test & tidal], w[test & tidal]
    coef, bins = fit_mult(train)

    def check(g: pd.DataFrame) -> dict:
        return {"claims": int(len(g)), "found_share": round(float(g["r"].mean()), 3), "curve_share": round(float(g["fia"].mean()), 3),
                "calibrated_share": round(float((g["fia"] * mult(coef, g["ext"])).mean()), 3)}

    loso = []  # each training storm left out of the fit in turn
    for s, g in train.groupby("floodEvent"):
        if len(g) < 100:
            continue
        c, _ = fit_mult(train[train["floodEvent"] != s])
        loso.append({"storm": s, "claims": int(len(g)), "found_share": round(float(g["r"].mean()), 3),
                     "curve_share": round(float(g["fia"].mean()), 3), "calibrated_share": round(float((g["fia"] * mult(c, g["ext"])).mean()), 3)})
    other = w[~test & w["causeOfDamage"].isin(["2", "4"])]

    # rebuild cost: NFIP replacement cost against NSI value, per training zip
    tr_claims = d[~d["floodEvent"].isin(HELD_OUT) & (d["amountPaidOnBuildingClaim"] > 0) & (d["buildingReplacementCost"] > 20000)]
    top = list(tr_claims[tr_claims["interiorWaterDepth"] > 0].groupby("reportedZipCode").size().sort_values().tail(30).index)
    z = pd.read_csv(ZIPS, dtype={"zip": str}) if ZIPS.exists() else fetch_zips(top)
    zr = []
    for _i, r in z.iterrows():
        c = tr_claims[tr_claims["reportedZipCode"] == r["zip"]]
        if len(c) >= 30 and r["zip"] not in TEST_ZIPS:
            zr.append({"zip": r["zip"], "claims": int(len(c)), "year_of_loss": int(c["yearOfLoss"].median()),
                       "nfip_median_replacement_cost": round(float(c["buildingReplacementCost"].median())),
                       "nsi_median_value": int(r["nsi_median_value"]),
                       "ratio": round(float(c["buildingReplacementCost"].median()) / r["nsi_median_value"], 3)})
    zr_df = pd.DataFrame(zr)
    slope, icpt = np.polyfit(zr_df["year_of_loss"], np.log(zr_df["ratio"]), 1)
    factor = round(math.exp(icpt + slope * VALUE_YEAR), 2)
    resid = np.log(zr_df["ratio"]) - (icpt + slope * zr_df["year_of_loss"])
    out = {
        "source": "OpenFEMA NfipClaims v3, Florida single-family claims since 2016 (Helene and Ian left out of every fit); "
                  "USACE National Structure Inventory; Census TIGERweb ZCTA outlines. scripts/build_water_cal.py",
        "held_out_storms": HELD_OUT,
        "surge_multiplier": {"formula": "a + b ln(1 + ft of water outside, at most 20), on the FIA curve, surge only",
                             "a": coef[0], "b": coef[1], "bins": bins, "train": check(train), "held_out": check(held),
                             "held_out_by_storm": {s: check(held[held["floodEvent"] == s]) for s in HELD_OUT},
                             "leave_one_storm_out": loso,
                             "rain_and_river_found_to_curve": round(float(other["r"].mean() / other["fia"].mean()), 3)},
        "rebuild_value": {"factor": factor, "dollars_of": VALUE_YEAR, "per_year": round(math.exp(slope), 3),
                          "zip_spread_90pct": [round(math.exp(float(np.quantile(resid, q))) * factor, 2) for q in (0.05, 0.95)],
                          "zips": zr,
                          "why": "NSI structure value is a depreciated replacement value (1% a year for 20 years) in its base-year "
                                 "dollars; repairs are paid at full replacement cost in the storm year"},
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    return out


if __name__ == "__main__":
    r = main()
    s = r["surge_multiplier"]
    print("multiplier", s["a"], s["b"], "train", s["train"], "held out", s["held_out"])
    for x in s["leave_one_storm_out"]:
        print(x)
    print("rebuild factor", r["rebuild_value"])
