"""Flooding from a hurricane's rain, for buildings the storm surge doesn't reach.

Three published pieces:

1. How much rain falls at a building: NHC's R-CLIPER (Tuleya, DeMaria and Kuligowski 2007,
   Weather and Forecasting 22: 56-70, Table 2, the bias-corrected "NHC" constants it has run
   with since 2004). The average rain rate around a storm by distance from its center and its
   top wind, added up as the storm moves past. It has no mountains, fronts or rain bands, so it
   gives the typical rain for a storm of that strength and speed; slow storms drop more.
2. How much of it the storm drains can't carry: runoff from the NRCS curve number method
   (TR-55, 1986) for the ground around the building (trees, lawn, pavement), minus the runoff of
   the 10-year 24-hour rain at the place from NOAA Atlas 14, a common design storm for local
   storm drains and ditches (an assumption: actual drains vary from about 2- to 25-year).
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
WETNESS = {"typical": 1.0, "wet": 2.4, "record": 4.3}
DESIGN_ARI = 10  # years: the storm the drains are built to carry (assumption, see above)
WINDOW_M = 400.0  # how far around a building its rain water gathers (a quarter mile)
_lock = threading.Lock()
_mem: dict[str, dict] = {}

# R-CLIPER, NHC operational constants (Tuleya et al. 2007 Table 2): rain rate in inches a day,
# radii in km; U = 1 + (Vmax - 35) / 33 with Vmax the top wind in knots
A1, B1 = -1.10, 3.96
A2, B2 = -1.60, 4.80
A3, B3 = 64.5, -13.0
A4, B4 = 150.0, -16.0


def rate_in_per_day(r_km: np.ndarray, vmax_kt: np.ndarray) -> np.ndarray:
    """Average rain rate (inches a day) at distance r_km from the center of a storm with top
    wind vmax_kt (knots). Weaker than a tropical storm (34 kt): no rain counted."""
    u = 1.0 + (vmax_kt - 35.0) / 33.0
    t0 = np.maximum(A1 + B1 * u, 0.0)
    tm = np.maximum(A2 + B2 * u, 0.0)
    rm = np.maximum(A3 + B3 * u, 5.0)
    re_ = np.maximum(A4 + B4 * u, 20.0)
    inner = t0 + (tm - t0) * (r_km / rm)
    outer = tm * np.exp(-(r_km - rm) / re_)
    rate = np.where(r_km < rm, inner, outer)
    rate = np.where(r_km > 500, 0.0, rate)
    return np.where(vmax_kt >= 34, np.maximum(rate, 0.0), 0.0)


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


def curve_number(b: dict) -> float:
    """NRCS TR-55 curve number for the ground around a building, hydrologic soil group C:
    woods in good shape 70, open space (lawns) in fair shape 79, commercial/paved 94."""
    g = (b.get("green") or "").lower()
    if g.startswith("mostly trees"):
        return 70.0
    if g.startswith("little green"):
        return 94.0
    return 79.0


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
