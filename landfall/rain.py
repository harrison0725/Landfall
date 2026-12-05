"""Flooding from a hurricane's rain, for buildings the storm surge doesn't reach.

Three published pieces:

1. How much rain falls at a building: NHC's R-CLIPER (Tuleya, DeMaria and Kuligowski 2007,
   Weather and Forecasting 22: 56-70, Table 2, the bias-corrected "NHC" constants it has run
   with since 2004). The average rain rate around a storm by distance from its center and its
   top wind, added up as the storm moves past. It has no mountains, fronts or rain bands.
   Checked against measured rain at Florida airports (scripts/check_rain.py, 50 station-storms,
   15 storms 2004-2024): the gauges caught 1.25x R-CLIPER at the middle, 2.3x for the wettest
   quarter and 4.1x for the wettest twentieth, which is what Typical, Very wet and Record use.
2. How much of it the storm drains can't carry: runoff from the NRCS curve number method
   (TR-55, 1986, Table 2-2a) for the soil under the area (USDA SSURGO hydrologic soil groups)
   and the ground around the building (trees, lawn, pavement), minus the runoff of the 5-year
   24-hour rain at the place from NOAA Atlas 14: FDOT's Drainage Manual (2024, Table 3.1)
   designs general storm drains for the 5-year storm.
3. Where that water stands: it runs to the lowest ground nearby. Within a quarter mile of the
   building, on USGS 3DEP lidar ground heights, it fills the low spots first, to the level that
   holds it all (a "blue spot" screening, as Denmark's national rain-flood maps do). A building
   on high ground stays dry; one in a dip gets the water.

Not modeled: rivers rising from rain upstream, how long the water stays, pumps, soil that is
already wet, karst sinkholes that drain fast.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from pathlib import Path

import numpy as np

CACHE = Path(os.environ.get("LANDFALL_DATA", "data")) / "cache" / "atlas14.json"
ATLAS14 = "https://hdsc.nws.noaa.gov/cgi-bin/new/fe_text.csv"
# How wet the storm is, as a multiple of R-CLIPER's average rain. R-CLIPER is an average over
# many storms and runs low for the wettest ones: Ian (2022) dropped 13.2 in at Orlando
# International (NWS Melbourne) where it gives 5.5 in from Ian's best track, and Milton (2024)
# 18.9 in at St. Petersburg's Albert Whitted Airport (NWS Tampa Bay summary) where it gives 4.4.
WETNESS = {"typical": 1.25, "wet": 2.3, "record": 4.1}
# Measured over R-CLIPER at 50 Florida airport gauges in 15 storms (scripts/check_rain.py,
# NOAA ACIS daily totals, HURDAT2 tracks): 25th/50th/75th/90th/95th percentile 0.97/1.25/2.31/3.07/4.09.
DESIGN_ARI = 5  # years: FDOT Drainage Manual 2024 Table 3.1, general storm drain design
SDA = "https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest"
SOIL_CACHE = CACHE.with_name("soils.json")
# TR-55 (1986) Table 2-2a urban curve numbers by hydrologic soil group A, B, C, D
CN = {
    "trees": (51, 68, 79, 84),   # residential, 1-acre lots (20% impervious): the most open, leafiest lots
    "lawn": (61, 75, 83, 87),    # residential, 1/4-acre lots (38% impervious)
    "paved": (89, 92, 94, 95),   # commercial and business (85% impervious)
}
WINDOW_M = 400.0  # how far around a building its rain water gathers (a quarter mile)
_lock = threading.Lock()
_mem: dict[str, dict] = {}

_soil_mem: dict[str, dict] = {}

# R-CLIPER, NHC operational constants (Tuleya et al. 2007 Table 2): rain rate in inches a day,
# radii in km; U = 1 + (Vmax - 35) / 33 with Vmax the top wind in knots
A1, B1 = -1.10, 3.96
A2, B2 = -1.60, 4.80
A3, B3 = 64.5, -13.0
A4, B4 = 150.0, -16.0


def rate_in_per_day(r_km: np.ndarray, vmax_kt: np.ndarray) -> np.ndarray:
    """Average rain rate (inches a day) at distance r_km from the center of a storm with top
    wind vmax_kt (knots), out to 500 km (the radius the fit used). Like NHC's R-CLIPER, it keeps
    raining as the storm weakens inland; the rates shrink with the wind and stop at zero."""
    u = 1.0 + (vmax_kt - 35.0) / 33.0
    t0 = np.maximum(A1 + B1 * u, 0.0)
    tm = np.maximum(A2 + B2 * u, 0.0)
    rm = np.maximum(A3 + B3 * u, 5.0)
    re_ = np.maximum(A4 + B4 * u, 20.0)
    inner = t0 + (tm - t0) * (r_km / rm)
    outer = tm * np.exp(-(r_km - rm) / re_)
    rate = np.where(r_km < rm, inner, outer)
    rate = np.where(r_km > 500, 0.0, rate)
    return np.maximum(rate, 0.0)


# ------------------------------------------------------------------ the place's design rain


def _load() -> None:
    if _mem or not CACHE.exists():
        return
    try:
        saved = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return
    # JSON keeps keys as text: the return periods (years) go back to numbers
    for key, durs in saved.items():
        try:
            _mem[key] = {d: {int(ari): float(v) for ari, v in vals.items()} for d, vals in (durs or {}).items()}
        except (AttributeError, TypeError, ValueError):
            continue


def atlas14(lon: float, lat: float) -> dict | None:
    """NOAA Atlas 14 rain depths (inches) at a place: {"24-hr": {ari: inches}, "2-day": {...}}.
    None outside its coverage or when the service can't be reached."""
    import requests

    key = f"{round(lat, 2)},{round(lon, 2)}"
    with _lock:
        _load()
        if key in _mem:
            return _mem[key] or None
    out: dict = {}
    for attempt in range(2):
        try:
            r = requests.get(ATLAS14, params={"lat": round(lat, 4), "lon": round(lon, 4), "data": "depth", "units": "english", "series": "pds"}, timeout=30)
            r.raise_for_status()
            text = r.text
            aris = None
            for line in text.splitlines():
                if line.startswith("by duration for ARI"):
                    aris = [int(x) for x in line.split(":,")[1].split(",")]
                m = re.match(r"^(24-hr|2-day|3-day):,\s*(.*)$", line)
                if m and aris and m.group(1) not in out:
                    vals = [float(x) for x in m.group(2).split(",")]
                    out[m.group(1)] = dict(zip(aris, vals))
            break
        except Exception:  # noqa: BLE001
            if attempt == 1:
                return None  # not saved: try again next time
    if not out:
        return None  # an answer with no rain table (a moved page, an error): not saved, try again next time
    with _lock:
        _mem[key] = out
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(_mem))
        except OSError:
            pass
    return out


def design_rain(lon: float, lat: float, hours: float = 24.0) -> float | None:
    """The DESIGN_ARI-year rain (inches) for a storm lasting about `hours`."""
    a = atlas14(lon, lat)
    if not a:
        return None
    dur = "24-hr" if hours <= 30 or "2-day" not in a else "2-day" if hours <= 60 or "3-day" not in a else "3-day"
    return a.get(dur, {}).get(DESIGN_ARI)


def return_years(lon: float, lat: float, inches: float, hours: float = 24.0) -> int | None:
    """About how rare that much rain is at the place: the Atlas 14 return period it reaches."""
    a = atlas14(lon, lat)
    if not a:
        return None
    dur = "24-hr" if hours <= 30 or "2-day" not in a else "2-day" if hours <= 60 or "3-day" not in a else "3-day"
    best = None
    for ari, v in sorted(a.get(dur, {}).items()):
        if inches >= v:
            best = ari
    return best


# ------------------------------------------------------------------ rain to standing water


def soil_groups(rings: list) -> dict | None:
    """Share of the ground in each hydrologic soil group (A sandy, fast-draining, to D clay or
    high water table) over a square, from USDA NRCS SSURGO through Soil Data Access: each map
    unit's area in the square, split by its soil components' shares. A dual group (A/D: a high
    water table, common in Florida's flatwoods) counts as its undrained group, since a hurricane's
    rain raises the water table; urban-land components carry no group and are left out (the
    pavement is counted from the ground around each building instead). None when it can't be had."""
    import requests

    xs = [x for r in rings for x, _ in r]
    ys = [y for r in rings for _, y in r]
    w, s_, e, n = min(xs), min(ys), max(xs), max(ys)
    key = ",".join(f"{v:.3f}" for v in (w, s_, e, n))
    with _lock:
        if not _soil_mem and SOIL_CACHE.exists():
            try:
                _soil_mem.update(json.loads(SOIL_CACHE.read_text()))
            except (OSError, ValueError):
                pass
        if key in _soil_mem:
            return _soil_mem[key]
    wkt = f"POLYGON(({w} {s_},{e} {s_},{e} {n},{w} {n},{w} {s_}))"
    g = f"geometry::STGeomFromText('{wkt}', 4326)"
    q = (f"SELECT c.hydgrp, c.comppct_r, a.area FROM (SELECT mukey, SUM(mupolygongeo.STIntersection({g}).STArea()) AS area "
         f"FROM mupolygon WHERE mupolygongeo.STIntersects({g}) = 1 GROUP BY mukey) a JOIN component c ON c.mukey = a.mukey")
    rows = None
    for _attempt in range(2):
        try:
            r = requests.post(SDA, json={"format": "JSON", "query": q}, timeout=60)
            r.raise_for_status()
            rows = r.json().get("Table") or []
            break
        except Exception:  # noqa: BLE001
            continue
    if not rows:
        return None
    tot: dict[str, float] = {}
    for grp, pct, area in rows:
        if not grp or not pct or not area:
            continue
        g1 = grp.split("/")[-1].strip().upper()[:1]
        if g1 in "ABCD":
            tot[g1] = tot.get(g1, 0.0) + float(pct) * float(area)
    t = sum(tot.values())
    if t <= 0:
        return None
    out = {k: round(v / t, 3) for k, v in sorted(tot.items())}
    with _lock:
        _soil_mem[key] = out
        try:
            SOIL_CACHE.parent.mkdir(parents=True, exist_ok=True)
            SOIL_CACHE.write_text(json.dumps(_soil_mem))
        except OSError:
            pass
    return out


def curve_numbers(b: dict, soils: dict | None) -> list[tuple[float, float]]:
    """TR-55 curve numbers for the ground around a building, one per soil group under it, with
    each group's share. Without soil data, group C (TR-55's middle) for all of it."""
    g = (b.get("green") or "").lower()
    cover = "trees" if g.startswith("mostly trees") else "paved" if g.startswith("little green") else "lawn"
    mix = soils or {"C": 1.0}
    return [(w, float(CN[cover]["ABCD".index(grp)])) for grp, w in mix.items() if w > 0]


def runoff_mix(p_in, mix: list[tuple[float, float]]):
    """TR-55 runoff (inches) from rain p_in (a number or an array), averaged over the soil
    groups' shares."""
    q = sum(w * runoff_in(p_in, cn) for w, cn in mix) if mix else np.zeros_like(np.asarray(p_in, float))
    return q if np.ndim(q) else float(q)


def runoff_in(p_in: float | np.ndarray, cn: float) -> float | np.ndarray:
    """TR-55 runoff (inches) from rain p_in on ground with curve number cn."""
    s = 1000.0 / cn - 10.0
    ia = 0.2 * s
    p = np.asarray(p_in, float)
    q = np.where(p > ia, (p - ia) ** 2 / np.maximum(p - ia + s, 1e-9), 0.0)
    return q if q.ndim else float(q)


class Ground:
    """Ground heights (ft) on a grid, from simulate.terrain()."""

    def __init__(self, dem: dict):
        self.w0, self.s0, self.e0, self.n0 = dem["bbox"]
        self.w, self.h = dem["w"], dem["h"]
        a = np.array([np.nan if v is None else v / 10.0 for v in dem["dft"]], float)
        self.z = a.reshape(self.h, self.w)
        self.cell_m = float(dem["cell_m"])

    def ij(self, lon: float, lat: float) -> tuple[int, int]:
        i = int(round((self.n0 - lat) / (self.n0 - self.s0) * (self.h - 1)))
        j = int(round((lon - self.w0) / (self.e0 - self.w0) * (self.w - 1)))
        return i, j

    def fill_curve(self, lon: float, lat: float, radius_m: float = WINDOW_M):
        """The ground under the building, and the cells within radius_m of it sorted low to high
        (for filling the low spots)."""
        i0, j0 = self.ij(lon, lat)
        if not (0 <= i0 < self.h and 0 <= j0 < self.w):
            return None
        k = max(1, int(radius_m / self.cell_m))
        ii, jj = np.mgrid[max(0, i0 - k):min(self.h, i0 + k + 1), max(0, j0 - k):min(self.w, j0 + k + 1)]
        inside = (ii - i0) ** 2 + (jj - j0) ** 2 <= k * k
        zs = self.z[ii[inside], jj[inside]]
        zs = np.sort(zs[np.isfinite(zs)])
        z0 = self.z[i0, j0]
        if not np.isfinite(z0) or len(zs) < 10:
            return None
        return float(z0), zs


def standing_ft(curve, excess_in: float) -> float:
    """Water (ft above the ground at the building) once excess_in inches of runoff, spread over
    the window around it, has run into its lowest spots."""
    if curve is None or excess_in <= 0:
        return 0.0
    z0, zs = curve
    need = excess_in / 12.0 * len(zs)  # ft x cells: the water, as depth over the window's area
    # the level L where sum(max(0, L - z)) = need: filling the k lowest cells gives
    # L = (need + their heights) / k, good while L stays below the next cell up
    k = np.arange(1, len(zs) + 1)
    lvl = (need + np.cumsum(zs)) / k
    ok = np.nonzero(np.append(lvl[:-1] <= zs[1:], True))[0][0]
    return round(max(0.0, float(lvl[ok]) - z0), 1)
