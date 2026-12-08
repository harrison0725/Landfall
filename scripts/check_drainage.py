"""Check how high creeks rise in the rain flooding model (landfall/drainage.py) against USGS
stream gauges in real Florida storms.

For small Florida creeks with a USGS gage-height record (0.3-12 sq mi drained, no control
structures), and the storms that passed within 500 km: measured rise = highest gage height in the
storm minus the gage height when it began (USGS NWIS instantaneous values). Modeled rise: the
storm's rain at the gauge (PRISM daily totals via NOAA ACIS, spread over the hours by R-CLIPER
along the HURDAT2 track), TR-55 runoff on the gauge's soils (USDA SSURGO), creek flow and stage
from drainage.py at the creek cell beside the gauge whose drained area best matches USGS's.
Writes eval/drainage_check.csv.

    python scripts/check_drainage.py
"""
import csv
import datetime as dt
import json
import math
import sys
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from landfall import climate, drainage, rain, simulate

STORMS = [("IRMA", 2017), ("ELSA", 2021), ("IAN", 2022), ("NICOLE", 2022), ("IDALIA", 2023), ("DEBBY", 2024), ("HELENE", 2024), ("MILTON", 2024)]
SKIP = ("S-", "STR ", "OUTLET", "OUTFALL", "CANAL", "LATERAL", "POPOFF", "BELOW")


def small_sites():
    t = requests.get("https://waterservices.usgs.gov/nwis/site/", params={"format": "rdb", "stateCd": "FL", "siteType": "ST", "siteStatus": "all",
                     "hasDataTypeCd": "iv", "parameterCd": "00065", "siteOutput": "expanded"}, timeout=120).text
    rows = [line.split("\t") for line in t.splitlines() if not line.startswith("#")]
    h, rows = rows[0], rows[2:]
    ix = {k: h.index(k) for k in ("site_no", "station_nm", "dec_lat_va", "dec_long_va", "drain_area_va")}
    out = []
    for r in rows:
        try:
            a = float(r[ix["drain_area_va"]])
        except ValueError:
            continue
        name = r[ix["station_nm"]]
        if 0.3 <= a <= 12 and not any(s in name.upper() for s in SKIP):
            out.append((r[ix["site_no"]], name, float(r[ix["dec_long_va"]]), float(r[ix["dec_lat_va"]]), a * 2.58999))
    return out


def rclip_hours(s, lon, lat):
    t = np.array(s["t"], float)
    tt = np.arange(t[0], t[-1], 0.5)
    la, lo, kt = (np.interp(tt, t, np.array(s[k], float)) for k in ("lat", "lon", "kt"))
    r = np.hypot((lo - lon) * math.cos(math.radians(lat)), la - lat) * 111.2
    return tt, np.cumsum(rain.rate_in_per_day(r, kt) * 0.5 / 24), r


def gauge(site, a, b):
    r = requests.get("https://nwis.waterservices.usgs.gov/nwis/iv/", params={"format": "json", "sites": site, "parameterCd": "00065",
                     "startDT": str(a), "endDT": str(b)}, timeout=40)
    ts = r.json()["value"]["timeSeries"]
    if not ts:
        return None
    v = [float(x["value"]) for x in ts[0]["values"][0]["value"] if float(x["value"]) > -999]
    if len(v) < 48:
        return None
    return max(v) - float(np.median(v[:24])), max(v)


def prism(lon, lat, a, b):
    d = requests.post("https://data.rcc-acis.org/GridData", json={"loc": f"{lon},{lat}", "sdate": str(a), "edate": str(b), "grid": "21", "elems": "pcpn"}, timeout=60).json()
    v = [x[1] for x in d.get("data", [])]
    return None if not v or any(x is None or x < 0 for x in v) else float(sum(v))


def one_site(site, name, lon, lat, area_km2, tracks):
    rows = []
    b = drainage.basin_for(lon, lat, simulate.basin_dem)
    if b is None:
        return rows
    k0 = b.ij(lon, lat)
    if k0 is None:
        return rows
    i0, j0 = divmod(k0, b.w)
    best = None
    for di in range(-7, 8):
        for dj in range(-7, 8):
            i, j = i0 + di, j0 + dj
            if 0 <= i < b.h and 0 <= j < b.w and b.chan[i * b.w + j]:
                k = i * b.w + j
                miss = abs(math.log(b.acc[k] * b.cell_km2 / area_km2))
                if best is None or miss < best[0]:
                    best = (miss, k)
    if best is None:
        return rows
    k = best[1]
    model_area = float(b.acc[k] * b.cell_km2)
    r = int(b.reach_of_cell[k])
    tc = max(1.0, 1.5 * math.sqrt(model_area * 1e6) / drainage.FLOW_M_S / 3600)
    soils = rain.soil_groups([[[lon - 0.02, lat - 0.02], [lon + 0.02, lat - 0.02], [lon + 0.02, lat + 0.02], [lon - 0.02, lat + 0.02]]])
    mix = rain.curve_numbers({"green": "lawn"}, soils)
    for nm, yr in STORMS:
        s = tracks.get((nm, yr))
        if not s:
            continue
        tt, cum, dist = rclip_hours(s, lon, lat)
        near = tt[dist < 500]
        if not len(near) or cum[-1] <= 0:
            continue
        start = dt.datetime.fromisoformat(s["start"].replace("Z", "+00:00"))
        a = (start + dt.timedelta(hours=float(near[0]))).date() - dt.timedelta(days=1)
        e = (start + dt.timedelta(hours=float(near[-1]))).date() + dt.timedelta(days=1)
        try:
            g = gauge(site, a, e)
            p = prism(lon, lat, a, e)
        except Exception:  # noqa: BLE001
            continue
        if g is None or p is None or p < 2:
            continue
        P = cum / cum[-1] * p  # the measured rain, spread over the hours as the storm passed
        R = np.asarray(rain.runoff_mix(P, mix))
        q = drainage.creek_flow(R, tt, model_area, tc)
        stage = b.stage_ft(r, float(q.max())) / drainage.STAGE_FACTOR  # the raw rating, before the calibration this check sets
        rows.append([site, name, nm, yr, round(area_km2, 2), round(model_area, 2), round(p, 1), round(float(q.max()), 1), round(stage, 1), round(g[0], 1)])
        print(rows[-1], flush=True)
    return rows


def main():
    from concurrent.futures import ThreadPoolExecutor

    tracks = {(s["name"], s["year"]): s for s in climate.tracks()["storms"]}
    rows = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for got in pool.map(lambda x: one_site(*x, tracks), small_sites()):
            rows += got
    with open(ROOT / "eval" / "drainage_check.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site", "name", "storm", "year", "usgs_area_km2", "model_area_km2", "rain_in", "model_peak_m3s", "model_rise_ft_uncalibrated", "measured_rise_ft"])
        w.writerows(rows)
    m = np.array([r[8] for r in rows])
    o = np.array([r[9] for r in rows])
    print("n", len(rows), "median model", np.median(m), "median measured", np.median(o), "median error", np.median(m - o).round(2),
          "MAE", np.abs(m - o).mean().round(2), "corr", np.corrcoef(m, o)[0, 1].round(2) if len(rows) > 2 else None)
    print(json.dumps({"ratio_pcts": np.percentile((m + 0.1) / (o + 0.1), [25, 50, 75]).round(2).tolist()}))


if __name__ == "__main__":
    main()
