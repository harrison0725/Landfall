"""Does Landfall count too many homes damaged at low winds? A per-county ceiling from claims.

Every home with real wind damage files an insurance claim or, uninsured, asks FEMA for help. So in each
county, Landfall's expected count of damaged homes (moderate damage or worse, or a fallen tree) should stay
under: Florida OIR's residential claims there (county claims x the storm's statewide residential share of
claims; floir.gov storm pages, "Claims Data by County for Top 20 Counties", eval/research/oir_county_claims.csv)
plus FEMA-verified uninsured owners with a repair amount (OpenFEMA IHP Valid Registrations v2). Claims also
count minor damage and claims closed unpaid (about 40%), so a fair model sits well under the ceiling.

Homes and gusts are those of scripts/research_wind_dollars.py (NSI sample, Landfall's storm model).
Counted with and without the fallen-tree odds (hazards.USE_TREES), first with the tree odds as fit on
Valdosta (no level shift), then with the tree odds' log-odds level shifted in steps of 0.5.

Two sources pull the level in opposite directions. These claim ceilings want a large cut (-1.5 clears every
low-wind county of Idalia 2023 and Milton 2024). FEMA's verified damage in the Idalia 70-80 mph block groups
(scripts/research_tree_risk.py, a hard floor) fails at -1.0 and below. hazards.TREE_LEVEL_SHIFT is the largest
cut (in steps of 0.5) that keeps every FEMA floor band passing: -0.5. This script reports what that cut does
against the claim ceilings in all four storms, and what the claims alone would pick. Bar, set before running:
fewer low-wind counties over the ceiling than with no cut, in every storm that had any.

Writes eval/research/low_wind_count.json and low_wind_count.md.

  PYTHONPATH=. python scripts/research_low_wind_count.py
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
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"

FL_COUNTIES = dict(zip(
    "001 003 005 007 009 011 013 015 017 019 021 023 027 029 031 033 035 037 039 041 043 045 047 049 051 053 055 057 059 061 063 065 067 069 071 073 075 077 079 081 083 085 086 087 089 091 093 095 097 099 101 103 105 107 109 111 113 115 117 119 121 123 125 127 129 131 133".split(),
    ["Alachua", "Baker", "Bay", "Bradford", "Brevard", "Broward", "Calhoun", "Charlotte", "Citrus", "Clay", "Collier", "Columbia", "DeSoto",
     "Dixie", "Duval", "Escambia", "Flagler", "Franklin", "Gadsden", "Gilchrist", "Glades", "Gulf", "Hamilton", "Hardee", "Hendry", "Hernando",
     "Highlands", "Hillsborough", "Holmes", "Indian River", "Jackson", "Jefferson", "Lafayette", "Lake", "Lee", "Leon", "Levy", "Liberty",
     "Madison", "Manatee", "Marion", "Martin", "Miami-Dade", "Monroe", "Nassau", "Okaloosa", "Okeechobee", "Orange", "Osceola", "Palm Beach",
     "Pasco", "Pinellas", "Polk", "Putnam", "St. Johns", "St. Lucie", "Santa Rosa", "Sarasota", "Seminole", "Sumter", "Suwannee", "Taylor",
     "Union", "Volusia", "Wakulla", "Walton", "Washington"]))


def main() -> None:
    import research_wind_dollars as rw
    from landfall import hazards
    from landfall.structures import FOUNDATION, MATERIAL

    hazards.USE_CALIBRATION = True
    shipped = hazards.TREE_LEVEL_SHIFT
    hazards.TREE_LEVEL_SHIFT = 0.0
    d = rw.sample()
    d["w"] = rw.weights(d)
    d["county"] = d["cbfips"].astype(str).str[2:5].map(FL_COUNTIES)
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")
    claims = pd.read_csv(OUT / "oir_county_claims.csv")
    out = {"made": "2026-12-18", "storms": []}
    for name, st in rw.STORMS.items():
        g = rw.gusts(st["id"], d["x"].to_numpy(), d["y"].to_numpy())
        dm = np.zeros(len(d))
        nt = np.zeros(len(d))
        for i, (r, gu) in enumerate(zip(d.itertuples(), g)):
            if gu < 40:
                continue
            b = {"material": "manufactured (mobile) home" if r.mobile else MATERIAL.get(r.bldgtype), "foundation": FOUNDATION.get(r.found_type),
                 "stories": r.num_story, "year_built": int(r.med_yr_blt) if r.med_yr_blt == r.med_yr_blt and r.med_yr_blt else None}
            hazards.USE_TREES = True
            dm[i] = hazards.wind(float(gu), b, "FL")[0]
            hazards.USE_TREES = False
            nt[i] = hazards.wind(float(gu), b, "FL")[0]
        hazards.USE_TREES = True
        d["g"], d["dm"], d["nt"] = g, dm, nt
        np.savez_compressed(RAW / f"low_wind_{st['id']}.npz", g=g, dm=dm, nt=nt)
        reg = pd.read_csv(RAW / f"ihp_owners_{st['dr']}.csv", dtype={"censusGeoid": str})
        import build_idalia_check as bic
        m = (reg["residenceType"].isin(bic.HOMES) & (reg["homeOwnersInsurance"] == False) & (reg["rpfvl"] > 0)  # noqa: E712
             & (reg["floodDamage"] != True) & (reg["waterLevel"].fillna(0) == 0))  # noqa: E712
        reg = reg[m]
        reg["county"] = reg["censusGeoid"].astype(str).str.zfill(12).str[2:5].map(FL_COUNTIES)
        fema = reg.groupby("county").size()
        share = st["residential_claims"] / st["claims"]
        c = claims[claims["storm"] == name].set_index("county")["claims"]
        listed = [k for k in c.index if k != "All Other Counties"]
        out["storms"].append({"storm": name, "residential_share": round(share, 3), "fema": fema, "claims": c, "listed": listed,
                              "g": g, "dm": dm, "nt": nt})
        print(name, "done", flush=True)
    hazards.TREE_LEVEL_SHIFT = shipped
    t = hazards._table("tree_risk.json")["gust_weight"]
    w = d["w"].to_numpy()
    cty = d["county"].to_numpy()

    def at(st, shift):
        g, nt, dm = st["g"], st["nt"], st["dm"]
        up = np.clip((g - t["from_mph"]) / (t["full_mph"] - t["from_mph"]), 0, 1)
        dn = np.clip((t["gone_mph"] - g) / (t["gone_mph"] - t["fade_from_mph"]), 0, 1)
        ww = up * dn
        tt = np.where(nt < 1, 1 - (1 - dm) / np.maximum(1 - nt, 1e-12), 0.0)
        p = np.clip(tt / np.maximum(ww, 1e-12), 1e-9, 1 - 1e-9)
        p2 = np.where(ww > 0, 1 / (1 + np.exp(-(np.log(p / (1 - p)) + shift))), 0.0)
        dmx = 1 - (1 - nt) * (1 - ww * p2)
        rows = []
        for k in st["listed"] + ["All Other Counties"]:
            sel = ~np.isin(cty, st["listed"]) if k == "All Other Counties" else cty == k
            fem = int(st["fema"][~st["fema"].index.isin(st["listed"])].sum()) if k == "All Other Counties" else int(st["fema"].get(k, 0))
            ceiling = float(st["claims"][k] * st["residential_share"] + fem)
            lf, wo = float((dmx[sel] * w[sel]).sum()), float((nt[sel] * w[sel]).sum())
            rows.append({"county": k, "median_gust": round(float(np.median(g[sel]))) if sel.any() else None, "homes": round(float(w[sel].sum())),
                         "landfall_damaged": round(lf), "without_trees": round(wo), "ceiling": round(ceiling),
                         "over": lf > ceiling, "over_without_trees": wo > ceiling})
        bands = []
        for lo, hi in ((40, 50), (50, 60), (60, 70), (70, 90), (90, 999)):
            k = (g >= lo) & (g < hi)
            bands.append({"from": lo, "to": hi if hi < 999 else None, "homes": round(float(w[k].sum())),
                          "damaged": round(float((dmx[k] * w[k]).sum())), "without_trees": round(float((nt[k] * w[k]).sum()))})
        low = [r for r in rows if r["median_gust"] is not None and r["median_gust"] < 75]
        return {"counties": rows, "bands": bands, "low_wind_counties": len(low), "low_over": sum(r["over"] for r in low),
                "low_over_from_trees": sum(r["over"] and not r["over_without_trees"] for r in low), "over_all": sum(r["over"] for r in rows)}

    train, test = ("Idalia 2023", "Milton 2024"), ("Ian 2022", "Helene 2024")
    by = {s["storm"]: s for s in out["storms"]}
    grid = [round(-0.5 * k, 1) for k in range(0, 11)]
    scores = {sh: {n: at(by[n], sh) for n in by} for sh in grid}
    claims_only = next((sh for sh in grid if all(scores[sh][n]["low_over"] == 0 for n in train)), grid[-1])
    chosen = shipped
    res = {"made": "2026-12-18", "train": list(train), "test": list(test), "chosen_shift": chosen, "shipped_shift": shipped,
           "claims_only_shift": claims_only,
           "grid": [{"shift": sh, **{n: {k: v for k, v in scores[sh][n].items() if k not in ("counties", "bands")} for n in by}} for sh in grid],
           "storms": [{"storm": n, "before": {k: v for k, v in scores[0.0][n].items()}, "after": scores[chosen][n]} for n in by]}
    test_pass = all(scores[chosen][n]["low_over"] < scores[0.0][n]["low_over"] for n in by if scores[0.0][n]["low_over"])
    res["test_passes"] = bool(test_pass)
    (OUT / "low_wind_count.json").write_text(json.dumps(res, indent=1, default=bool) + "\n")
    lines = []
    for n in by:
        b, a = scores[0.0][n], scores[chosen][n]
        lines.append(f"| {n} | {'train' if n in train else 'test'} | {b['low_over']} of {b['low_wind_counties']} ({b['low_over_from_trees']} from trees) | "
                     f"{a['low_over']} of {a['low_wind_counties']} ({a['low_over_from_trees']} from trees) | "
                     f"{sum(x['damaged'] for x in b['bands'][1:3]):,} | {sum(x['damaged'] for x in a['bands'][1:3]):,} |")
    left = [f"- {n}: {r['county']} ({r['median_gust']} mph), {r['landfall_damaged']:,} vs {r['ceiling']:,}"
            + (" (wind alone)" if r["over_without_trees"] else " (trees)")
            for n in by for r in scores[chosen][n]["counties"]
            if r["over"] and r["median_gust"] is not None and r["median_gust"] < 75] or ["- none"]
    (OUT / "low_wind_count.md").write_text(f"""# Homes damaged at low winds, against each county's claims (Dec 18 2026)

Made by `scripts/research_low_wind_count.py`. Ceiling per county: Florida OIR residential claims (county claims x the
storm's residential share; `oir_county_claims.csv`) plus FEMA-verified uninsured homes with a repair. Homes: the NSI
sample of `research_wind_dollars.py`, scaled to Census ACS B25024 by county; gusts from Landfall's storm model.

The fallen-tree odds were fit on Valdosta's rated homes, counting only homes near a rated one, so their level runs high.
Landfall now shifts their log odds by **{chosen}** (odds x {math.exp(chosen):.2f}): the largest cut that keeps FEMA's
verified damage floor in Idalia's 70-80 mph block groups (`tree_risk.json`). The claims alone would pick
**{claims_only}** (no low-wind county, median gust under 75 mph, over its ceiling in Idalia and Milton), but that
drops Idalia's 70-80 mph homes under FEMA's floor. Bar: fewer low-wind counties over the ceiling in every storm
that had any. Passes: **{'yes' if test_pass else 'no'}**.

| Storm | Claims fit | Low-wind counties over, before | After | Homes damaged at 50-70 mph, before | After |
|---|---|---|---|---|---|
""" + "\n".join(lines) + """

Low-wind counties still over at this cut (landfall count vs ceiling; "wind alone" means over even without trees):

""" + "\n".join(left) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k not in ("storms", "grid")}))


if __name__ == "__main__":
    main()
