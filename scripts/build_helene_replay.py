"""Build landfall/history/helene_replay.json: what the "Watch Helene hit Cedar Key"
replay plays back, hour by hour.

- Water level and normal tide at the Cedar Key tide gauge (NOAA CO-OPS 8727520,
  6-minute verified water level and tide predictions, ft NAVD88).
- Wind at the same station (6-minute sustained and gust, knots -> mph).
- The 771 Cedar Key buildings rated after the storm (DesignSafe PRJ-6245
  validation set, eval/field/cedar_key_buildings.csv): spot, ground and first
  floor height (ft NAVD88), year built, floors and the overall damage rating.
The storm track is read at run time from history/hurricane_tracks.json (HURDAT2).

Run: python scripts/build_helene_replay.py
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "landfall" / "history" / "helene_replay.json"
STATION = "8727520"
START = datetime(2024, 9, 25, 18, tzinfo=timezone.utc)
END = datetime(2024, 9, 27, 18, tzinfo=timezone.utc)
API = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
KT_MPH = 1.15078


def coops(product: str, **extra) -> list[dict]:
    q = {"product": product, "application": "landfall", "station": STATION, "time_zone": "gmt", "units": "english", "format": "json",
         "begin_date": START.strftime("%Y%m%d %H:%M"), "end_date": END.strftime("%Y%m%d %H:%M"), **extra}
    r = requests.get(API, params=q, timeout=60)
    r.raise_for_status()
    d = r.json()
    if "error" in d:
        raise RuntimeError(d["error"])
    return d.get("data") or d.get("predictions") or []


def hours(t: str) -> float:
    return round((datetime.strptime(t, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc) - START).total_seconds() / 3600, 2)


def num(v: str):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x  # NaN -> None


def main() -> None:
    water = coops("water_level", datum="NAVD")
    tide = coops("predictions", datum="NAVD", interval="6")
    wind = coops("wind")
    steps = int((END - START).total_seconds() // 360) + 1
    grid = [(START + timedelta(minutes=6 * k)).strftime("%Y-%m-%d %H:%M") for k in range(steps)]
    wv = {r["t"]: num(r["v"]) for r in water}
    tv = {r["t"]: num(r["v"]) for r in tide}
    ws = {r["t"]: (num(r["s"]), num(r["g"])) for r in wind}
    rnd = lambda v, k=2: None if v is None else round(v, k)
    gauge = {
        "water_ft": [rnd(wv.get(t)) for t in grid],
        "tide_ft": [rnd(tv.get(t)) for t in grid],
        "wind_mph": [rnd((ws.get(t) or (None, None))[0] and ws[t][0] * KT_MPH, 0) for t in grid],
        "gust_mph": [rnd((ws.get(t) or (None, None))[1] and ws[t][1] * KT_MPH, 0) for t in grid],
    }
    peak = max((wv[t], -k) for k, t in enumerate(grid) if wv.get(t) is not None)  # first time of the highest reading
    peak = (round(peak[0], 2), -peak[1])
    gust = max((v, k) for k, v in enumerate(gauge["gust_mph"]) if v is not None)

    bldgs = []
    with open(ROOT / "eval" / "field" / "cedar_key_buildings.csv", newline="") as f:
        for r in csv.DictReader(f):
            ffe = num(r["FFE_NAVD88_ft"])
            bldgs.append([
                round(float(r["x"]), 6), round(float(r["y"]), 6),
                rnd(num(r["grd_el_ft"]), 1), rnd(ffe, 1),
                int(num(r["year_built"]) or 0) or None, int(num(r["num_stories"]) or 1),
                int(num(r["DS_overall"]) or 0), (r["material"] or "").strip() or None,
            ])
    OUT.write_text(json.dumps({
        "source": {
            "gauge": f"NOAA CO-OPS tide gauge {STATION} (Cedar Key, FL): 6-minute verified water level, tide predictions and wind",
            "buildings": "DesignSafe PRJ-6245 Hurricane Helene Cedar Key survey (771 buildings, overall damage 0-6; StEER-checked)",
            "track": "NOAA NHC best track (HURDAT2), AL092024",
        },
        "start": START.strftime("%Y-%m-%dT%H:%MZ"), "step_min": 6, "station": {"id": STATION, "lon": -83.0317, "lat": 29.135},
        "gauge": gauge,
        "peak": {"ft": peak[0], "at": grid[peak[1]] + "Z"},
        "strongest_gust": {"mph": gust[0], "at": grid[gust[1]] + "Z"},
        "buildings_cols": ["lon", "lat", "ground_ft", "floor_ft", "year_built", "floors", "damage", "material"],
        "buildings": bldgs,
    }, separators=(",", ":")))
    print(OUT, OUT.stat().st_size, "bytes; peak", peak[0], "at", grid[peak[1]], "; gust", gust[0], "mph at", grid[gust[1]])


if __name__ == "__main__":
    main()
