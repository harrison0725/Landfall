"""Does storm size explain the simulator's surge misses? Fit at many tide gauges.

Step 4 of the December 2026 plan. The simulator's surge level is a share of
the National Hurricane Center's worst-case Category 1 water at a square, by
the storm's strongest onshore wind there (climate.surge_level, fit at the
Cedar Key gauge only). Helene came out 2.7 ft too low at Cedar Key, and much
lower at Horseshoe Beach. This collects every storm since 2004 (when HURDAT2
starts giving wind radii) that pushed surge at one of ten Gulf tide gauges,
with:

* the gauge's peak water above mean higher high water (NOAA CO-OPS, hourly),
* the storm's strongest onshore wind there, by the simulator's own rule
  (simulate.hurricane_field on the real track, average size),
* the storm's size: its 34-kt wind radius (mean of the four quadrants) at the
  hour of that strongest push,
* the gauge's Category 1 worst-case level (climate.cat1_level on the
  surge-map depths within a mile),

and compares the current rule with one that adds size. Leave-one-gauge-out.
Writes eval/surge_gauges.csv and eval/surge_gauges.json.

Run: python scripts/surge_gauges.py
"""

from __future__ import annotations

import datetime as dt
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from landfall import climate, hazards, simulate  # noqa: E402

OUT = ROOT / "eval"
GAUGES = {  # NOAA CO-OPS station: (name, lon, lat)
    "8727520": ("Cedar Key", -83.0317, 29.135),
    "8728690": ("Apalachicola", -84.9817, 29.7267),
    "8729108": ("Panama City", -85.6669, 30.1523),
    "8729840": ("Pensacola", -87.2112, 30.4044),
    "8726724": ("Clearwater Beach", -82.8317, 27.9783),
    "8726520": ("St. Petersburg", -82.6269, 27.7606),
    "8725520": ("Fort Myers", -81.8713, 26.6477),
    "8725110": ("Naples", -81.8075, 26.1317),
    "8761724": ("Grand Isle", -89.9567, 29.2633),
    "8771450": ("Galveston Pier 21", -94.7933, 29.31),
}
FIRST_YEAR = 2004


def radii() -> dict:
    import build_tracks as bt

    _name, text = bt.download()
    R: dict[str, dict] = {}
    cur = None
    for line in text.splitlines():
        f = [x.strip() for x in line.split(",")]
        if f[0][:2] in ("AL", "EP", "CP") and len(f) < 6:
            cur = f[0]
            continue
        if cur and len(f) >= 12:
            r = [int(x) for x in f[8:12] if x not in ("", "-999")]
            if r and max(r) > 0:
                R.setdefault(cur, {})[dt.datetime.strptime(f[0] + f[1], "%Y%m%d%H%M")] = float(np.mean(r))
    return R


def gauge_peak(station: str, a: dt.datetime, b: dt.datetime) -> float | None:
    u = ("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?product=hourly_height&datum=MHHW&units=english&time_zone=gmt"
         f"&format=json&application=landfall_research&station={station}&begin_date={a:%Y%m%d}%20{a:%H:%M}&end_date={b:%Y%m%d}%20{b:%H:%M}")
    for _ in range(3):
        try:
            d = json.load(urllib.request.urlopen(u, timeout=60))
            v = [float(x["v"]) for x in d.get("data", []) if x.get("v")]
            return max(v) if v else None
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return None


def cat1_at(lon: float, lat: float) -> float:
    """climate.cat1_level for the ground within about a mile of the gauge."""
    pts = [(lon + dx, lat + dy) for dx in np.arange(-0.016, 0.0161, 0.002) for dy in np.arange(-0.014, 0.0141, 0.002)]
    deps = [hazards.surge_depth("cat1", x, y, None) for x, y in pts]
    return climate.cat1_level([{"surge": (d,)} for d in deps])


def main() -> None:
    R = radii()
    rows = []
    storms = [s for s in climate.tracks()["storms"] if s["year"] >= FIRST_YEAR]
    for st, (name, lon, lat) in GAUGES.items():
        lv1 = cat1_at(lon, lat)
        k = math.cos(math.radians(lat))
        for s in storms:
            p = climate.pass_by(s, lon, lat)
            if not p or p["closest_nm"] > 150:
                continue
            t0 = dt.datetime.strptime(s["start"], "%Y-%m-%dT%H:%MZ")
            i = min(range(len(s["t"])), key=lambda i: math.hypot((s["lon"][i] - lon) * k, s["lat"][i] - lat))
            keep = [j for j in range(len(s["t"])) if abs(s["t"][j] - s["t"][i]) <= 36]
            if len(keep) < 2:
                continue
            path = [{"lon": s["lon"][j], "lat": s["lat"][j], "mph": s["kt"][j] * 1.15078} for j in keep]
            hrs = s["t"][keep[-1]] - s["t"][keep[0]]
            dist = sum(math.hypot((path[j + 1]["lon"] - path[j]["lon"]) * 69.17 * k, (path[j + 1]["lat"] - path[j]["lat"]) * 69.17) for j in range(len(path) - 1))
            fwd = max(3.0, dist / max(hrs, 1))
            parts: dict = {}
            _g, _share, hours, _tr, _d, onshore, _r = simulate.hurricane_field(path, fwd, "average", np.array([lon]), np.array([lat]), parts=parts)
            push = float(parts["push_kt"][0])
            if push < 34:
                continue
            when = t0 + dt.timedelta(hours=s["t"][keep[0]] + float(hours[0]))
            rr = R.get(s["id"], {})
            r34 = None
            if rr:
                tk = min(rr, key=lambda x: abs((x - when).total_seconds()))
                if abs((tk - when).total_seconds()) <= 12 * 3600:
                    r34 = rr[tk]
            peak = gauge_peak(st, when - dt.timedelta(hours=24), when + dt.timedelta(hours=24))
            time.sleep(0.2)
            rows.append({"gauge": name, "station": st, "storm": s["name"].title(), "year": s["year"], "closest_nm": p["closest_nm"],
                         "push_kt": round(push, 1), "onshore": None if onshore[0] != onshore[0] else round(float(onshore[0]), 2),
                         "r34_nm": r34, "cat1_level_ft": round(lv1, 1), "peak_ft": peak})
            print(rows[-1], flush=True)
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "surge_gauges.csv", index=False)
    fit(d)


def fit(d: pd.DataFrame) -> None:
    d = d.dropna(subset=["peak_ft", "r34_nm"])
    d = d[d["cat1_level_ft"] > 0].copy()
    d["now_ft"] = [climate.surge_level(k, l) for k, l in zip(d["push_kt"], d["cat1_level_ft"])]
    y = d["peak_ft"] / d["cat1_level_ft"]
    X0 = np.c_[np.ones(len(d)), d["push_kt"]]
    X1 = np.c_[np.ones(len(d)), d["push_kt"], d["r34_nm"] / 100]
    out = {"storm_gauge_pairs": int(len(d)), "gauges": int(d["gauge"].nunique()), "storms": int(d["storm"].nunique())}
    for name, X in (("wind only (refit)", X0), ("wind + size", X1)):
        pred = np.zeros(len(d))
        for g in d["gauge"].unique():
            tr, te = (d["gauge"] != g).to_numpy(), (d["gauge"] == g).to_numpy()
            c, *_ = np.linalg.lstsq(X[tr], y[tr], rcond=None)
            pred[te] = np.maximum(X[te] @ c, 0) * d.loc[te, "cat1_level_ft"]
        c_all, *_ = np.linalg.lstsq(X, y, rcond=None)
        res = d["peak_ft"].to_numpy() - pred
        out[name] = {"coef": [round(float(v), 4) for v in c_all], "held_out_rmse_ft": round(float(np.sqrt(np.mean(res ** 2))), 2),
                     "held_out_mean_error_ft": round(float(np.mean(res)), 2)}
        d[f"pred_{name}"] = pred
    res0 = d["peak_ft"] - d["now_ft"]
    out["current rule (Cedar Key fit)"] = {"rmse_ft": round(float(np.sqrt(np.mean(res0 ** 2))), 2), "mean_error_ft": round(float(res0.mean()), 2),
                                           "corr_miss_with_size": round(float(np.corrcoef(res0, d["r34_nm"])[0, 1]), 2)}
    out["helene"] = d[d["storm"].eq("Helene") & d["year"].eq(2024)][["gauge", "peak_ft", "now_ft", "pred_wind only (refit)", "pred_wind + size", "r34_nm", "push_kt"]].round(2).to_dict("records")
    (OUT / "surge_gauges.json").write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "fit":
        fit(pd.read_csv(OUT / "surge_gauges.csv"))
    else:
        main()
