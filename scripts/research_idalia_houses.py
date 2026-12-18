"""House by house at 60-90 mph: do Landfall's wind odds pick the homes that were damaged in Idalia?

No street photos were taken after Idalia in the hard-hit inland towns (Mapillary has no
pictures from Aug 30 2023 to Mar 1 2024 around Perry, Mayo, Madison, Live Oak, Cross City,
Greenville, Steinhatchee or Keaton Beach), so this uses the damage levels that emergency teams
gave single homes, on FEMA's scale (affected, minor, major, destroyed):

  * Lowndes County, Georgia (Valdosta): 457 homes rated August 31 2023 by the county
    (ArcGIS "Lowndes Damage Assessments view"); Idalia gusts there were about 60-70 mph.
  * Florida's state teams (FDEM "Hurricane Idalia IA QuickCapture"): Lafayette, Madison and
    Taylor counties, 69 homes.

Both lists hold only homes the teams wrote down: a home that isn't on the list may be
undamaged or may not have been visited. So:

  1. Floor: Landfall's expected count of homes at moderate damage or worse across the whole
     county should be at least the number rated major or destroyed. (Bar, set before running.)
  2. Ranking: inside the neighborhoods the teams visited (homes within 400 m of a rated home),
     does Landfall's chance for each home rank the rated homes (minor or worse) above the rest?
     Bar, set before running: area under the curve (AUC) of 0.60 or more. Tree cover at the home
     (USFS/NLCD tree canopy 2022, 30 m, the year before Idalia) is ranked the same way, since
     falling trees are the likely cause at these winds.

Writes eval/research/idalia_houses.json and idalia_houses.csv (one row per rated home).

  PYTHONPATH=. python scripts/research_idalia_houses.py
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
LOWNDES = "https://services3.arcgis.com/fYt1jp3hqamxgSvI/arcgis/rest/services/Lowndes_Damage_Assessments_view/FeatureServer/0"
FDEM = "https://services.arcgis.com/3wFbqsFPLeKqOlIK/arcgis/rest/services/Hurricane_Idalia_IA_QuickCapture_View/FeatureServer/0"
CANOPY = "https://imagery.geoplatform.gov/iipp/rest/services/Vegetation/USFS_EDW_NLCD_TCC_CONUS/ImageServer"
CANOPY_2022 = 77  # raster id of nlcd_tcc_conus_wgs84_v2025_6_20220101_20221231
LOWNDES_BBOX = (-83.48, 30.62, -82.98, 31.06)
LOWNDES_FIPS = "13185"
FL_COUNTIES = {"Lafayette": "12067", "Madison": "12079", "Taylor": "12123"}
LEVEL = {"AH": "affected", "MN": "minor", "MJ": "major", "D": "destroyed",
         "Affected": "affected", "Minor": "minor", "Major": "major", "Destroyed": "destroyed"}
MATCH_M, NEAR_M, AUC_BAR = 60, 400, 0.60


def features(url: str) -> pd.DataFrame:
    r = requests.get(url + "/query", params={"where": "1=1", "outFields": "*", "outSR": 4326, "resultRecordCount": 2000, "f": "json"}, timeout=120)
    r.raise_for_status()
    g = lambda f, k: (f.get("geometry") or {}).get(k)  # noqa: E731 - some state points carry only Latitude/Longitude
    return pd.DataFrame([dict(f["attributes"], lon=g(f, "x"), lat=g(f, "y")) for f in r.json()["features"]])


def reports() -> pd.DataFrame:
    p = RAW / "idalia_house_reports.csv"
    if p.exists():
        return pd.read_csv(p)
    lo = features(LOWNDES)
    lo = pd.DataFrame({"source": "Lowndes County GA", "county": "Lowndes", "level": lo["Condition"].map(LEVEL),
                       "home_type": lo["HomeType"], "lon": lo["lon"], "lat": lo["lat"]})
    fl = features(FDEM)
    fl = fl[fl["County"].isin(FL_COUNTIES)]
    fl = pd.DataFrame({"source": "Florida state teams", "county": fl["County"], "level": fl["IA_Classification"].map(LEVEL),
                       "home_type": fl["Dewlling_Type"], "lon": fl["Longitude"].fillna(fl["lon"]), "lat": fl["Latitude"].fillna(fl["lat"])})
    d = pd.concat([lo, fl], ignore_index=True).dropna(subset=["level", "lon", "lat"])
    RAW.mkdir(parents=True, exist_ok=True)
    d.to_csv(p, index=False)
    return d


def homes() -> pd.DataFrame:
    """Every house and mobile home (NSI RES1/RES2) in Lowndes and the 3 Florida counties."""
    p = RAW / "idalia_nsi_lowndes.csv"
    if not p.exists():
        from landfall.structures import _query

        w, s, e, n = LOWNDES_BBOX
        tiles = [(x, y, round(x + 0.1, 4), round(y + 0.1, 4)) for x in np.arange(w, e, 0.1) for y in np.arange(s, n, 0.1)]
        with ThreadPoolExecutor(6) as ex:
            got = list(ex.map(lambda b: _query(b, timeout=180), tiles))
        keep = ("fd_id", "x", "y", "cbfips", "occtype", "bldgtype", "found_type", "num_story", "med_yr_blt", "val_struct", "sqft")
        g = pd.DataFrame([{k: q.get(k) for k in keep} for t in got for q in t]).drop_duplicates("fd_id")
        g["cbfips"] = g["cbfips"].astype(str)
        g = g[g["cbfips"].str.startswith(LOWNDES_FIPS) & g["occtype"].astype(str).str.startswith(("RES1", "RES2"))]
        g.to_csv(p, index=False)
    lo = pd.read_csv(p, dtype={"cbfips": str})
    lo["county"], lo["state"] = "Lowndes", "GA"
    fl = pd.read_csv(RAW / "idalia_nsi_7_counties.csv", dtype={"cbfips": str})  # from research_idalia_dollars.py
    fl["county"] = fl["cbfips"].str[:5].map({v: k for k, v in FL_COUNTIES.items()})
    fl = fl.dropna(subset=["county"])
    fl["state"] = "FL"
    return pd.concat([lo, fl], ignore_index=True)


def canopy(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    def batch(i: int) -> list[float]:
        pts = [[float(a), float(b)] for a, b in zip(lon[i:i + 800], lat[i:i + 800])]
        r = requests.post(CANOPY + "/getSamples", data={
            "geometry": json.dumps({"points": pts, "spatialReference": {"wkid": 4326}}), "geometryType": "esriGeometryMultipoint",
            "returnFirstValueOnly": "true", "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [CANOPY_2022]}),
            "f": "json"}, timeout=180)
        r.raise_for_status()
        out = [math.nan] * len(pts)
        for s in r.json()["samples"]:
            v = float(s["value"]) if s.get("value") not in (None, "", "NoData") else math.nan
            out[s["locationId"]] = v if v <= 100 else math.nan
        return out
    with ThreadPoolExecutor(4) as ex:
        parts = list(ex.map(batch, range(0, len(lon), 800)))
    return np.array([v for p in parts for v in p])


def auc(score: np.ndarray, hit: np.ndarray) -> float:
    s = pd.Series(score).rank().to_numpy()
    n1, n0 = int(hit.sum()), int((~hit).sum())
    return float((s[hit].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else math.nan


def auc_range(score: np.ndarray, hit: np.ndarray, n: int = 400) -> list[float]:
    """90% range by resampling homes."""
    rng = np.random.default_rng(0)
    got = []
    for _ in range(n):
        i = rng.integers(0, len(hit), len(hit))
        got.append(auc(score[i], hit[i]))
    return [round(float(np.nanpercentile(got, 5)), 3), round(float(np.nanpercentile(got, 95)), 3)]


def main() -> None:
    import build_idalia_check as bic
    from scipy.spatial import cKDTree

    from landfall import hazards
    from landfall.structures import FOUNDATION, MATERIAL

    hazards.USE_CALIBRATION = True
    rep, h = reports(), homes()
    h["mobile"] = h["occtype"].astype(str).str.startswith("RES2")
    h["gust_mph"] = bic.gusts(h["x"].to_numpy(), h["y"].to_numpy())

    def p(r) -> float:
        b = {"material": "manufactured (mobile) home" if r.mobile else MATERIAL.get(r.bldgtype), "foundation": FOUNDATION.get(r.found_type),
             "stories": r.num_story, "year_built": int(r.med_yr_blt) if r.med_yr_blt == r.med_yr_blt and r.med_yr_blt else None}
        return hazards.wind(float(r.gust_mph), b, r.state)[0]
    h["p_damaged"] = [p(r) for r in h.itertuples()]

    k = math.cos(math.radians(31))
    xy = lambda lo, la: np.c_[np.asarray(lo) * k * 111_000, np.asarray(la) * 111_000]  # noqa: E731
    tree = cKDTree(xy(h["x"], h["y"]))
    dist, idx = tree.query(xy(rep["lon"], rep["lat"]))
    rep["matched"] = dist <= MATCH_M
    rep["fd_id"] = np.where(rep["matched"], h["fd_id"].to_numpy()[idx], None)
    rep["gust_mph"] = h["gust_mph"].to_numpy()[idx].round(1)
    rep["landfall_chance"] = h["p_damaged"].to_numpy()[idx].round(4)

    hit_ids = set(rep.loc[rep["matched"] & rep["level"].isin(["minor", "major", "destroyed"]), "fd_id"])
    near = set(np.concatenate([np.array(x, dtype=int) for x in tree.query_ball_point(xy(rep["lon"], rep["lat"]), NEAR_M)]))
    v = h.iloc[sorted(near)].copy()
    v["rated_minor_plus"] = v["fd_id"].isin(hit_ids)
    v["canopy_pct"] = canopy(v["x"].to_numpy(), v["y"].to_numpy())
    v[["fd_id", "county", "state", "x", "y", "mobile", "gust_mph", "p_damaged", "canopy_pct", "rated_minor_plus"]].to_csv(RAW / "idalia_visited_homes.csv", index=False)
    rep["canopy_pct"] = rep["fd_id"].map(v.set_index("fd_id")["canopy_pct"])

    out = {"made": "2026-12-17", "storm": "Idalia 2023",
           "sources": {"lowndes": LOWNDES, "florida": FDEM, "canopy": CANOPY + " (2022)", "buildings": "USACE NSI (RES1, RES2)",
                       "wind": "NIST/ARA Idalia wind field, release 1"},
           "street_photos": "none: Mapillary has no pictures from 2023-08-30 to 2024-03-01 around Perry, Mayo, Madison, Live Oak, "
                            "Cross City, Greenville, Steinhatchee or Keaton Beach",
           "bars": {"floor": "Landfall's expected moderate+ homes in the county >= homes rated major or destroyed",
                    "ranking": f"AUC of Landfall's chance for rated minor+ homes vs the rest within {NEAR_M} m >= {AUC_BAR}"},
           "counties": []}
    for c, g in rep.groupby("county"):
        hc = h[h["county"] == c]
        vc = v[v["county"] == c]
        hit = vc["rated_minor_plus"].to_numpy()
        lv = g["level"].value_counts()
        major_plus = int(lv.get("major", 0) + lv.get("destroyed", 0))
        cnp = vc["canopy_pct"].to_numpy()
        ok = ~np.isnan(cnp)
        row = {"county": c, "state": hc["state"].iloc[0], "homes": len(hc), "gust_median": round(float(hc["gust_mph"].median()), 1),
               "gust_range": [round(float(hc["gust_mph"].quantile(0.05)), 1), round(float(hc["gust_mph"].quantile(0.95)), 1)],
               "rated": len(g), "matched": int(g["matched"].sum()), "levels": {k2: int(lv.get(k2, 0)) for k2 in ("affected", "minor", "major", "destroyed")},
               "landfall_expected_moderate_plus": round(float(hc["p_damaged"].sum()), 1), "rated_major_plus": major_plus,
               "floor_passes": bool(hc["p_damaged"].sum() >= major_plus),
               "visited_homes": len(vc), "visited_rated_minor_plus": int(hit.sum()),
               "auc_landfall": round(auc(vc["p_damaged"].to_numpy(), hit), 3),
               "auc_canopy": round(auc(cnp[ok], hit[ok]), 3),
               "auc_mobile_home": round(auc(vc["mobile"].astype(float).to_numpy(), hit), 3),
               "canopy_rated": round(float(np.nanmean(cnp[hit])), 1) if hit.any() else None,
               "canopy_rest": round(float(np.nanmean(cnp[~hit])), 1)}
        row["auc_landfall_90"] = auc_range(vc["p_damaged"].to_numpy(), hit)
        row["auc_canopy_90"] = auc_range(cnp[ok], hit[ok])
        row["ranking_passes"] = bool(row["auc_landfall"] >= AUC_BAR)
        out["counties"].append(row)
    (OUT / "idalia_houses.json").write_text(json.dumps(out, indent=1) + "\n")
    rep.drop(columns=["fd_id"]).to_csv(OUT / "idalia_houses.csv", index=False)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
