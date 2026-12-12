"""Does distance to the shore explain why water damage runs high in one town and low in another?

Goal 5 of the December 2026 plan. With the water damage model fit on the
other towns, it predicted 1.75x the water-damaged buildings the survey found
in Cedar Key and 0.72x in Horseshoe Beach. One idea: the same depth does more
harm right on open water, where waves ride on top of the surge, than behind
other buildings or a few streets inland. This measures, for every surveyed
building in the three towns where the survey measured the water (Cedar Key and
Horseshoe Beach after Helene, Fort Myers Beach after Ian), how far it stands
from open water and how much open water lies upwind of it
(scripts/shore_exposure.py, USGS 3DEP ground heights), adds those to the water
damage model, and checks each town held out: fit on the other two, predicted
on it.

Water damage here is the survey's walls/floors or foundation damage (DS2+;
DS4+ for badly damaged), as in scripts/research_eval.py fit_water.

Run: python scripts/research_shore_test.py   (needs eval/research/shore.csv;
writes eval/research/shore_test.json)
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

import research_eval as re_  # noqa: E402

OUT = ROOT / "eval" / "research"
TOWNS = ("Cedar Key", "Horseshoe Beach", "Fort Myers Beach")


def features(d: pd.DataFrame, extra: tuple[str, ...]) -> np.ndarray:
    import statsmodels.api as sm

    new, mid = re_._era(d["year_built"])
    cols = [d["above_floor_ft"].clip(-10, 20), d["water_ft"].clip(0, 25),
            d["flood_zone"].fillna("").str.upper().str.startswith("V").astype(float), new, mid]
    for e in extra:
        if e == "log_shore":
            cols.append(np.log10(d["shore_m"].clip(0, 3000) + 10))
        elif e == "fetch_km":
            cols.append(d["fetch_km"])
        elif e == "water_share":
            cols.append(d["water_share_500m"])
    return sm.add_constant(np.column_stack(cols), has_constant="add")


def main() -> None:
    import statsmodels.api as sm

    t = re_.load()
    s = pd.read_csv(OUT / "shore.csv")
    t["id"] = t["id"].astype(str)
    s["id"] = s["id"].astype(str)
    t = t.merge(s, on="id", how="left")
    t["town_"] = t["town"].astype(str).str.strip()
    d = t[t["town_"].isin(TOWNS) & t["above_floor_ft"].notna() & t["water_ft"].notna()
          & t[["obs_walls", "obs_foundation"]].notna().any(axis=1) & t["shore_m"].notna()].copy()
    res: dict = {"what": "water damage model held out by town (fit on the other two), with and without distance to open water",
                 "buildings": {k: int(v) for k, v in d["town_"].value_counts().items()},
                 "shore_m_median": {k: round(float(g["shore_m"].median())) for k, g in d.groupby("town_")},
                 "fetch_km_median": {k: round(float(g["fetch_km"].median()), 2) for k, g in d.groupby("town_")},
                 "water_ft_median": {k: round(float(g["water_ft"].median()), 1) for k, g in d.groupby("town_")},
                 "models": {}}
    arms = {"as now": (), "+ distance to shore": ("log_shore",), "+ open water upwind": ("fetch_km",),
            "+ water within 500 m": ("water_share",), "+ all three": ("log_shore", "fetch_km", "water_share")}
    for name, extra in arms.items():
        arm = {}
        for key, col in (("damaged", "obs_water_d"), ("severe", "obs_water_s")):
            per = {}
            for held in TOWNS:
                tr, te = d[d["town_"] != held], d[d["town_"] == held]
                m = sm.Logit(tr[col].astype(float), features(tr, extra)).fit(disp=0)
                p = np.asarray(m.predict(features(te, extra)))
                y = te[col].astype(float).to_numpy()
                per[held] = {"found": int(y.sum()), "predicted": round(float(p.sum()), 1), "ratio": round(float(p.sum() / max(y.sum(), 1)), 2),
                             "auc": round(re_.auc(y, p), 3), "logloss": round(re_.logloss(y, p), 4)}
            # the same terms fit on all three towns: what the extra terms do, with their p-values
            full = sm.Logit(d[col].astype(float), features(d, extra)).fit(disp=0)
            per["fit on all three"] = {"coef": [round(float(v), 4) for v in full.params], "p": [round(float(v), 4) for v in full.pvalues],
                                       "aic": round(float(full.aic), 1)}
            arm[key] = per
        res["models"][name] = arm
    (OUT / "shore_test.json").write_text(json.dumps(res, indent=1))
    for name, arm in res["models"].items():
        print(name, {h: arm["damaged"][h]["ratio"] for h in TOWNS}, "severe", {h: arm["severe"][h]["ratio"] for h in TOWNS},
              "aic", arm["damaged"]["fit on all three"]["aic"])


if __name__ == "__main__":
    main()
