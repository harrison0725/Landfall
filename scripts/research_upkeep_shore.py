"""Is the upkeep effect real, or just neglected houses standing closer to the water?

Goal 4 of the December 2026 plan. The first check (eval/vacancy_check.md)
found that each point of neglect seen in pre-storm street photos (Cedar Key,
Aug 2023) raised a home's odds of Helene damage 1.31x, holding flood zone,
first-floor height and build era fixed. It did not hold distance to the shore
or the water that actually came, and run-down houses may sit right on the
water. This adds both:

* distance to open water, open water upwind and water within 500 m
  (eval/research/shore.csv, from scripts/shore_exposure.py), and
* the survey's own water at each building: ft above the ground and above the
  first floor (eval/research/buildings.csv),

and checks whether the neglect effect survives.

Run: python scripts/research_upkeep_shore.py   (writes eval/research/upkeep_shore.json)
     python scripts/research_upkeep_shore.py v2  (Cedar Key, Dec 14 question; upkeep_shore_v2.json)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "eval" / "research"
SIGNS = ["overgrowth", "roof", "walls", "structure", "debris"]  # openings left out: Idalia shutters (see vacancy_check.md)


CONDITION = {"Cedar Key": "cedar_key_condition_2023.csv", "Horseshoe Beach": "horseshoe_beach_condition_2023.csv"}


def table(town: str) -> pd.DataFrame:
    sys.path.insert(0, str(ROOT / "scripts"))
    import research_data

    c = pd.read_csv(ROOT / "eval" / "field" / CONDITION[town])
    c = c[c["visible"].astype(str) == "True"].copy()
    c["neglect"] = c[SIGNS].fillna(0).sum(axis=1).clip(upper=4)
    c["id"] = "H" + c["FID"].astype(str)
    # the survey's use and overall damage state (DesignSafe PRJ-6245, both towns in one file)
    raw = pd.read_csv(research_data.fetch("helene_hbck.csv"), encoding="utf-8-sig")[["FID", "occ_type", "DS_overall"]]
    raw["DS_overall"] = research_data.ds_num(raw["DS_overall"])
    c = c.merge(raw, on="FID", how="left")
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    t = t[t["town"] == town]
    c = c.merge(t[["id", "flood_zone", "year_built", "water_ft", "water_surface_ft", "first_floor_navd_ft", "ground_ft"]], on="id", how="left")
    c = c.merge(pd.read_csv(OUT / "shore.csv"), on="id", how="left")
    c["dmg"] = (c["DS_overall"] >= 2).astype(float)
    c["bad"] = (c["DS_overall"] >= 4).astype(float)
    c["above_floor"] = (c["water_surface_ft"] - c["first_floor_navd_ft"]).clip(-10, 20)
    c["log_shore"] = np.log10(c["shore_m"].clip(0, 3000) + 10)
    z = c["flood_zone"].fillna("").str.upper()
    c["VE"], c["A"] = z.str.startswith("V").astype(float), z.str.startswith("A").astype(float)
    y = c["year_built"]
    c["pre1975"], c["yr_unknown"] = ((y < 1975) & y.notna()).astype(float), y.isna().astype(float)
    return c[c["DS_overall"].notna()]


def logit(d: pd.DataFrame, y: str, cols: list[str]) -> dict:
    import statsmodels.api as sm

    d = d.dropna(subset=cols + [y])
    m = sm.Logit(d[y], sm.add_constant(d[cols].astype(float), has_constant="add")).fit(disp=0)
    ci = m.conf_int()
    k = "neglect"
    return {"buildings": int(len(d)), "neglect_or": round(math.exp(m.params[k]), 2),
            "ci95": [round(math.exp(ci.loc[k, 0]), 2), round(math.exp(ci.loc[k, 1]), 2)], "p": round(float(m.pvalues[k]), 4),
            "aic": round(float(m.aic), 1)}


def main() -> None:
    res_all = {}
    if "v2" in sys.argv[1:]:  # the Dec 14 sharper upkeep question (scripts/research_upkeep_prompt.py), Cedar Key only
        CONDITION.clear()
        CONDITION["Cedar Key"] = "cedar_key_condition_2023_v2.csv"
    for town in CONDITION:
        if (ROOT / "eval" / "field" / CONDITION[town]).exists():
            res_all[town] = one_town(table(town))
    (OUT / ("upkeep_shore_v2.json" if "v2" in sys.argv[1:] else "upkeep_shore.json")).write_text(json.dumps(res_all, indent=1))


def one_town(c: pd.DataFrame) -> dict:
    homes = c[c["occ_type"] == "RES"]
    base = ["neglect", "VE", "A", "first_floor_navd_ft", "pre1975", "yr_unknown"]
    arms = {
        "as in the first check (flood zone, first floor, era)": base,
        "+ distance to open water": base + ["log_shore"],
        "+ distance, open water upwind, water within 500 m": base + ["log_shore", "fetch_km", "water_share_500m"],
        "+ the water that came (ft above ground and above floor)": base + ["water_ft", "above_floor"],
        "+ all of the above": base + ["log_shore", "fetch_km", "water_share_500m", "water_ft", "above_floor"],
    }
    res = {"what": "homes, Helene: odds ratio of damage per neglect point (pre-storm street photos, Aug 2023), with more held fixed",
           "neglect_vs_shore": {
               "median_shore_m_by_neglect": {str(int(k)): round(float(g["shore_m"].median())) for k, g in homes.groupby("neglect") if g["shore_m"].notna().any()},
               "median_water_ft_by_neglect": {str(int(k)): round(float(g["water_ft"].median()), 1) for k, g in homes.groupby("neglect") if g["water_ft"].notna().any()},
               "homes_by_neglect": {str(int(k)): int(len(g)) for k, g in homes.groupby("neglect")}},
           "damaged_DS2": {}, "badly_damaged_DS4": {}}
    for name, cols in arms.items():
        res["damaged_DS2"][name] = logit(homes, "dmg", cols)
        res["badly_damaged_DS4"][name] = logit(homes, "bad", cols)
    print(json.dumps(res["neglect_vs_shore"]))
    for k in ("damaged_DS2", "badly_damaged_DS4"):
        print(k)
        for name, r in res[k].items():
            print(f"  {name:58s} n={r['buildings']} OR {r['neglect_or']} ({r['ci95'][0]}-{r['ci95'][1]}) p={r['p']} aic={r['aic']}")
    return res


if __name__ == "__main__":
    main()
