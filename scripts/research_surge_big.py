"""Surge level for big, fast storms (goal 2, Dec 14-20 2026).

The simulator set a storm's water level from one number: the storm's
strongest wind while it was close enough to push water at a place
(climate.surge_level, fit at the Cedar Key gauge). At ten Gulf tide gauges
(scripts/surge_gauges.py, 44 storms since 2004) that rule misses by 1.6 ft
when each gauge is left out, and it put Helene at Cedar Key at about 6.3 ft
against 9.3 ft measured. Adding the storm's size to it didn't help.

This tries the wind at the place itself, from the simulator's own wind field
(simulate.hurricane_field) on the real track:

* on12: the strongest 12-hour mean of (wind blowing in off the water)^2, kt^2.
  Water piles up over hours, and the push of wind on water goes with its square.
* local: the strongest wind at the place, kt.

The storm is drawn at its measured size: the simulator's radius of strongest
wind is scaled so its 34-kt wind reaches as far as HURDAT2 says it did at the
hour of the strongest push (kept within the simulator's small..large range).

Tide gauges sit in bays and river mouths, where the nearest coastline faces
the wrong way (Cedar Key's points southeast, Grand Isle's at the bay). Here
each gauge gets the direction to the open Gulf by hand (GULF_BEARING); the
version with the simulator's own nearest-coast direction is reported too.

Level = Category 1 worst-case level x (a + b on12 + c local). Scored leaving
one gauge out, and leaving one storm out. Success (from the plan): held-out
error below 1.6 ft and Helene at Cedar Key within 1 ft.
Writes eval/research/surge_big.json and eval/research/surge_big.csv.

Run: python scripts/research_surge_big.py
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

from landfall import climate, simulate  # noqa: E402
import surge_gauges as sg  # noqa: E402

OUT = ROOT / "eval" / "research"
# compass bearing from each gauge to the open Gulf (degrees; by hand from the map)
GULF_BEARING = {"8727520": 225, "8728690": 180, "8729108": 225, "8729840": 180, "8726724": 270,
                "8726520": 225, "8725520": 225, "8725110": 260, "8761724": 135, "8771450": 135}


def features(d: pd.DataFrame, by_hand: bool) -> pd.DataFrame:
    storms = {(s["name"].title(), s["year"]): s for s in climate.tracks()["storms"] if s["year"] >= sg.FIRST_YEAR}
    real_seaward = simulate.seaward
    rows = []
    for _, r in d.iterrows():
        st = str(r["station"])
        _name, lon, lat = sg.GAUGES[st]
        s = storms[(r["storm"], int(r["year"]))]
        k = math.cos(math.radians(lat))
        i = min(range(len(s["t"])), key=lambda i: math.hypot((s["lon"][i] - lon) * k, s["lat"][i] - lat))
        keep = [j for j in range(len(s["t"])) if abs(s["t"][j] - s["t"][i]) <= 36]
        path = [{"lon": s["lon"][j], "lat": s["lat"][j], "mph": s["kt"][j] * 1.15078} for j in keep]
        hrs = s["t"][keep[-1]] - s["t"][keep[0]]
        dist = sum(math.hypot((path[j + 1]["lon"] - path[j]["lon"]) * 69.17 * k, (path[j + 1]["lat"] - path[j]["lat"]) * 69.17) for j in range(len(path) - 1))
        fwd = max(3.0, dist / max(hrs, 1))
        # the measured size: scale the radius of strongest wind so the 34-kt wind reaches HURDAT2's radius
        size = 1.0
        if r["r34_nm"] == r["r34_nm"] and r["push_kt"] > 40:
            vm = r["push_kt"] - 0.5 * fwd / 1.15078
            model_r34 = climate.rmw_nm(r["push_kt"], lat) * (vm / 34) ** 2
            size = float(np.clip(r["r34_nm"] / model_r34, simulate.SIZE["small"], simulate.SIZE["large"]))
        if by_hand:
            b = math.radians(GULF_BEARING[st])
            simulate.seaward = lambda lo, la, b=b: np.tile([math.sin(b), math.cos(b)], (len(lo), 1))
        parts: dict = {}
        try:
            simulate.hurricane_field(path, fwd, size, np.array([lon]), np.array([lat]), parts=parts)
        finally:
            simulate.seaward = real_seaward
        rows.append({"size": round(size, 2), "on12_kt2": round(float(parts["on12_kt2"][0]), 1), "local_kt": round(float(parts["local_kt"][0]), 1)})
    return pd.DataFrame(rows, index=d.index)


def cv(X: np.ndarray, y: np.ndarray, groups: np.ndarray, level: np.ndarray) -> np.ndarray:
    pred = np.zeros(len(y))
    for g in np.unique(groups):
        te = groups == g
        c, *_ = np.linalg.lstsq(X[~te] * level[~te, None], y[~te], rcond=None)
        pred[te] = np.maximum(X[te] @ c, 0) * level[te]
    return pred


def score(d: pd.DataFrame, X: np.ndarray) -> dict:
    y, lv = d["peak_ft"].to_numpy(), d["cat1_level_ft"].to_numpy()
    by_gauge = cv(X, y, d["gauge"].to_numpy(), lv)
    by_storm = cv(X, y, (d["storm"] + d["year"].astype(str)).to_numpy(), lv)
    coef, *_ = np.linalg.lstsq(X * lv[:, None], y, rcond=None)
    h = (d["storm"].eq("Helene") & d["gauge"].eq("Cedar Key")).to_numpy()
    big = y > 4
    rm = lambda p, m=slice(None): round(float(np.sqrt(np.mean((y[m] - p[m]) ** 2))), 2)  # noqa: E731
    return {"coef": [round(float(c), 5) for c in coef], "gauge_out_rmse_ft": rm(by_gauge), "storm_out_rmse_ft": rm(by_storm),
            "gauge_out_rmse_peaks_over_4ft": rm(by_gauge, big), "gauge_out_mean_error_ft": round(float(np.mean(y - by_gauge)), 2),
            "helene_cedar_key_ft": {"measured": round(float(y[h][0]), 2), "gauge_out": round(float(by_gauge[h][0]), 2),
                                    "storm_out": round(float(by_storm[h][0]), 2), "fit_on_all": round(float((X[h] @ coef)[0] * lv[h][0]), 2)},
            "_pred": by_gauge}


def main() -> None:
    d = pd.read_csv(ROOT / "eval" / "surge_gauges.csv").dropna(subset=["peak_ft"])
    d = d[d["cat1_level_ft"] > 0].reset_index(drop=True)
    hand = features(d, by_hand=True)
    near = features(d, by_hand=False)
    one = np.ones(len(d))
    models = {
        "storm's top wind nearby (the old rule, refit)": np.c_[one, d["push_kt"]],
        "local wind": np.c_[one, hand["local_kt"]],
        "12-hour onshore wind^2": np.c_[one, hand["on12_kt2"]],
        "12-hour onshore wind^2 + local wind (new rule)": np.c_[one, hand["on12_kt2"], hand["local_kt"]],
        "12-hour onshore wind^2 + local wind + size": np.c_[one, hand["on12_kt2"], hand["local_kt"], hand["size"]],
        "new rule, simulator's nearest-coast direction": np.c_[one, near["on12_kt2"], near["local_kt"]],
    }
    out: dict = {"pairs": int(len(d)), "gauges": int(d["gauge"].nunique()), "storms": int((d["storm"] + d["year"].astype(str)).nunique())}
    old = np.array([climate.surge_level(k, lv) for k, lv in zip(d["push_kt"], d["cat1_level_ft"])])
    h = (d["storm"].eq("Helene") & d["gauge"].eq("Cedar Key")).to_numpy()
    out["old rule as shipped (Cedar Key fit)"] = {"rmse_ft": round(float(np.sqrt(np.mean((d["peak_ft"] - old) ** 2))), 2), "helene_cedar_key_ft": round(float(old[h][0]), 2)}
    preds = {}
    for name, X in models.items():
        sc = score(d, X)
        preds[name] = sc.pop("_pred")
        out[name] = sc
        print(name, json.dumps(sc))
    new = "12-hour onshore wind^2 + local wind (new rule)"
    d = pd.concat([d, hand.add_prefix("gulf_"), near[["on12_kt2", "local_kt"]].add_prefix("coast_")], axis=1)
    d["pred_old_refit_ft"] = preds["storm's top wind nearby (the old rule, refit)"].round(2)
    d["pred_new_ft"] = preds[new].round(2)
    big = d[d["peak_ft"] > 4][["gauge", "storm", "year", "peak_ft", "pred_old_refit_ft", "pred_new_ft"]]
    out["peaks over 4 ft (held out by gauge)"] = big.to_dict("records")
    d.to_csv(OUT / "surge_big.csv", index=False)
    (OUT / "surge_big.json").write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
