"""Do better building facts make Landfall's predictions better?

Goal 1 of the December 2026 plan. Landfall's damage odds come from each
building's walls, foundation and stories. Today those come from the national
building database (USACE National Structure Inventory), which had Cedar Key's
walls right only 16% of the time; the AI reading street photos had them 86%
right. This runs the same leave-one-place-out test as research_eval.py (v2:
every place predicted with numbers fit on the other places) three times:

* database: walls, foundation and stories as Landfall has them today;
* AI:       the AI's reads from street photos taken BEFORE the storm
            (scripts/research_street_facts.py), where it could read them;
            the database elsewhere;
* inspectors: the field inspectors' own walls and foundation (Helene towns
            only; the best facts we could ever hope for), the database elsewhere.

Scores are on the buildings the AI read (the only ones that differ between
the first two), per place and overall: log loss (lower is better) and AUC
(ranking, higher is better), with a paired bootstrap of the difference.
Writes eval/research/facts_test.json.

Run: python scripts/research_facts_test.py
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

OUT = ROOT / "eval" / "research"
RNG = np.random.default_rng(20261212)


def with_ai(t: pd.DataFrame, sf: pd.DataFrame, floor: bool = False) -> pd.DataFrame:
    a = t.merge(sf[["id", "ai_material", "ai_foundation", "ai_stories"] + (["ai_first_floor_ft"] if floor else [])], on="id", how="left")
    for k in ("material", "foundation", "stories"):
        a[k] = a[f"ai_{k}"].where(a[f"ai_{k}"].notna(), a[k])
    return a.drop(columns=["ai_material", "ai_foundation", "ai_stories"])


def live_nsi(t: pd.DataFrame, ids: set) -> pd.DataFrame:
    """Walls, foundation and stories from the national building database as
    Landfall's website reads it today (the live USACE NSI API), matched to
    each surveyed building within 30 m. The survey files ship their own NSI
    columns, which agree with the inspectors far more often than the live
    API does (in Cedar Key, walls 83% vs 16%), so they are not what a user
    of the website gets. Saved to eval/research/live_nsi.csv."""
    import math as m_

    from landfall.structures import FOUNDATION, MATERIAL, _query

    cache = OUT / "live_nsi.csv"
    if cache.exists():
        got = pd.read_csv(cache, dtype={"id": str})
    else:
        sub = t[t["id"].isin(ids)]
        rows = []
        cells = sub.groupby([(sub["lon"] // 0.02), (sub["lat"] // 0.02)])
        for _, g in cells:
            box = (g["lon"].min() - 0.0005, g["lat"].min() - 0.0005, g["lon"].max() + 0.0005, g["lat"].max() + 0.0005)
            pts = _query(box, timeout=120)
            if not pts:
                continue
            px = np.array([q["x"] for q in pts]); py = np.array([q["y"] for q in pts])
            k = 111320 * m_.cos(m_.radians(float(g["lat"].mean())))
            for r in g.itertuples():
                d = np.hypot((px - r.lon) * k, (py - r.lat) * 111320)
                j = int(np.argmin(d))
                if d[j] <= 30:
                    q = pts[j]
                    rows.append({"id": r.id, "nsi_material": MATERIAL.get(q.get("bldgtype")), "nsi_foundation": FOUNDATION.get(q.get("found_type")),
                                 "nsi_stories": q.get("num_story"), "nsi_m": round(float(d[j]), 1)})
        got = pd.DataFrame(rows)
        got.to_csv(cache, index=False)
    a = t.merge(got[["id", "nsi_material", "nsi_foundation", "nsi_stories"]], on="id", how="left")
    for k in ("material", "foundation", "stories"):
        a[k] = a[f"nsi_{k}"].where(a[f"nsi_{k}"].notna(), a[k])
    return a.drop(columns=["nsi_material", "nsi_foundation", "nsi_stories"])


def with_inspectors(t: pd.DataFrame) -> pd.DataFrame:
    a = t.copy()
    a["material"] = a["survey_material"].where(a["survey_material"].notna(), a["material"])
    a["foundation"] = a["survey_foundation"].where(a["survey_foundation"].notna(), a["foundation"])
    return a


# "AI + floor height": the AI's own read of how high the first floor sits, used
# directly instead of the spread of floor heights for its foundation type
_building, _flood = re_.building, re_.flood_logistic


def _building_ff(r, drop=None):
    b = _building(r, drop)
    v = r.get("ai_first_floor_ft") if hasattr(r, "get") else None
    if v is not None and v == v:
        b["ai_first_floor_ft"] = float(v)
    return b


def _flood_ff(depth, b, model, floors):
    if b.get("ai_first_floor_ft") is not None:
        floors = {**floors, "_ai": [b["ai_first_floor_ft"]]}
        b = {**b, "foundation": "_ai"}
    return _flood(depth, b, model, floors)


re_.building, re_.flood_logistic = _building_ff, _flood_ff


def predict(t: pd.DataFrame) -> pd.DataFrame:
    hz = re_.hazus_wind(t)
    fits = {pl: re_.Fits(t, pl, hz) for pl in dict.fromkeys(t["place"])}
    return re_.run(t, "v2", fits, hz=hz)


def scores(t, preds: dict, mask: np.ndarray) -> dict:
    """Per place and overall, on the masked buildings."""
    y = t["obs_damaged"].to_numpy(float)
    out = {}
    for pl in list(dict.fromkeys(t["place"])) + ["all places"]:
        m = mask & ((t["place"] == pl).to_numpy() if pl != "all places" else True)
        if m.sum() < 15:
            continue
        row = {"buildings": int(m.sum()), "found_damaged": int(np.nansum(y[m]))}
        for name, p in preds.items():
            q = p["p_d"].to_numpy(float)
            row[name] = {"logloss": round(re_.logloss(y[m], q[m]), 4), "auc": round(re_.auc(y[m], q[m]), 3),
                         "predicted": round(float(np.nansum(q[m])), 1)}
        base = preds["database"]["p_d"].to_numpy(float)[m]
        for name in preds:
            if name == "database":
                continue
            q = preds[name]["p_d"].to_numpy(float)[m]
            ym = y[m]
            ok = ~np.isnan(ym)
            ym, b, q = ym[ok], base[ok], q[ok]
            dl, da = [], []
            for _ in range(1000):
                i = RNG.integers(0, len(ym), len(ym))
                dl.append(re_.logloss(ym[i], q[i]) - re_.logloss(ym[i], b[i]))
                da.append(re_.auc(ym[i], q[i]) - re_.auc(ym[i], b[i]))
            row[name]["vs_database"] = {"logloss_change": round(re_.logloss(ym, q) - re_.logloss(ym, b), 4),
                                        "logloss_change_90": [round(float(np.nanpercentile(dl, 5)), 4), round(float(np.nanpercentile(dl, 95)), 4)],
                                        "auc_change": round(re_.auc(ym, q) - re_.auc(ym, b), 3),
                                        "auc_change_90": [round(float(np.nanpercentile(da, 5)), 3), round(float(np.nanpercentile(da, 95)), 3)]}
        out[pl] = row
    return out


def agreement(t: pd.DataFrame, sf: pd.DataFrame, live: pd.DataFrame | None = None) -> dict:
    """How often each source matches the inspectors (Helene towns)."""
    a = t.merge(sf, on="id", how="inner")
    if live is not None:
        a = a.merge(live[["id", "material", "foundation"]].rename(columns={"material": "live_material", "foundation": "live_foundation"}), on="id", how="left")
    a = a[a["survey_material"].notna()]
    grp = {"slab": "at grade", "fill": "at grade", "basement": "at grade", "crawlspace": "short", "piers": "short", "piles": "tall", "solid wall": "tall"}
    out = {}
    for k, ref, ai, db, lv in (("walls", "survey_material", "ai_material", "material", "live_material"), ("foundation height", "survey_foundation", "ai_foundation", "foundation", "live_foundation")):
        f = (lambda s: s.map(grp)) if k == "foundation height" else (lambda s: s)
        m = a[ai].notna()
        out[k] = {"buildings": int(m.sum()),
                  "AI right": round(float((f(a.loc[m, ai]) == f(a.loc[m, ref])).mean()), 3),
                  "survey files' database columns right": round(float((f(a.loc[m, db]) == f(a.loc[m, ref])).mean()), 3),
                  "live database right": round(float((f(a.loc[m, lv]) == f(a.loc[m, ref])).mean()), 3) if lv in a else None}
    return out


def signal_check(t: pd.DataFrame) -> dict:
    """In the two Helene towns, with the inspectors' facts: do walls or
    foundation height predict damage beyond wind, water and build era?
    (likelihood-ratio tests of nested logistic models)"""
    import statsmodels.formula.api as smf
    from scipy.stats import chi2

    d = t[t["event"].eq("Helene 2024")].copy()
    d["mat"] = d["survey_material"].fillna("unknown")
    d["fh"] = d["survey_foundation"].map({"slab": "grade", "fill": "grade", "basement": "grade", "crawlspace": "short", "piers": "short",
                                          "piles": "tall", "solid wall": "tall"}).fillna("unknown")
    d["era"] = pd.cut(d["year_built"], [0, 1975, 2001, 3000], labels=["pre76", "76_01", "02on"]).astype(str)
    d["y"], d["w"] = d["obs_damaged"].astype(float), d["water_ft"].fillna(0)
    d["af"] = d["above_floor_ft"].fillna(d["w"])
    base = "y ~ gust_mph + w + af + C(town) + C(era)"
    m0 = smf.logit(base, d).fit(disp=0)
    out = {"buildings": int(len(d)), "base": base}
    for name, extra in (("walls", "C(mat)"), ("foundation height", "C(fh)"), ("both", "C(mat) + C(fh)")):
        m1 = smf.logit(f"{base} + {extra}", d).fit(disp=0)
        lr, df = 2 * (m1.llf - m0.llf), m1.df_model - m0.df_model
        out[name] = {"lr": round(float(lr), 2), "df": int(df), "p": round(float(chi2.sf(lr, df)), 4)}
    return out


def main() -> None:
    t = re_.load()
    sf = pd.read_csv(OUT / "street_facts.csv", dtype={"id": str})
    sf = sf[sf["visible"]]
    tables = {"database": t, "AI": with_ai(t, sf), "AI + floor height": with_ai(t, sf, floor=True), "inspectors": with_inspectors(t), "live database": live_nsi(t, set(sf["id"]))}
    for k in ("AI", "AI + floor height", "inspectors", "live database"):
        tables[k] = tables[k].set_index(t.index)
    preds = {k: predict(v) for k, v in tables.items()}
    read = t["id"].isin(sf["id"]).to_numpy()
    changed = np.zeros(len(t), bool)
    for k in ("material", "foundation", "stories"):
        a, b = tables["AI"][k].astype(str).to_numpy(), t[k].astype(str).to_numpy()
        changed |= a != b
    fl = t.merge(sf[["id", "ai_first_floor_ft"]], on="id")
    fl = fl[fl["ai_first_floor_ft"].notna() & fl["floor_ft"].notna()]
    err = (fl["ai_first_floor_ft"] - fl["floor_ft"]).to_numpy()
    floor_err = {"buildings": int(len(err)), "median_abs_ft": round(float(np.median(np.abs(err))), 2),
                 "within_2ft": round(float(np.mean(np.abs(err) <= 2)), 3), "mean_bias_ft": round(float(np.mean(err)), 2)}
    helene = t["event"].eq("Helene 2024").to_numpy()
    res = {
        "what": "v2 (leave one place out) damaged-building odds with three sources of walls/foundation/stories",
        "buildings": int(len(t)),
        "photos_before_storm": {pl: {"buildings": int((t["place"] == pl).sum()), "read_by_ai": int((read & (t["place"] == pl).to_numpy()).sum())}
                                for pl in dict.fromkeys(t["place"])},
        "ai_first_floor_vs_surveyed": floor_err,
        "agreement_with_inspectors": agreement(t, sf, tables["live database"]),
        "on_buildings_ai_read": scores(t, preds, read),
        "on_buildings_where_ai_changed_a_fact": scores(t, preds, read & changed),
        "helene_all_buildings_inspector_facts": scores(t, preds, helene),
        "signal_check": signal_check(t),
    }
    (OUT / "facts_test.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "helene_all_buildings_inspector_facts"}, indent=1, default=float)[:6000])


if __name__ == "__main__":
    main()
