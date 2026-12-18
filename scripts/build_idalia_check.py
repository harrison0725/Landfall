"""Hurricane Idalia (2023) check of the hurricane wind odds at low winds, from FEMA home inspections.

No one published a house-by-house damage survey of Idalia: StEER's Idalia project
(DesignSafe PRJ-4123) holds only a desk report and a photo list. And the NIST/ARA
Idalia wind map (DesignSafe Recon Portal, release 1) tops out at 102 mph over land,
so Idalia can only test the 60 to 100 mph gusts. What Idalia does have is FEMA's
own home inspections: every owner who asked FEMA for help, by census block group,
with FEMA's verified repair cost (OpenFEMA IndividualsAndHouseholdsProgramValidRegistrations
v2, disaster DR-4734).

This script turns them into a FLOOR: the fewest homes that must have had at least
moderate damage from wind, by gust band, which Landfall's expected count should
not fall under.

* Homes: owner-occupied houses and mobile homes in each Florida block group
  (Census ACS 2018-2022 5-year, table B25032: 1-unit detached + attached; mobile
  home). Same people FEMA counts: owners living in the home.
* Gust: the NIST/ARA Idalia peak 3-second gust at the block group's Census
  interior point (TIGERweb ACS 2022), the same inverse-distance average of the 4
  nearest map points as scripts/research_data.py uses for the surveys.
* Damaged: a home FEMA inspected, with no flood damage and no water inside, and
  FEMA's verified repair cost ("rpfvl") at least BAR of the block group's median
  owner home value (ACS B25077; the county's median where the block group has
  none). BAR = 4.5%, where Landfall's repair cost scale (landfall/cost.py) puts the
  line between slight and moderate damage; also given at 10%, Hazus's moderate
  repair ratio, to show how much the bar matters.
* Why it's a floor: owners who didn't ask FEMA, insured owners FEMA left to their
  insurer, and landlords' homes count as undamaged; FEMA's repair cost is for
  making a home safe to live in, not full repair; the median value includes the
  land. All of these push the count down.
* What it can't separate: trees falling on homes (common in the forested Big Bend)
  count, and the surveys' "roof damage" may not; it is wind either way.
* Expected: hazards.wind for a one-story home with nothing else known (walls,
  year built and design wind unknown: the site's defaults), house or mobile home,
  times the homes in the block group, summed. Landfall's survey correction never
  saw Idalia, so this is a held-out check by construction.

Writes eval/research/idalia_fema.csv (one row per block group, counts only) and
eval/research/idalia_check.json (read by scripts/build_evidence.py into the
"Proof" tab).

  python scripts/build_idalia_check.py
"""
from __future__ import annotations

import json
import math
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from landfall import hazards  # noqa: E402

RAW = ROOT / "data" / "research_raw"
OUT = ROOT / "eval" / "research"
DISASTER = 4734  # Hurricane Idalia, Florida, declared 2023-08-31
FEMA = "https://www.fema.gov/api/open/v2/IndividualsAndHouseholdsProgramValidRegistrations"
WIND = ("https://www.designsafe-ci.org/api/datafiles/tapis/public/preview/designsafe.storage.community"
        + urllib.parse.quote("/Recon Portal/2023 Hurricane Idalia Big Bend area Florida USA/NIST-ARA Windfield Data Release 1/2-Hurricane_Idalia_Simulated_Winds_Release1.csv"))
ACS = "https://data.census.gov/api/access/data/table?id=ACSDT5Y2022.{table}&g=0400000US12$1500000"  # every Florida block group
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_ACS2022/MapServer/8/query"
BANDS = [(60, 70), (70, 80), (80, 90), (90, 100)]
BAR = 0.045  # landfall/cost.py: slight/moderate line on the repair-cost scale
BAR_STRICT = 0.10  # Hazus moderate repair ratio (landfall/cost.py HAZUS_DS_RATIO)
# measured peak gusts, to see whether the wind map runs low where FEMA found damage (Florida
# Climate Center, Hurricane Idalia report, station table; NHC advisory 30 Aug 2023 for Perry)
STATIONS = [("Perry-Foley Airport (ASOS)", 30.0693, -83.5806, 85.2), ("Mayo (WeatherSTEM)", 30.0530, -83.1750, 86.3),
            ("Madison County EOC (WeatherSTEM)", 30.4690, -83.4130, 64.4)]
HOMES = ("H", "M", "TH")  # FEMA residence types: house/duplex, mobile home, townhouse
UA = {"User-Agent": "landfall-research/1.0"}


def get(url: str, timeout: int = 300) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def cached(name: str, make) -> Path:
    p = RAW / name
    if not p.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        p.write_bytes(make())
    return p


def fema() -> pd.DataFrame:
    def make() -> bytes:
        cols = ("disasterNumber,county,censusGeoid,ownRent,residenceType,inspnReturned,rpfvl,"
                "waterLevel,floodDamage,habitabilityRepairsRequired,destroyed,homeOwnersInsurance")
        rows, skip = [], 0
        while True:
            q = urllib.parse.urlencode({"$filter": f"disasterNumber eq {DISASTER} and ownRent eq 'O'", "$select": cols,
                                        "$top": 10000, "$skip": skip})
            page = json.loads(get(f"{FEMA}?{q}"))["IndividualsAndHouseholdsProgramValidRegistrations"]
            rows += page
            skip += len(page)
            if len(page) < 10000:
                break
        return pd.DataFrame(rows).to_csv(index=False).encode()
    return pd.read_csv(cached("idalia_fema_owners.csv", make), dtype={"censusGeoid": str})


def acs(table: str) -> pd.DataFrame:
    d = json.loads(cached(f"acs2022_{table}_fl_bg.json", lambda: get(ACS.format(table=table))).read_text())["response"]["data"]
    t = pd.DataFrame(d[1:], columns=d[0])
    t.index = t["GEO_ID"].str[-12:]
    return t


def points() -> pd.DataFrame:
    def make() -> bytes:
        rows, off = [], 0
        while True:
            q = urllib.parse.urlencode({"where": "STATE='12'", "outFields": "GEOID,INTPTLAT,INTPTLON", "returnGeometry": "false",
                                        "f": "json", "resultOffset": off, "resultRecordCount": 2000})
            d = json.loads(get(f"{TIGER}?{q}"))
            rows += [f["attributes"] for f in d["features"]]
            off += len(d["features"])
            if not d.get("exceededTransferLimit") or not d["features"]:
                break
        return pd.DataFrame(rows).to_csv(index=False).encode()
    p = pd.read_csv(cached("fl_block_group_points.csv", make), dtype={"GEOID": str}).set_index("GEOID")
    return pd.DataFrame({"lat": p["INTPTLAT"].astype(float), "lon": p["INTPTLON"].astype(float)}, index=p.index)


def gusts(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    from scipy.spatial import cKDTree

    w = pd.read_csv(cached("idalia_wind.csv", lambda: get(json.loads(get(WIND))["href"], 900)))
    k = math.cos(math.radians(float(np.mean(lat))))
    d, i = cKDTree(np.c_[w["Lon"].to_numpy() * k, w["Lat"].to_numpy()]).query(np.c_[lon * k, lat], k=4)
    wt = 1 / np.maximum(d, 1e-6)
    return (w["Vg_mph"].to_numpy()[i] * wt).sum(1) / wt.sum(1)


def main() -> None:
    reg = fema()
    reg = reg[reg["residenceType"].isin(HOMES)].copy()
    reg["mobile"] = reg["residenceType"] == "M"
    reg["wet"] = reg["floodDamage"].astype(bool) | (reg["waterLevel"].fillna(0) > 0)
    reg["dry_inspected"] = reg["inspnReturned"].astype(bool) & ~reg["wet"]

    units = acs("B25032")
    homes = pd.DataFrame({"houses": pd.to_numeric(units["B25032_003E"]) + pd.to_numeric(units["B25032_004E"]),
                          "mobile_homes": pd.to_numeric(units["B25032_011E"])})
    value = pd.to_numeric(acs("B25077")["B25077_001E"], errors="coerce")
    value = value.where(value > 0)  # ACS marks "too few homes to say" with negative codes
    reg["value"] = reg["censusGeoid"].map(value)
    reg["value"] = reg["value"].fillna(reg["county"].map(reg.groupby("county")["value"].median()))
    reg["cost_share"] = reg["rpfvl"] / reg["value"]
    reg["damaged"] = reg["dry_inspected"] & (reg["cost_share"] >= BAR)
    reg["damaged_strict"] = reg["dry_inspected"] & (reg["cost_share"] >= BAR_STRICT)
    reg["any_repair"] = reg["dry_inspected"] & (reg["rpfvl"] > 0)

    bg = points().join(homes, how="inner")
    bg["gust_mph"] = gusts(bg["lon"].to_numpy(), bg["lat"].to_numpy())
    bg = bg[bg["gust_mph"] >= BANDS[0][0]].copy()
    agg = {}
    for kind, sub in (("house", reg[~reg["mobile"]]), ("mobile", reg[reg["mobile"]])):
        g = sub.groupby("censusGeoid")
        for col in ("wet", "dry_inspected", "damaged", "damaged_strict", "any_repair"):
            agg[f"{col}_{kind}"] = g[col].sum()
        agg[f"asked_{kind}"] = g.size()
    bg = bg.join(pd.DataFrame(agg)).fillna(0)

    odds = {}
    # tree cover at the homes of each block group (NSI homes, NLCD 2022; scripts/research_tree_risk.py),
    # for the fallen-tree part of the odds; unknown -> the typical cover
    tc = RAW / "idalia_nsi_fl_blockgroups.csv"
    cover = pd.read_csv(tc, dtype={"bg": str}).groupby("bg")["canopy_pct"].median().round() if tc.exists() else pd.Series(dtype=float)

    def p(gust: float, mobile: bool, tree: float | None, trees: bool = True) -> float:
        key = (round(gust), mobile, tree, trees)
        if key not in odds:
            hazards.USE_TREES = trees
            odds[key] = hazards.wind(key[0], {"material": "manufactured (mobile) home" if mobile else None, "stories": 1, "tree_cover": tree}, "FL")[0]
            hazards.USE_TREES = True
        return odds[key]

    tree = [None if pd.isna(c := cover.get(i)) else float(c) for i in bg.index]
    bg["tree_cover"] = tree
    bg["expected_house"] = [r.houses * p(r.gust_mph, False, c) for r, c in zip(bg.itertuples(), tree)]
    bg["expected_mobile"] = [r.mobile_homes * p(r.gust_mph, True, c) for r, c in zip(bg.itertuples(), tree)]
    bg["expected_house_no_trees"] = [r.houses * p(r.gust_mph, False, None, False) for r in bg.itertuples()]
    bg["expected_mobile_no_trees"] = [r.mobile_homes * p(r.gust_mph, True, None, False) for r in bg.itertuples()]
    bg.index.name = "block_group"
    bg = bg.round({"lat": 5, "lon": 5, "gust_mph": 1, "expected_house": 3, "expected_mobile": 3,
                  "expected_house_no_trees": 3, "expected_mobile_no_trees": 3})
    bg.to_csv(OUT / "idalia_fema.csv")

    S = lambda g, c: float(g[f"{c}_house"].sum() + g[f"{c}_mobile"].sum())  # noqa: E731
    bands = []
    for lo, hi in BANDS:
        g = bg[(bg["gust_mph"] >= lo) & (bg["gust_mph"] < hi)]
        dry_homes = float(g["houses"].sum() + g["mobile_homes"].sum()) - S(g, "wet")
        bands.append({"from": lo, "to": hi, "block_groups": int(len(g)), "homes": int(round(dry_homes)),
                      "asked": int(S(g, "asked")), "inspected": int(S(g, "dry_inspected")),
                      "any_repair": int(S(g, "any_repair")), "floor": int(S(g, "damaged")),
                      "floor_strict": int(S(g, "damaged_strict")),
                      "floor_mobile": int(g["damaged_mobile"].sum()),
                      "landfall": round(float(g["expected_house"].sum() + g["expected_mobile"].sum()), 1),
                      "landfall_no_trees": round(float(g["expected_house_no_trees"].sum() + g["expected_mobile_no_trees"].sum()), 1),
                      "median_gust": round(float(g["gust_mph"].median()))})
    d = reg[reg["any_repair"]]
    out = {
        "made": date.today().isoformat(),
        "storm": "Idalia 2023", "disaster": f"DR-{DISASTER}",
        "why": "No house-by-house survey of Idalia was published (StEER PRJ-4123 has only a desk report), and its wind map peaks at "
               f"{pd.read_csv(RAW / 'idalia_wind.csv')['Vg_mph'].max():.0f} mph, so it checks 60 to 100 mph only.",
        "source": "OpenFEMA IndividualsAndHouseholdsProgramValidRegistrations v2 (owners), Census ACS 2018-2022 B25032 + B25077 by block group, "
                  "NIST/ARA Idalia wind map release 1; scripts/build_idalia_check.py -> eval/research/idalia_fema.csv",
        "registrations": int(len(reg)), "inspected_dry": int(reg["dry_inspected"].sum()),
        "median_repair": round(float(d["rpfvl"].median())), "median_value": round(float(reg["value"].median())),
        "mobile_share_of_floor": round(sum(b["floor_mobile"] for b in bands) / max(1, sum(b["floor"] for b in bands)), 2),
        "bar": BAR, "bar_strict": BAR_STRICT,
        "trees": (lambda t: {"homes": t["homes"], "rated": t["rated"], "script": "scripts/research_tree_risk.py"})(json.loads((ROOT / "landfall" / "history" / "tree_risk.json").read_text())) if (ROOT / "landfall" / "history" / "tree_risk.json").exists() else None,
        "bands": bands,
        "stations": [{"name": nm, "measured": g, "map": round(float(gusts(np.array([lo]), np.array([la]))[0]))} for nm, la, lo, g in STATIONS],
    }
    (OUT / "idalia_check.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"{len(reg):,} owner registrations, {out['inspected_dry']:,} inspected with no flood; median repair ${out['median_repair']:,}")
    print(f"{'gust':>8} {'homes':>7} {'floor':>6} {'strict':>6} {'landfall':>8}")
    for b in bands:
        print(f"{b['from']:>3}-{b['to']:<4} {b['homes']:>7,} {b['floor']:>6} {b['floor_strict']:>6} {b['landfall']:>8}")


if __name__ == "__main__":
    main()
