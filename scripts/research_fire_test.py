"""Does Landfall's wildfire estimate work on a fire it hasn't seen?

Step 6 of the December 2026 plan: a second kind of disaster. Landfall's
wildfire odds come from look-alike buildings in the 2025 Eaton and Palisades
fires (CAL FIRE damage inspections, eval/field/la_fires_dins.csv, 30,507
structures). Here each fire is predicted using only the other one, the way
the hurricane model is tested place by place:

1. "As now": the website's method (landfall/odds.lookup): look-alikes matched
   on the building-rules era (before / after California's 2008 wildfire rules),
   the only fact both fires' records and the national building data share.
2. "+ spacing": also matched on how close the nearest other building stands
   (under 20 m or 20 m or more, as the website now does; 4 finer bands
   are reported too), from the inspected points themselves. Fire jumps from house to house, and the website can measure
   spacing anywhere from the national structure inventory.
3. A logistic model on the features the inspectors recorded (roof, eaves,
   vents, siding, windows, decks, era, building type) plus spacing and
   buildings within 50 m: how much better building details could do. The
   inspectors write "Unknown" for most details of a house that burned to
   the ground (eaves unknown: 99% destroyed), so "Unknown" would give the
   answer away: this arm keeps only structures with every detail known.
4. The same logistic on facts known before a fire anywhere (building type,
   era, spacing, buildings within 50 m), all structures.

Damaged = CAL FIRE minor or worse (10%+), destroyed = more than half gone,
as on the website. Inaccessible structures are left out. Ranges are the
website's 90% "likely between" ranges for counts (log-normal, spread
odds.range_sd()["other"]), so "inside" asks the question the plan sets: is
the real count inside the range for both fires?

Run: python scripts/research_fire_test.py   (writes eval/research/fire_test.json)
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

from landfall import odds  # noqa: E402

OUT = ROOT / "eval" / "research"
FIRES = ("Eaton", "Palisades")
SPACING = [(0, 5, "under 5 m"), (5, 10, "5-10 m"), (10, 20, "10-20 m"), (20, 1e9, "20 m or more")]


def table() -> pd.DataFrame:
    from scipy.spatial import cKDTree

    d = pd.read_csv(ROOT / "eval" / "field" / "la_fires_dins.csv")
    d = d[d["DAMAGE"] != "Inaccessible"].copy()
    d["damaged"] = d["DAMAGE"].isin(["Minor (10-25%)", "Major (26-50%)", "Destroyed (>50%)"]).astype(int)
    d["severe"] = (d["DAMAGE"] == "Destroyed (>50%)").astype(int)
    d["year_built"] = pd.to_numeric(d["YEARBUILT"], errors="coerce").where(lambda y: y > 1800)
    k = math.cos(math.radians(34.1))
    xy = np.c_[d["LONGITUDE"] * 111320 * k, d["LATITUDE"] * 111320]
    # spacing to the nearest other building, not counting sheds and other utility structures: the
    # national structure inventory the website measures spacing from leaves them out (median nearest
    # building 16.0 m in the inspections without them vs 16.1 m in the inventory, Altadena)
    main = ~d["STRUCTURET"].astype(str).str.startswith("Utility")
    tree = cKDTree(xy[main.to_numpy()])
    dist, _ = tree.query(xy, k=2)
    d["nearest_m"] = np.where(dist[:, 0] > 0.5, dist[:, 0], dist[:, 1])
    d["within_50m"] = [len(x) - int(m) for x, m in zip(tree.query_ball_point(xy, 50), main)]
    d["spacing_4"] = pd.cut(d["nearest_m"], [a for a, _, _ in SPACING] + [1e9], right=False, labels=[n for _, _, n in SPACING]).astype(str)
    # the website's two bands (landfall/odds.spacing_labels)
    d["spacing"] = np.where(d["nearest_m"] < odds.SPACING_M, odds.SPACING[0], odds.SPACING[1])
    return d


def counts(y: np.ndarray, p: np.ndarray, sd: float) -> dict:
    """Predicted count with the website's 90% range: chance building to
    building plus a log-normal spread for how far off the estimate can be."""
    n = p.sum()
    var = (p * (1 - p)).sum()
    lo = max(0.0, n - 1.645 * math.sqrt(var)) * math.exp(-1.645 * sd)
    hi = (n + 1.645 * math.sqrt(var)) * math.exp(1.645 * sd)
    return {"found": int(y.sum()), "predicted": round(float(n)), "range_90": [round(lo), round(hi)],
            "inside": bool(lo <= y.sum() <= hi), "ratio": round(float(n / max(y.sum(), 1)), 2)}


def lookalike(train: pd.DataFrame, test: pd.DataFrame, spacing: bool) -> tuple[np.ndarray, np.ndarray]:
    """landfall/odds.lookup, with spacing added as one more thing to match on."""
    past = [{"year_built": None if math.isnan(y) else int(y), "material": None, "foundation": None, "green": None,
             "damaged": int(dm), "severe": int(sv), "spacing": sp}
            for y, dm, sv, sp in zip(train["year_built"], train["damaged"], train["severe"], train["spacing"])]
    cache: dict = {}
    pd_, ps_ = np.zeros(len(test)), np.zeros(len(test))
    for i, (y, sp) in enumerate(zip(test["year_built"], test["spacing"])):
        key = (None if math.isnan(y) else int(y) >= 2008, sp if spacing else None)
        if key not in cache:
            m = {"year_built": None if math.isnan(y) else int(y), "spacing": sp if spacing else None}
            r = odds.lookup(m, past, "CA", "wildfire")
            cache[key] = (r["chance_damaged"], r["chance_badly_damaged_or_destroyed"])
        pd_[i], ps_[i] = cache[key]
    return pd_, ps_


DETAILS = ["ROOFCONSTR", "EAVES", "VENTSCREEN", "EXTERIORSI", "WINDOWPANE", "DECKPORCHO"]


def logistic(train: pd.DataFrame, test: pd.DataFrame, col: str, details: bool) -> np.ndarray:
    from sklearn.linear_model import LogisticRegression

    cats = ["STRUCTURET", "spacing_4"] + (DETAILS if details else [])
    both = pd.concat([train, test])
    X = pd.get_dummies(both[cats].fillna("Unknown").astype(str))
    X["new"] = (both["year_built"] >= 2008).astype(float)
    X["year_unknown"] = both["year_built"].isna().astype(float)
    X["log_within_50m"] = np.log1p(both["within_50m"])
    Xtr, Xte = X.iloc[: len(train)], X.iloc[len(train):]
    m = LogisticRegression(max_iter=3000, C=1.0).fit(Xtr, train[col])
    return m.predict_proba(Xte)[:, 1]


def score(y, p) -> dict:
    from sklearn.metrics import log_loss, roc_auc_score

    p = np.clip(p, 1e-4, 1 - 1e-4)
    return {"auc": round(float(roc_auc_score(y, p)), 3), "logloss": round(float(log_loss(y, p)), 4)}


def main() -> None:
    d = table()
    sd = odds.range_sd()["other"]
    res: dict = {"what": "each 2025 Los Angeles fire predicted from the other one only", "range_sd_log": sd,
                 "structures": {f: int((d["INCIDENTNA"] == f).sum()) for f in FIRES},
                 "damaged_share_by_spacing": {s: round(float(g["damaged"].mean()), 3) for s, g in d.groupby("spacing_4")},
                 "buildings_by_spacing": {s: int(len(g)) for s, g in d.groupby("spacing_4")},
                 "damaged_share_two_bands": {s: round(float(g["damaged"].mean()), 3) for s, g in d.groupby("spacing")}, "arms": {}}
    known = d[d[DETAILS].notna().all(axis=1) & ~d[DETAILS].isin(["Unknown"]).any(axis=1)]
    res["structures_with_all_details_known"] = int(len(known))
    for arm in ("as now (era only)", "+ spacing", "facts known before a fire (logistic)", "inspector details + spacing, details known (logistic)"):
        out = {}
        for held in FIRES:
            src = known if arm.startswith("inspector") else d
            tr, te = src[src["INCIDENTNA"] != held], src[src["INCIDENTNA"] == held]
            if "logistic" in arm:
                det = arm.startswith("inspector")
                pdm, psv = logistic(tr, te, "damaged", det), logistic(tr, te, "severe", det)
            else:
                pdm, psv = lookalike(tr, te, arm == "+ spacing")
            out[held] = {"damaged": counts(te["damaged"].to_numpy(), pdm, sd) | score(te["damaged"], pdm),
                         "destroyed": counts(te["severe"].to_numpy(), psv, sd) | score(te["severe"], psv)}
        res["arms"][arm] = out
    (OUT / "fire_test.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("damaged_share_by_spacing", "buildings_by_spacing", "damaged_share_two_bands")}))
    for arm, out in res["arms"].items():
        for f in FIRES:
            a = out[f]
            print(f"{arm:40s} {f:10s} damaged {a['damaged']['found']} pred {a['damaged']['predicted']} {a['damaged']['range_90']} in={a['damaged']['inside']} auc {a['damaged']['auc']} ll {a['damaged']['logloss']} | destroyed {a['destroyed']['found']} pred {a['destroyed']['predicted']} {a['destroyed']['range_90']} in={a['destroyed']['inside']} auc {a['destroyed']['auc']}")


if __name__ == "__main__":
    main()
