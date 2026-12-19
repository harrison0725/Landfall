"""Homes people can't live in after a hurricane: the rule, and a check on four Florida storms.

Rule (landfall/displaced.py): the share of homes in an area that can't be lived in follows the area's mean repair
share (repair cost / rebuild cost), F(x) = 2 x^1.6 / (1 + x^2.6) for single-family homes: the fit to Hazus's
uninhabitable-unit function in Shakya, Bhowmik, Pang et al., "A Framework for Estimating Hurricane-Induced Housing
Demand" (Clemson University; NSF Public Access Repository, par.nsf.gov/servlets/purl/10648061), eq. 5. Applied per
Census tract, as there.

Check: the NSI sample of research_wind_dollars.py (scaled to Census county counts), Landfall's gusts and wind repair
share per home (hazards.wind), F on each tract's mean, summed. Against:
  floor   = homeowners FEMA inspected after the storm whose home it found unlivable (eligible for FEMA rental help,
            or destroyed), with no flood damage (OpenFEMA IHP Valid Registrations v2). Only owners who applied, so low.
  ceiling = homes really damaged: Florida OIR residential claims paid + FEMA-verified uninsured homes (as in
            research_tree_florida.py; top-20 counties and the rest, statewide). A home that can't be lived in is damaged.
Bar, set before running: floor <= Landfall <= ceiling statewide in each of the four storms.

Writes eval/research/uninhabitable.json and uninhabitable.md.

  PYTHONPATH=. python scripts/research_uninhabitable.py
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
OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"


def fema_unlivable(dr: int) -> tuple[int, pd.Series]:
    import build_idalia_check as bic
    from research_low_wind_count import FL_COUNTIES

    r = pd.read_csv(RAW / f"ihp_owners_hab_{dr}.csv", dtype={"censusGeoid": str}, low_memory=False)
    m = (r["residenceType"].isin(bic.HOMES) & (r["inspnReturned"] == True)  # noqa: E712
         & ((r["rentalAssistanceEligible"] == True) | (r["destroyed"] == True))  # noqa: E712
         & (r["floodDamage"] != True) & (r["waterLevel"].fillna(0) == 0))  # noqa: E712
    r = r[m]
    return int(len(r)), r["censusGeoid"].astype(str).str.zfill(12).str[2:5].map(FL_COUNTIES).value_counts()


def main() -> None:
    import research_wind_dollars as rw
    from landfall import displaced, hazards
    from landfall.structures import FOUNDATION, MATERIAL
    from research_low_wind_count import FL_COUNTIES

    hazards.USE_CALIBRATION = True
    d = rw.sample()
    d["w"] = rw.weights(d)
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")
    d["tract"] = d["cbfips"].astype(str).str[:11]
    d["county"] = d["cbfips"].astype(str).str[2:5].map(FL_COUNTIES)
    claims = pd.read_csv(OUT / "oir_county_claims.csv")
    res = {"made": "2026-12-18", "rule": displaced.SOURCE, "storms": []}
    for name, st in rw.STORMS.items():
        p = RAW / f"uninhabitable_{st['id']}.npy"
        if p.exists():
            loss = np.load(p)
        else:
            g = rw.gusts(st["id"], d["x"].to_numpy(), d["y"].to_numpy())
            loss = np.zeros(len(d))
            for i, (r, gu) in enumerate(zip(d.itertuples(), g)):
                if gu < 40:
                    continue
                b = {"material": "manufactured (mobile) home" if r.mobile else MATERIAL.get(r.bldgtype), "foundation": FOUNDATION.get(r.found_type),
                     "stories": r.num_story, "year_built": int(r.med_yr_blt) if r.med_yr_blt == r.med_yr_blt and r.med_yr_blt else None}
                loss[i] = hazards.wind(float(gu), b, "FL")[2]
            np.save(p, loss)
        d["loss"] = loss
        t = d.groupby("tract").apply(lambda x: pd.Series({"homes": x["w"].sum(), "x": np.average(x["loss"], weights=x["w"]),
                                                          "county": x["county"].iloc[0]}), include_groups=False)
        t["u"] = t["homes"] * displaced.share(t["x"].to_numpy())
        lf = float(t["u"].sum())
        floor, by_cty = fema_unlivable(st["dr"])
        c = claims[claims["storm"] == name]
        share = st["residential_claims"] / st["claims"]
        paid_res = float((c["open_paid"] + c["closed_paid"]).sum()) * share
        reg = pd.read_csv(RAW / f"ihp_owners_{st['dr']}.csv", dtype={"censusGeoid": str})
        import build_idalia_check as bic
        unins = int((reg["residenceType"].isin(bic.HOMES) & (reg["homeOwnersInsurance"] == False) & (reg["rpfvl"] > 0)  # noqa: E712
                     & (reg["floodDamage"] != True) & (reg["waterLevel"].fillna(0) == 0)).sum())  # noqa: E712
        ceiling = paid_res + unins
        lc = t.groupby("county")["u"].sum()
        top = [{"county": k, "landfall": round(float(lc.get(k, 0))), "fema_floor": int(v)} for k, v in by_cty.head(8).items()]
        res["storms"].append({"storm": name, "landfall": round(lf), "fema_floor": floor, "ceiling": round(ceiling),
                              "passes": bool(floor <= lf <= ceiling), "counties": top})
        print(name, round(lf), floor, round(ceiling), flush=True)
    res["passes"] = all(s["passes"] for s in res["storms"])
    (OUT / "uninhabitable.json").write_text(json.dumps(res, indent=1) + "\n")
    md = ["# Homes people can't live in, checked on four Florida storms (Dec 18 2026)", "",
          "Made by `scripts/research_uninhabitable.py`. Rule: `landfall/displaced.py` (" + displaced.SOURCE + ").",
          "Landfall: wind repairs only (no surge or rain), the NSI sample scaled to Census counts, Landfall's gusts.",
          "Floor: homeowners FEMA inspected and found unlivable (rental help or destroyed), no flood damage. Ceiling: homes",
          f"damaged (OIR residential claims paid + FEMA-verified uninsured). Bar: floor <= Landfall <= ceiling. Passes: **{'yes' if res['passes'] else 'no'}**.", "",
          "| Storm | FEMA floor | Landfall | Ceiling | Inside |", "|---|---|---|---|---|"]
    md += [f"| {s['storm']} | {s['fema_floor']:,} | {s['landfall']:,} | {s['ceiling']:,} | {'yes' if s['passes'] else 'no'} |" for s in res["storms"]]
    md += ["", "Counties with the most FEMA-found unlivable homes (FEMA / Landfall):", ""]
    md += [f"- {s['storm']}: " + ", ".join(f"{x['county']} {x['fema_floor']:,} / {x['landfall']:,}" for x in s["counties"]) for s in res["storms"]]
    (OUT / "uninhabitable.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
