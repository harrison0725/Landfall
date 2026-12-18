"""Are Landfall's wind repair dollars about right? Idalia 2023 against what was really paid.

Landfall's repair dollars were raised 1.25x on December 17 (the structure inventory's
depreciated value to full rebuild cost, measured on flood insurance policies), and that was
checked only for water. Idalia's wind damage has two public dollar records:

  * Florida's Office of Insurance Regulation (OIR) Idalia data call
    (https://floir.gov/home/idalia, data as of November 16, 2023): $309,530,946 estimated
    insured losses, all lines, statewide; 25,047 claims, 17,005 of them residential property;
    claims by county for the top 20 counties (no dollars by county).
  * FEMA's verified repairs (OpenFEMA IHP Valid Registrations v2, DR-4734, owners), for
    owners without homeowners insurance (insured owners are left to their insurer), inspected,
    no flood damage.

The hardest-hit inland counties are Taylor, Madison, Suwannee, Lafayette, Dixie, Hamilton and
Columbia (OIR claims for each). Homeowners policies don't cover flood, and these counties are
inland or mostly so, so their insured residential losses are wind.

Landfall's side: every house and mobile home (NSI RES1, RES2) in those 7 counties, gust from the
NIST/ARA Idalia map at the house, hazards.wind's repair share x hazards.rebuild_value.

Real dollars are bracketed:
  low  = OIR losses x (the 7 counties' share of claims) x (residential share of claims), i.e. the
         same dollars per claim everywhere; plus FEMA's verified repairs for uninsured owners
  high = all of OIR's statewide losses; plus the same FEMA repairs
The bar, set before running: Landfall's total within 2x of the bracket (at least half the low
end, at most twice the high end). Writes eval/research/idalia_dollars.json and
idalia_dollars_county.csv.

  PYTHONPATH=. python scripts/research_idalia_dollars.py
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
OIR_LOSSES = 309_530_946  # all lines, statewide, Nov 16 2023
OIR_CLAIMS, OIR_RESIDENTIAL = 25_047, 17_005
# OIR claims reported by county (all lines), and county FIPS
COUNTIES = {"Suwannee": ("121", 3024), "Taylor": ("123", 2898), "Madison": ("079", 1727), "Hamilton": ("047", 962),
            "Columbia": ("023", 832), "Lafayette": ("067", 611), "Dixie": ("029", 601)}
BBOX = (-84.05, 29.30, -82.40, 30.70)  # covers the 7 counties
TILE = 0.2


def nsi() -> pd.DataFrame:
    p = RAW / "idalia_nsi_7_counties.csv"
    if p.exists():
        return pd.read_csv(p, dtype={"cbfips": str})
    from landfall.structures import _query

    w, s, e, n = BBOX
    tiles = [(x, y, round(x + TILE, 4), round(y + TILE, 4)) for x in np.arange(w, e, TILE) for y in np.arange(s, n, TILE)]
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(lambda b: _query(b, timeout=180), tiles))
    keep = ("fd_id", "x", "y", "cbfips", "occtype", "bldgtype", "found_type", "num_story", "med_yr_blt", "val_struct", "sqft")
    d = pd.DataFrame([{k: q.get(k) for k in keep} for g in got for q in g]).drop_duplicates("fd_id")
    d["cbfips"] = d["cbfips"].astype(str)
    fips = {"12" + f for f, _ in COUNTIES.values()}
    d = d[d["cbfips"].str[:5].isin(fips) & d["occtype"].astype(str).str.startswith(("RES1", "RES2"))]
    RAW.mkdir(parents=True, exist_ok=True)
    d.to_csv(p, index=False)
    return d


def main() -> None:
    import build_idalia_check as bic
    from landfall import hazards
    from landfall.structures import FOUNDATION, MATERIAL

    hazards.USE_CALIBRATION = True
    d = nsi()
    d["gust_mph"] = bic.gusts(d["x"].to_numpy(), d["y"].to_numpy())
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")

    def one(r) -> tuple[float, float]:
        b = {"material": "manufactured (mobile) home" if r.mobile else MATERIAL.get(r.bldgtype), "foundation": FOUNDATION.get(r.found_type),
             "stories": r.num_story, "year_built": int(r.med_yr_blt) if r.med_yr_blt == r.med_yr_blt and r.med_yr_blt else None}
        dmg, _sev, loss = hazards.wind(float(r.gust_mph), b, "FL")
        return dmg, loss

    res = [one(r) for r in d.itertuples()]
    d["p_damaged"] = [x[0] for x in res]
    d["repair_share"] = [x[1] for x in res]
    d["rebuild"] = [hazards.rebuild_value(v) or 0 for v in d["val_struct"]]
    d["repairs"] = d["repair_share"] * d["rebuild"]
    d["county"] = d["cbfips"].str[2:5].map({f: c for c, (f, _) in COUNTIES.items()})

    reg = bic.fema()
    reg["cty"] = reg["censusGeoid"].astype(str).str[2:5]
    uninsured = reg[reg["cty"].isin([f for f, _ in COUNTIES.values()]) & reg["residenceType"].isin(bic.HOMES)
                    & (reg["inspnReturned"] == True) & (reg["homeOwnersInsurance"] == False)  # noqa: E712
                    & (reg["floodDamage"] != True) & (reg["waterLevel"].fillna(0) == 0)]  # noqa: E712
    fema_by = uninsured.groupby("cty")["rpfvl"].agg(["sum", "count", lambda s: int((s > 0).sum())])
    fema_by.columns = ["fema_repairs", "fema_inspected", "fema_paid_homes"]

    claims7 = sum(c for _, c in COUNTIES.values())
    rows = []
    for c, (f, claims) in COUNTIES.items():
        g = d[d["county"] == c]
        fb = fema_by.loc[f] if f in fema_by.index else pd.Series({"fema_repairs": 0, "fema_inspected": 0, "fema_paid_homes": 0})
        rows.append({"county": c, "homes": len(g), "mobile_homes": int(g["mobile"].sum()), "gust_median": round(float(g["gust_mph"].median()), 1),
                     "gust_max": round(float(g["gust_mph"].max()), 1), "landfall_damaged": round(float(g["p_damaged"].sum()), 1),
                     "landfall_repairs": round(float(g["repairs"].sum())), "rebuild_value": round(float(g["rebuild"].sum())),
                     "oir_claims_all_lines": claims, "oir_residential_claims_est": round(claims * OIR_RESIDENTIAL / OIR_CLAIMS),
                     "oir_losses_low": round(OIR_LOSSES * claims / OIR_CLAIMS * OIR_RESIDENTIAL / OIR_CLAIMS),
                     "fema_uninsured_repairs": round(float(fb["fema_repairs"])), "fema_uninsured_inspected": int(fb["fema_inspected"]),
                     "fema_uninsured_paid_homes": int(fb["fema_paid_homes"])})
    t = pd.DataFrame(rows)
    # homes that filed a residential claim or got FEMA repair money: an upper count of homes
    # with any wind damage (about 40% of OIR claims closed with no payment)
    t["homes_with_claim_or_fema"] = t["oir_residential_claims_est"] + t["fema_uninsured_paid_homes"]
    t["landfall_to_low"] = (t["landfall_repairs"] / (t["oir_losses_low"] + t["fema_uninsured_repairs"])).round(2)
    t.to_csv(OUT / "idalia_dollars_county.csv", index=False)
    fema_total = int(t["fema_uninsured_repairs"].sum())
    low = int(t["oir_losses_low"].sum()) + fema_total
    high = OIR_LOSSES + fema_total
    lf = int(t["landfall_repairs"].sum())
    bands = []
    for lo, hi in ((60, 70), (70, 80), (80, 90), (90, 100)):
        g = d[(d["gust_mph"] >= lo) & (d["gust_mph"] < hi)]
        bands.append({"from": lo, "to": hi, "homes": len(g), "landfall_damaged": round(float(g["p_damaged"].sum()), 1),
                      "landfall_repairs": round(float(g["repairs"].sum())), "per_damaged_home": round(float(g["repairs"].sum() / g["p_damaged"].sum())) if g["p_damaged"].sum() >= 5 else None})
    out = {
        "made": "2026-12-17", "storm": "Idalia 2023", "counties": list(COUNTIES),
        "sources": {"oir": "https://floir.gov/home/idalia (data as of 2023-11-16)", "fema": "OpenFEMA IHP Valid Registrations v2, DR-4734",
                    "buildings": "USACE NSI (RES1, RES2)", "wind": "NIST/ARA Idalia wind field, release 1"},
        "landfall": {"homes": len(d), "damaged": round(float(d["p_damaged"].sum())), "repairs": lf,
                     "repairs_without_value_factor": round(lf / hazards.rebuild_factor()), "rebuild_value": int(d["rebuild"].sum())},
        "real": {"oir_low": int(t["oir_losses_low"].sum()), "oir_high": OIR_LOSSES, "fema_uninsured": fema_total, "low": low, "high": high,
                 "oir_claims_7_counties": claims7, "oir_residential_claims_est": int(t["oir_residential_claims_est"].sum()),
                 "homes_with_claim_or_fema": int(t["homes_with_claim_or_fema"].sum())},
        "counties_over_2x_low": [r.county for r in t.itertuples() if r.landfall_to_low > 2],
        "ratio_to_low": round(lf / low, 2), "ratio_to_high": round(lf / high, 2),
        "bar": "Landfall within 2x of the bracket: at least half the low end, at most twice the high end",
        "passes": bool(lf >= low / 2 and lf <= 2 * high),
        "bands": bands,
    }
    (OUT / "idalia_dollars.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    print(t.to_string())


if __name__ == "__main__":
    main()
