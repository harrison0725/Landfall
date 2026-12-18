"""Can Landfall rank houses better than Hazus? (goal 4, Dec 21-27 2026)

The Proof tab's fair test (leave one surveyed place out, scripts/build_evidence.py) gives
Landfall's wind odds a held-out area under the curve (AUC) of 0.714 for roof damage, against
0.721 for plain Hazus: the survey correction fixes how many houses are damaged but barely
changes which ones, because it is a smooth function of Hazus's own chance plus build era.

Here extra facts about each house are added on top of the site's fair odds, each fit only on
the other places and scored on the place left out (logit p = logit p_fair + terms):

  A. roof shape and roof cover, where a survey recorded them (WiSPD houses; else 0)
  B. distance from the coast (log of 1 + miles)
  C. two stories or more
  D. the house's value against its place's median (log ratio; missing = 0, with a flag)
  E. all of A-D

Bar, set before running: a held-out pooled AUC above 0.72 and above Hazus (0.721), with
held-out log loss no worse than the site's fair odds. Also reported: the AUC inside each place
(gust varies less there, so it shows whether houses are ranked, not storms).

Writes eval/research/rank.json.

  PYTHONPATH=. python scripts/research_rank.py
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

import build_evidence as be  # noqa: E402
import research_eval as re_  # noqa: E402

OUT = ROOT / "eval" / "research"
BAR_AUC = 0.72


def features(d: pd.DataFrame) -> dict[str, pd.DataFrame]:
    s = d["roof_shape"].astype(str).str.lower()
    hip = np.where(s.str.contains("hip") & s.str.contains("gable"), 0.5, np.where(s.str.contains("hip"), 1.0, 0.0))
    shape_known = s.str.contains("hip|gable").astype(float)
    c = d["roof_cover"].astype(str).str.lower()
    cover = pd.DataFrame({"tile": c.str.contains("tile").astype(float), "metal": c.str.contains("metal").astype(float),
                          "three_tab": c.str.contains("3-tab").astype(float)})
    v = np.log(d["value"].where(d["value"] > 0))
    rel = (v - v.groupby(d["place"]).transform("median"))
    A = pd.DataFrame({"hip": hip * shape_known, "shape_known": shape_known}, index=d.index).join(cover.set_index(d.index))
    B = pd.DataFrame({"coast": np.log1p(d["coast_miles"])}, index=d.index)
    C = pd.DataFrame({"two_plus": (d["stories"] >= 2).astype(float)}, index=d.index)
    D = pd.DataFrame({"value_rel": rel.fillna(0), "value_missing": rel.isna().astype(float)}, index=d.index)
    return {"A roof shape + cover": A, "B coast distance": B, "C stories": C, "D value vs place": D,
            "E all": pd.concat([A, B, C, D], axis=1)}


def lopo(d: pd.DataFrame, base: pd.Series, X: pd.DataFrame) -> pd.Series:
    import statsmodels.api as sm

    y = d["obs_roof_damaged"].astype(float)
    off = re_._logit(base)
    out = pd.Series(index=d.index, dtype=float)
    for place in d["place"].unique():
        tr, te = d["place"] != place, d["place"] == place
        Xt = X[tr].loc[:, X[tr].std() > 0]
        m = sm.GLM(y[tr], Xt, family=sm.families.Binomial(), offset=off[tr]).fit()
        out[te] = 1 / (1 + np.exp(-(off[te] + X.loc[te, Xt.columns] @ m.params)))
    return out


def within(d: pd.DataFrame, p: pd.Series) -> float:
    """Average AUC inside each place, weighted by houses."""
    r = [(len(g), re_.auc(g["obs_roof_damaged"], p[g.index])) for _, g in d.groupby("place") if g["obs_roof_damaged"].nunique() == 2]
    return round(float(sum(n * a for n, a in r) / sum(n for n, _ in r)), 3)


def main() -> None:
    t = re_.load()
    d = t[be.wind_only(t)].copy()
    d["p_fair"] = be.fair_odds(d)
    d["p_hazus"] = [be.odds(r["gust_mph"], be.building(r), r["state"], False) for _, r in d.iterrows()]
    y = d["obs_roof_damaged"]
    score = lambda p: {"auc": round(re_.auc(y, p), 3), "logloss": round(re_.logloss(y, p), 4), "auc_within_places": within(d, p)}  # noqa: E731
    out = {"houses": len(d), "found": int(y.sum()), "bar": f"held-out AUC > {BAR_AUC} and > Hazus, log loss no worse than fair",
           "hazus": score(d["p_hazus"]), "landfall_fair": score(d["p_fair"]), "candidates": {}}
    for name, X in features(d).items():
        p = lopo(d, d["p_fair"], X)
        s = score(p)
        s["passes"] = bool(s["auc"] > BAR_AUC and s["auc"] > out["hazus"]["auc"] and s["logloss"] <= out["landfall_fair"]["logloss"])
        if s["passes"]:  # how sure: resample houses inside each place, 300 times
            rng, diffs = np.random.default_rng(0), []
            for _ in range(300):
                i = np.concatenate([rng.choice(g, len(g)) for g in d.groupby("place").indices.values()])
                yy = y.to_numpy()[i]
                diffs.append(re_.auc(yy, p.to_numpy()[i]) - re_.auc(yy, d["p_hazus"].to_numpy()[i]))
            s["auc_minus_hazus_90"] = [round(float(np.percentile(diffs, 5)), 3), round(float(np.percentile(diffs, 95)), 3)]
        out["candidates"][name] = s
        print(name, s, flush=True)
    (OUT / "rank.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
