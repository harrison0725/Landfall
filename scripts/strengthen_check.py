"""Do the "Strengthen first" retrofits really do what the model says? (landfall/strengthen.py)

Checks two retrofit effects against the surveyed houses in eval/research/buildings.csv whose roof
damage came from wind alone (scripts/research_eval.py wind_only):

* hip roofs: at the same storm and gust band (10 mph), did hip-roof houses have fewer damaged
  roofs than gable-roof houses, and by about as much as the model's hip adjustment (odds 0.66,
  hazards.HIP_ODDS) says? Pooled over storm x gust band with the Mantel-Haenszel odds ratio, and
  for each storm alone (the 0.66 was fit on all four WiSPD storms together, so the pooled check is
  not independent of it; the storm-by-storm numbers show whether it holds in each).
* built to today's code: houses built 2002 or later against older ones, same storm and gust band,
  against the model's own change when an older house's year built is set to today.

Floors 3 ft higher can't be checked this way (it only acts on water; no survey recorded a floor
being raised). Shutters can't either (no survey recorded them).

Writes eval/research/strengthen_check.json. Run: python scripts/strengthen_check.py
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

import research_eval as re_  # noqa: E402

from landfall import hazards  # noqa: E402

hazards.USE_CALIBRATION = True  # research_eval turns it off; the app runs with it
OUT = ROOT / "eval" / "research" / "strengthen_check.json"
BAND = 10  # mph


def mh(strata: list[tuple[int, int, int, int]]) -> tuple[float, float, float] | None:
    """Mantel-Haenszel odds ratio of (a: treated damaged, b: treated not, c: control damaged,
    d: control not) over strata, with its 90% range (Robins-Breslow-Greenland)."""
    from statsmodels.stats.contingency_tables import StratifiedTable

    tabs = [np.array([[a, b], [c, d]], float) for a, b, c, d in strata if (a + b) and (c + d)]
    if not tabs:
        return None
    st = StratifiedTable(tabs)
    lo, hi = st.oddsratio_pooled_confint(alpha=0.10)
    return round(float(st.oddsratio_pooled), 2), round(float(lo), 2), round(float(hi), 2)


def shape_of(s) -> str | None:
    s = str(s).strip().lower() if isinstance(s, str) else ""
    hip, gab = "hip" in s, "gable" in s
    return "hip" if hip and not gab else "gable" if gab and not hip else None


def model_p(r, **change) -> float:
    b = {**re_.building(r), **change}
    return hazards.wind(float(r["gust_mph"]), b, r["state"])[0]


def compare(k: pd.DataFrame, treated: pd.Series, model_t, model_c) -> dict:
    """k: houses; treated: True for the retrofit side. model_t / model_c: each house's model chance
    on the retrofit side and the other side. Returns observed and model-expected counts."""
    k = k.assign(tr=treated.to_numpy(), band=(k["gust_mph"] // BAND * BAND).astype(int))
    strata, rows = [], []
    spared_obs = spared_model = 0.0
    for (ev, band), g in k.groupby(["event", "band"]):
        t_, c_ = g[g.tr], g[~g.tr]
        if not len(t_) or not len(c_):
            continue
        a, c = int(t_.obs_roof_damaged.sum()), int(c_.obs_roof_damaged.sum())
        strata.append((a, len(t_) - a, c, len(c_) - c))
        rate_c = c / len(c_)
        # the model's own ratio for these houses, applied to what the other side really had here
        mt, mc = float(np.mean(model_t(t_))), float(np.mean(model_c(t_)))
        f = (mt / (1 - mt)) / (mc / (1 - mc)) if 0 < mt < 1 and 0 < mc < 1 else 1.0
        exp_t = len(t_) * (rate_c * f / (1 - rate_c + rate_c * f))
        spared_obs += len(t_) * rate_c - a
        spared_model += len(t_) * rate_c - exp_t
        rows.append({"storm": ev, "gust_mph": f"{band}-{band + BAND}", "retrofit_houses": len(t_), "retrofit_damaged": a,
                     "other_houses": len(c_), "other_damaged": c, "model_expected_retrofit_damaged": round(exp_t, 1)})
    per_storm = {}
    for ev in sorted(k.event.unique()):
        s = [x for x, r in zip(strata, rows) if r["storm"] == ev]
        got = mh(s)
        if got:
            per_storm[ev] = {"odds_ratio": got[0], "range_90": [got[1], got[2]], "houses": sum(sum(x) for x in s)}
    o = mh(strata)
    return {"houses": int(sum(sum(x) for x in strata)), "retrofit_houses": int(sum(x[0] + x[1] for x in strata)),
            "odds_ratio_observed": o[0], "odds_ratio_range_90": [o[1], o[2]],
            "fewer_damaged_observed": round(spared_obs, 1), "fewer_damaged_model": round(spared_model, 1),
            "by_storm": per_storm, "bands": rows}


def main() -> None:
    t = re_.load()
    t = t[re_.wind_only(t) & t.obs_roof_damaged.notna().to_numpy() & t.gust_mph.notna().to_numpy()].copy()
    t["shape"] = t.roof_shape.map(shape_of)
    out = {"what": "Wind-only surveyed houses (scripts/research_eval.py wind_only), compared at the same storm and 10 mph gust band. "
                   "Odds ratios are Mantel-Haenszel over storm x gust band, with a 90% range. Model-expected counts apply the model's "
                   "own odds change for those houses to the damage rate the other side really had in the same band."}
    k = t[t["shape"].notna() & t.material.fillna("wood frame").isin(["wood frame", "masonry"])].copy()
    hip = compare(k, k["shape"] == "hip",
                  lambda g: [model_p(r, roof_shape="hip") for _, r in g.iterrows()],
                  lambda g: [model_p(r, roof_shape="gable") for _, r in g.iterrows()])
    hip["model_odds_ratio"] = hazards.HIP_ODDS
    lo, hi = hip["odds_ratio_range_90"]
    hip["agrees"] = bool(lo < 1 and lo <= hazards.HIP_ODDS <= hi)
    out["hip_roof"] = hip
    k = t[t.year_built.notna()].copy()
    new = k.year_built >= 2002
    code = compare(k, new,
                   lambda g: [model_p(r, year_built=hazards.NOW_YEAR) for _, r in g.iterrows()],
                   lambda g: [model_p(r, year_built=1990) for _, r in g.iterrows()])
    # the model's odds change for an older house rebuilt to today's code, averaged over the older houses
    old = k[~new]
    pairs = [(model_p(r, year_built=hazards.NOW_YEAR), model_p(r)) for _, r in old.iterrows()]
    lor = [math.log((a / (1 - a)) / (b / (1 - b))) for a, b in pairs if 0 < a < 1 and 0 < b < 1]
    code["model_odds_ratio"] = round(math.exp(sum(lor) / len(lor)), 2)
    lo, hi = code["odds_ratio_range_90"]
    code["agrees"] = bool(lo < 1 and lo <= code["model_odds_ratio"] <= hi)
    out["built_to_code"] = code
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    for name in ("hip_roof", "built_to_code"):
        x = out[name]
        print(f"{name}: {x['retrofit_houses']} of {x['houses']} houses; observed odds ratio {x['odds_ratio_observed']} "
              f"({x['odds_ratio_range_90'][0]}-{x['odds_ratio_range_90'][1]}), model {x['model_odds_ratio']}; "
              f"fewer damaged observed {x['fewer_damaged_observed']}, model {x['fewer_damaged_model']}; agrees={x['agrees']}")
        for ev, s in x["by_storm"].items():
            print(f"   {ev}: {s['odds_ratio']} ({s['range_90'][0]}-{s['range_90'][1]}), {s['houses']} houses")


if __name__ == "__main__":
    main()
