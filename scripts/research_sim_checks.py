"""Step 9: check the simulator's earthquake shaking and flood depth against
one real event each.

Earthquake: the simulator's shaking (landfall.simulate.bssa14_pga, from the
distance to where the fault broke, on the ground the user picks) against the
peak ground acceleration recorded at seismic stations (USGS ShakeMap station
lists) in the 2014 South Napa M6.0 and 2019 Ridgecrest M7.1 earthquakes. The
fault break is drawn the way a user would: one point for Napa, a line along
the surface rupture for Ridgecrest. Each station is scored with all three
ground choices and with the ground choice closest to its own Vs30.

Flood: the simulator's fill (water surface = ground + depth where the user
puts it, carried along the user's line, minus USGS 3DEP ground at each
spot) against the USGS high-water marks of the July 2025 Texas Hill Country
flood on the Guadalupe River (STN event 357), each mark's surveyed height
of water above the ground. Two ways a user might enter the flood:
  * dense: every other mark along the river, each with its own depth,
    predicting the marks in between;
  * sparse: three points (upstream end, middle, downstream end).

Writes eval/research/sim_checks.json and sim_quake.csv, sim_flood.csv.

Run: python scripts/research_sim_checks.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import simulate as sim  # noqa: E402

OUT = ROOT / "eval" / "research"
UA = {"User-Agent": "landfall-research (simulator checks)"}

QUAKES = {
    # USGS event id, magnitude, the break as a user would draw it (lon, lat)
    "South Napa 2014 (M6.0)": ("nc72282711", 6.0, [(-122.3123, 38.2152)]),
    "Ridgecrest 2019 (M7.1)": ("ci38457511", 7.1, [(-117.700, 35.905), (-117.599, 35.770), (-117.424, 35.640)]),
}
STN_EVENT = 357  # 2025 July TX Flood


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def stations(eid: str) -> list[dict]:
    d = requests.get("https://earthquake.usgs.gov/fdsnws/event/1/query", params={"eventid": eid, "format": "geojson"},
                     headers=UA, timeout=60).json()
    url = d["properties"]["products"]["shakemap"][0]["contents"]["download/stationlist.json"]["url"]
    feats = requests.get(url, headers=UA, timeout=120).json()["features"]
    out = []
    for f in feats:
        p = f["properties"]
        if p.get("station_type", "seismic") != "seismic" or p.get("source") in ("DYFI", "CIIM"):
            continue
        pga = _f(p.get("pga"))  # %g, larger horizontal
        if pga is None or pga <= 0:
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        out.append({"code": p.get("code"), "lon": lon, "lat": lat, "pga_g": pga / 100, "vs30": _f(p.get("vs30"))})
    return out


def quake() -> tuple[pd.DataFrame, dict]:
    rows = []
    for name, (eid, mag, brk) in QUAKES.items():
        st = stations(eid)
        lon = np.array([s["lon"] for s in st])
        lat = np.array([s["lat"] for s in st])
        lat0 = float(np.mean([p[1] for p in brk]))
        sx, sy = sim._xy([p[0] for p in brk], [p[1] for p in brk], lat0)
        bx, by = sim._xy(lon, lat, lat0)
        d_mi, *_ = sim._nearest_on_path(bx, by, sx, sy)
        rjb = d_mi * sim.KM_PER_MI
        pred = {g: sim.bssa14_pga(mag, rjb, v) for g, v in sim.GROUND_VS30.items()}
        for i, s in enumerate(st):
            g = min(sim.GROUND_VS30, key=lambda k: abs(sim.GROUND_VS30[k] - (s["vs30"] or 400)))
            rows.append({"quake": name, **s, "km": round(float(rjb[i]), 1),
                         **{f"pred_{k}": round(float(v[i]), 4) for k, v in pred.items()}, "ground": g,
                         "pred_own": round(float(pred[g][i]), 4)})
    Q = pd.DataFrame(rows)
    Q = Q[Q.km <= 200]  # the simulator's buildings are near the break
    res = {}
    for name, g in Q.groupby("quake"):
        r = {"stations": len(g)}
        for col in ["pred_rock", "pred_firm", "pred_soft", "pred_own"]:
            ln = np.log(g.pga_g / g[col])
            r[col.replace("pred_", "")] = {
                "median_ratio_real_to_sim": round(float(np.exp(ln.median())), 2),
                "spread_ln": round(float(ln.std()), 2),
                "within_2x": round(float((ln.abs() <= math.log(2)).mean()), 2),
                "mmi_error_median": round(float(np.median([sim.mmi_of(a) - sim.mmi_of(b) for a, b in zip(g.pga_g, g[col])])), 2)}
        for lo, hi in ((0, 20), (20, 50), (50, 200)):
            h = g[(g.km >= lo) & (g.km < hi)]
            if len(h):
                ln = np.log(h.pga_g / h.pred_own)
                r[f"{lo}-{hi} km"] = {"stations": len(h), "median_ratio_real_to_sim": round(float(np.exp(ln.median())), 2),
                                      "within_2x": round(float((ln.abs() <= math.log(2)).mean()), 2)}
        res[name] = r
    return Q, res


def marks() -> pd.DataFrame:
    h = requests.get(f"https://api.waterdata.usgs.gov/stnservices/hwms/?event={STN_EVENT}", headers=UA, timeout=120).json()
    rows = [{"id": x["id"], "lon": float(x["longitude_dd"]), "lat": float(x["latitude_dd"]), "elev_ft": _f(x["elev_ft"]),
             "above_ground_ft": _f(x["height_above_ground"]), "quality": x["hwm_quality"], "bank": x.get("bank")}
            for x in h if x["waterbody"] == "Guadalupe River" and _f(x.get("height_above_ground")) is not None
            and x["vdatum"] == 2 and (x["hwm_quality"] or 9) <= 4]
    M = pd.DataFrame(rows).sort_values("lon").reset_index(drop=True)
    M["ground_3dep"] = sim.ground_ft(list(zip(M.lon, M.lat)))
    return M


def fill(path: pd.DataFrame, at: pd.DataFrame) -> np.ndarray:
    """The simulator's flood fill: water surface = 3DEP ground + depth at each path point, carried
    along the path; depth at a spot = surface there - its 3DEP ground."""
    lat0 = float(at.lat.mean())
    surface = (path.ground_3dep + path.above_ground_ft).tolist()
    sx, sy = sim._xy(path.lon.tolist(), path.lat.tolist(), lat0)
    bx, by = sim._xy(at.lon.to_numpy(), at.lat.to_numpy(), lat0)
    _d, seg, t, _a = sim._nearest_on_path(bx, by, sx, sy)
    level = sim._at(surface, seg, t)
    return np.maximum(0.0, level - at.ground_3dep.to_numpy())


def flood() -> tuple[pd.DataFrame, dict]:
    M = marks()
    M = M[M.ground_3dep.notna()].reset_index(drop=True)
    # one mark per ~200 m along the river for the user's line (banks pair up)
    M["pos"] = np.arange(len(M))
    res = {"marks": len(M), "lidar_vs_survey_ground_ft": {
        "median": round(float((M.ground_3dep - (M.elev_ft - M.above_ground_ft)).median()), 2),
        "mad": round(float((M.ground_3dep - (M.elev_ft - M.above_ground_ft)).abs().median()), 2)}}
    out = []
    # dense: alternate marks are the path, the rest are predicted
    path, test = M[M.pos % 2 == 0], M[M.pos % 2 == 1]
    pred = fill(path, test)
    out.append(test.assign(arm="dense", pred_ft=pred))
    # sparse: three points (both ends and the middle), the rest predicted
    idx = [0, len(M) // 2, len(M) - 1]
    path, test = M.iloc[idx], M.drop(index=idx)
    out.append(test.assign(arm="sparse", pred_ft=fill(path, test)))
    # sparse, one point: a single depth at the middle carried as a flat surface (what a one-click flood does)
    mid = M.iloc[[len(M) // 2]]
    one = M.drop(index=mid.index)
    surface = float(mid.ground_3dep.iloc[0] + mid.above_ground_ft.iloc[0])
    near = one[(one.lon - mid.lon.iloc[0]).abs() < 0.03]  # within ~3 km of the click
    out.append(near.assign(arm="one point, within 3 km", pred_ft=np.maximum(0, surface - near.ground_3dep)))
    # every mark as a one-point click, scored at every other mark by distance
    x = (M.lon * np.cos(np.radians(M.lat.mean())) * 69.17).to_numpy()
    y = (M.lat * 69.17).to_numpy()
    surf = (M.ground_3dep + M.above_ground_ft).to_numpy()
    D = np.hypot(x[:, None] - x, y[:, None] - y)
    E = np.maximum(0, surf[:, None] - M.ground_3dep.to_numpy()[None, :]) - M.above_ground_ft.to_numpy()[None, :]
    res["one point, by miles away"] = {}
    for lo, hi in ((0, 0.25), (0.25, 0.5), (0.5, 1), (1, 2), (2, 5)):
        m = (D > lo) & (D <= hi)
        res["one point, by miles away"][f"{lo}-{hi}"] = {"pairs": int(m.sum()),
                                                         "median_abs_error_ft": round(float(np.median(np.abs(E[m]))), 1),
                                                         "within_2ft": round(float((np.abs(E[m]) <= 2).mean()), 2)}
    res["water_slope_ft_per_mile"] = round(float(-np.polyfit(x, M.elev_ft, 1)[0]), 1)
    F = pd.concat(out)
    F["err_ft"] = F.pred_ft - F.above_ground_ft
    for arm, g in F.groupby("arm"):
        res[arm] = {"marks": len(g), "median_error_ft": round(float(g.err_ft.median()), 2),
                    "median_abs_error_ft": round(float(g.err_ft.abs().median()), 2),
                    "within_2ft": round(float((g.err_ft.abs() <= 2).mean()), 2),
                    "within_5ft": round(float((g.err_ft.abs() <= 5).mean()), 2),
                    "correlation": round(float(np.corrcoef(g.pred_ft, g.above_ground_ft)[0, 1]), 2),
                    "measured_range_ft": [round(float(g.above_ground_ft.min()), 1), round(float(g.above_ground_ft.max()), 1)]}
    return F, res


def main() -> None:
    Q, rq = quake()
    Q.to_csv(OUT / "sim_quake.csv", index=False)
    print(json.dumps(rq, indent=2))
    F, rf = flood()
    F.to_csv(OUT / "sim_flood.csv", index=False)
    print(json.dumps(rf, indent=2))
    (OUT / "sim_checks.json").write_text(json.dumps({"earthquake": rq, "flood": rf}, indent=2))


if __name__ == "__main__":
    main()
