"""Teach the model where building facts matter (goal 1, Dec 14-20 2026).

Step 1 (scripts/research_facts_test.py) found that better walls and
foundation facts changed nothing, because the model barely uses them: the
wind part is Hazus recalibrated on build era alone, the water part sees the
foundation only through the spread of first-floor heights. Here the model
gets a handful of terms where the engineering says facts should matter, fit
on every survey with facts, leave one place out (v3):

wind  logit p = a + b logit(Hazus) + era + wood frame built before 1976
      (manufactured homes left out: only 10 in the wind-only set, all undamaged)
water logit p = (v2's terms: ft above floor, ft above ground, V zone, era)
                + manufactured home + wood frame + short foundation (crawlspace, piers)
                + at-grade foundation (slab, fill, basement)    [tall = piles, solid wall]

Fit with a light ridge penalty (C = 1 on standardized terms) so a rare fact
(100 manufactured homes) can't run off to infinity in one fold.

It runs v2 and v3 with each source of facts (database, AI street reads, live
database, inspectors) and scores them on the buildings the AI read and on all
buildings, per place, with a paired bootstrap. Success (from the plan):
v3 with the AI's facts scores lower log loss than v3 with the database's.
Writes eval/research/facts_matter.json.

Run: python scripts/research_facts_matter.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import research_eval as re_  # noqa: E402
import research_facts_test as ft  # noqa: E402

OUT = ROOT / "eval" / "research"
RNG = np.random.default_rng(20261214)
AT_GRADE, SHORT = {"slab", "fill", "basement"}, {"crawlspace", "piers"}


def facts(t: pd.DataFrame) -> pd.DataFrame:
    m, f = t["material"].fillna(""), t["foundation"].fillna("")
    y = t["year_built"].fillna(0)
    return pd.DataFrame({
        "man": (m == "manufactured (mobile) home").astype(float),
        "oldwood": ((m == "wood frame") & (y > 0) & (y < 1976)).astype(float),
        "wood": (m == "wood frame").astype(float),
        "short": f.isin(SHORT).astype(float),
        "grade": f.isin(AT_GRADE).astype(float),
    }, index=t.index)


def _fit(X: np.ndarray, y: np.ndarray):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    s = StandardScaler().fit(X)
    s.scale_[s.scale_ == 0] = 1.0
    m = LogisticRegression(C=1.0, max_iter=2000).fit(s.transform(X), y)
    return s, m


def _p(model, X: np.ndarray) -> np.ndarray:
    s, m = model
    return m.predict_proba(s.transform(X))[:, 1]


WIND_TERMS = ["oldwood"]  # manufactured homes: only 10 in the wind-only set, all undamaged: too few to fit
WATER_TERMS = ["man", "wood", "short", "grade"]


def wind_X(p_hz, year, F: pd.DataFrame) -> np.ndarray:
    new, mid = re_._era(year)
    return np.c_[re_._logit(p_hz), new, mid, F[WIND_TERMS].to_numpy()]


def water_X(above, agl, v, year, F: pd.DataFrame) -> np.ndarray:
    new, mid = re_._era(year)
    return np.c_[np.clip(above, -10, 20), np.clip(agl, 0, 25), v, new, mid, F[WATER_TERMS].to_numpy()]


class Fits3:
    """v3's models for one held-out place, fit on every other place."""

    def __init__(self, t: pd.DataFrame, F: pd.DataFrame, held: str, hz):
        tr = (t["place"] != held).to_numpy()
        wo = re_.wind_only(t) & tr & t["obs_roof_damaged"].notna().to_numpy()
        yb = t["year_built"].to_numpy()
        self.wind_d = _fit(wind_X(hz[0][wo], yb[wo], F[wo]), t["obs_roof_damaged"].to_numpy()[wo].astype(float))
        ds = t[tr & t["place"].isin(re_.DS_PLACES).to_numpy()]
        d = ds[ds["above_floor_ft"].notna() & ds[["obs_walls", "obs_foundation"]].notna().any(axis=1) & ds["water_ft"].notna()]
        v = d["flood_zone"].fillna("").str.upper().str.startswith("V").astype(float)
        self.water_d = _fit(water_X(d["above_floor_ft"], d["water_ft"], v, d["year_built"], F.loc[d.index]), d["obs_water_d"].astype(float).to_numpy())
        self.floors = re_.fit_floors(ds)


def run3(t: pd.DataFrame, F: pd.DataFrame, fits: dict, hz) -> np.ndarray:
    """Chance each building is damaged (wind or water), v3."""
    p = np.zeros(len(t))
    yb = t["year_built"].to_numpy()
    for place in dict.fromkeys(t["place"]):
        m = (t["place"] == place).to_numpy()
        f = fits[place]
        wd = _p(f.wind_d, wind_X(hz[0][m], yb[m], F[m]))
        g = t[m]
        fd = np.zeros(m.sum())
        for i, (idx, r) in enumerate(g.iterrows()):
            x = r["water_ft"]
            if not (x == x) or x <= 0:
                continue
            fl = np.array(f.floors.get(r["foundation"] if isinstance(r["foundation"], str) else "", f.floors["any"]) or f.floors["any"])
            v = float(str(r["flood_zone"] or "").upper().startswith("V")) if isinstance(r["flood_zone"], str) else 0.0
            n = len(fl)
            X = water_X(x - fl, np.full(n, x), np.full(n, v), np.full(n, r["year_built"]), pd.DataFrame([F.loc[idx]] * n))
            fd[i] = float(np.mean(_p(f.water_d, X)))
        p[m] = 1 - (1 - wd) * (1 - fd)
    return p


def coefs(t: pd.DataFrame, F: pd.DataFrame, hz) -> dict:
    """The terms fit on every place (inspectors' facts where known): odds ratios per fact."""
    f = Fits3.__new__(Fits3)
    Fits3.__init__(f, t.assign(place=t["place"]), F, "__none__", hz)
    out = {}
    for name, model, terms, base in (("wind", f.wind_d, WIND_TERMS, 3), ("water", f.water_d, WATER_TERMS, 5)):
        s, m = model
        b = m.coef_[0] / s.scale_
        out[name] = {k: round(float(np.exp(b[base + i])), 2) for i, k in enumerate(terms)}
    return out


def score(y, p, base, mask) -> dict:
    ym, q, b = y[mask], p[mask], base[mask]
    ok = ~np.isnan(ym)
    ym, q, b = ym[ok], q[ok], b[ok]
    dl = []
    for _ in range(1000):
        i = RNG.integers(0, len(ym), len(ym))
        dl.append(re_.logloss(ym[i], q[i]) - re_.logloss(ym[i], b[i]))
    return {"logloss": round(re_.logloss(ym, q), 4), "auc": round(re_.auc(ym, q), 3), "predicted": round(float(q.sum()), 1),
            "vs_v3_database": round(re_.logloss(ym, q) - re_.logloss(ym, b), 4),
            "vs_v3_database_90": [round(float(np.percentile(dl, 5)), 4), round(float(np.percentile(dl, 95)), 4)]}


def main() -> None:
    t = re_.load()
    sf = pd.read_csv(OUT / "street_facts.csv", dtype={"id": str})
    sf = sf[sf["visible"]]
    tables = {"database": t, "AI": ft.with_ai(t, sf), "live database": ft.live_nsi(t, set(sf["id"])), "inspectors": ft.with_inspectors(t)}
    tables = {k: v.set_index(t.index) for k, v in tables.items()}
    y = t["obs_damaged"].to_numpy(float)
    preds = {}
    for name, tab in tables.items():
        hz = re_.hazus_wind(tab)
        F = facts(tab)
        f2 = {pl: re_.Fits(tab, pl, hz) for pl in dict.fromkeys(t["place"])}
        preds[f"v2 {name}"] = re_.run(tab, "v2", f2, hz=hz)["p_d"].to_numpy(float)
        f3 = {pl: Fits3(tab, F, pl, hz) for pl in dict.fromkeys(t["place"])}
        preds[f"v3 {name}"] = run3(tab, F, f3, hz)
        print("done", name, flush=True)
    read = t["id"].isin(sf["id"]).to_numpy()
    base = preds["v3 database"]
    res = {"what": __doc__.split("\n\n")[1], "buildings": int(len(t)), "ai_read": int(read.sum())}
    for label, mask in (("on buildings the AI read", read), ("all buildings", np.ones(len(t), bool))):
        res[label] = {name: score(y, p, base, mask) for name, p in preds.items()}
    res["by place, AI-read buildings"] = {}
    for pl in dict.fromkeys(t["place"]):
        m = read & (t["place"] == pl).to_numpy()
        if m.sum() >= 15:
            res["by place, AI-read buildings"][pl] = {"buildings": int(m.sum()), **{n: round(re_.logloss(y[m], p[m]), 4) for n, p in preds.items() if n.startswith("v3")}}
    tab = tables["inspectors"]
    res["odds ratios, fit on all places (inspectors' facts where known)"] = coefs(tab, facts(tab), re_.hazus_wind(tab))
    (OUT / "facts_matter.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "what"}, indent=1, default=float))


if __name__ == "__main__":
    main()
