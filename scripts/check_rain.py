"""Check the hurricane rain model against measured rain.

For 15 Florida storms (2004-2024), runs NHC's R-CLIPER (landfall/rain.py) along each storm's
HURDAT2 best track and compares its total at Florida airports with the daily rain the airport's
gauge measured (NOAA ACIS, from a day before the storm came within 500 km to a day after it
left). Stations with a missing or accumulated day are skipped. Writes eval/rain_check.csv and
prints the measured/R-CLIPER ratios that set rain.WETNESS.

    python scripts/check_rain.py
"""
import csv
import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from landfall import climate, rain

ST = {"MCO": (-81.3081, 28.4294), "TPA": (-82.5332, 27.9755), "RSW": (-81.7552, 26.5362), "DAB": (-81.0581, 29.1799), "SFB": (-81.2375, 28.7776),
      "SPG": (-82.6274, 27.7651), "SRQ": (-82.5544, 27.3954), "TLH": (-84.3503, 30.3965), "GNV": (-82.2719, 29.6900), "JAX": (-81.6879, 30.4941),
      "FMY": (-81.8614, 26.5866), "PIE": (-82.6874, 27.9102), "VRB": (-80.4179, 27.6556), "MLB": (-80.6453, 28.1028), "PNS": (-87.1869, 30.4734)}
CASES = [("IAN", 2022, ["MCO", "TPA", "RSW", "DAB", "SFB", "FMY", "MLB"]), ("MILTON", 2024, ["SPG", "TPA", "MCO", "SRQ", "PIE", "DAB", "MLB"]),
         ("HELENE", 2024, ["TLH", "GNV"]), ("IDALIA", 2023, ["TLH", "GNV", "JAX"]), ("DEBBY", 2024, ["SRQ", "TPA", "TLH", "GNV", "JAX"]),
         ("IRMA", 2017, ["GNV", "JAX", "MCO", "TPA", "FMY", "DAB"]), ("MICHAEL", 2018, ["TLH"]), ("HERMINE", 2016, ["TLH", "GNV"]),
         ("NICOLE", 2022, ["DAB", "MCO", "MLB", "VRB"]), ("ELSA", 2021, ["TPA", "GNV", "SRQ"]), ("FRANCES", 2004, ["MCO", "MLB", "VRB", "TPA"]),
         ("JEANNE", 2004, ["MCO", "MLB", "VRB", "TPA"]), ("CHARLEY", 2004, ["MCO", "FMY", "DAB"]), ("SALLY", 2020, ["PNS"]), ("FAY", 2008, ["MLB", "MCO", "GNV", "TLH"])]
tr = {(s["name"], s["year"]): s for s in climate.tracks()["storms"]}
def rclip(s, lon, lat):
    t = np.array(s["t"], float); la = np.array(s["lat"]); lo = np.array(s["lon"]); kt = np.array(s["kt"], float)
    tt = np.arange(t[0], t[-1], 0.25)
    LA, LO, KT = np.interp(tt, t, la), np.interp(tt, t, lo), np.interp(tt, t, kt)
    r = np.hypot((LO - lon) * math.cos(math.radians(lat)), LA - lat) * 111.2
    rate = rain.rate_in_per_day(r, KT)
    tot = float((rate * 0.25 / 24).sum())
    near = tt[r < 500]
    return tot, near
def obs(sid, start, t0, t1):
    a = (start + dt.timedelta(hours=t0) - dt.timedelta(days=1)).date(); b = (start + dt.timedelta(hours=t1) + dt.timedelta(days=1)).date()
    r = requests.post("https://data.rcc-acis.org/StnData", json={"sid": sid, "sdate": str(a), "edate": str(b), "elems": [{"name": "pcpn"}]}, timeout=60).json()
    d = r.get("data", [])
    if not d or any(x[1] in ("M", "S") or x[1].endswith("A") for x in d):
        return None, 0, str(a), str(b)  # a day missing or accumulated: skip the station
    v = [0.0 if x[1] == "T" else float(x[1]) for x in d]
    return sum(v), len(v), str(a), str(b)
rows = []
for name, yr, sts in CASES:
    s = tr.get((name, yr))
    if not s: print("no track", name, yr); continue
    start = dt.datetime.fromisoformat(s["start"].replace("Z", "+00:00"))
    for sid in sts:
        lon, lat = ST[sid]
        p, near = rclip(s, lon, lat)
        if not len(near): continue
        o, n, a, b = obs(sid, start, near[0], near[-1])
        if o is None: print("skip", name, sid); continue
        rows.append((name, yr, sid, round(p, 1), round(o, 1), a, b))
        print(name, yr, sid, round(p, 1), round(o, 1), a, b, flush=True)
with open(ROOT / "eval" / "rain_check.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["storm", "year", "station", "r_cliper_in", "measured_in", "from", "to"])
    w.writerows(rows)
P = np.array([r[3] for r in rows]); O = np.array([r[4] for r in rows])
print("n", len(rows), "mean pred", P.mean().round(2), "mean obs", O.mean().round(2), "median obs/pred", np.median(O / np.maximum(P, .1)).round(2),
      "p90 obs/pred", np.percentile(O / np.maximum(P, .1), 90).round(2), "max", (O / np.maximum(P, .1)).max().round(2))
R = O / np.maximum(P, .1)
print("ratio pcts 25/50/75/90/95", np.percentile(R, [25, 50, 75, 90, 95]).round(2), "sum ratio", (O.sum() / P.sum()).round(2))
