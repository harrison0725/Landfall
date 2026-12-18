"""A disaster the user makes up: they pick the kind, draw where it goes and
how strong it is along the way, and pick the grid squares whose buildings to
test. Every building gets the wind, shaking or water that reaches it, and
then the same damage curves as the square estimates (landfall/hazards.py).

- Hurricane: the user's track, with the storm's top wind (1-minute, as the
  National Hurricane Center gives it) at each point, changing smoothly in
  between, a forward speed and a size. Wind at each building from the same
  modified Rankine vortex as "Over the years" (landfall/climate.py:
  Willoughby and Rahn 2004 radius of maximum wind, half the forward speed
  added on the right of the track, scaled by 0.81 to NIST/ARA measured
  gusts over land). Storm surge as a share of the National Hurricane
  Center's Category 1 worst case in the square, from the wind at the
  buildings: its strongest 12 hours blowing in off the water and its peak
  (fit at ten Gulf tide gauges, scripts/research_surge_big.py; "Over the
  years" still uses the older Cedar Key gauge fit on the storm's top wind).
- Tornado: the user's path, with its top wind (3-second gust, as in the
  Enhanced Fujita scale) and width at each point. Across the path the wind
  drops from the top wind at the center line to EF0 at the edge, in the
  shares NWS damage surveys of 876 tornadoes show (landfall/tornadoes.py).
- Earthquake: where the fault breaks (one point, or a line for a long
  break) and the magnitude. Shaking at each building from the NGA-West2
  ground motion model of Boore, Stewart, Seyhan and Atkinson (2014), for
  peak ground acceleration, style of faulting unspecified, on the ground the
  user picks (Vs30).
- Flood: where the water is and how deep it is there (one point, or a line
  such as a river, with its own depth at each point). The water surface is
  the ground there plus that depth; every building within reach whose
  ground (USGS 3DEP lidar) is lower gets water as deep as the difference.
  A "bathtub" fill: it doesn't know about levees, pumps or how long the
  water stays.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import OrderedDict
from datetime import datetime
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import climate, drainage, hazards, odds, rain, tornadoes

log = logging.getLogger(__name__)

KINDS = ("hurricane", "tornado", "earthquake", "flood")
MAX_SQUARES = 20  # a hurricane's range is tens of miles across: room for squares across it
MAX_POINTS = 40
MI_PER_DEG = 69.17
KM_PER_MI = 1.609344
MPH_PER_KT = hazards.MPH_PER_KT
SIZE = {"small": 0.51, "average": 1.0, "large": 2.09}  # times the usual radius of strongest wind for its strength (Willoughby and Rahn 2004):
# 10th and 90th percentiles of 140 US hurricane landfalls' best-track radius around their median (scripts/storm_size.py)
GROUND_VS30 = {"rock": 760.0, "firm": 400.0, "soft": 250.0}  # m/s in the top 30 m
COAST_SURGE_MI = 40  # the eye farther inland than this pushes no surge
INFLOW_DEG = 22.6  # hurricane winds near the ground spiral in toward the eye by about this much: 1,600+ dropsondes in 18
# hurricanes measured 22.6 +/- 2.2 degrees on average (Zhang and Uhlhorn 2012, Mon. Wea. Rev. 140); the surge rule (climate.SURGE_SHARE) is fit with it
SURGE_BY_DIRECTION = True  # surge only from wind blowing in off the water (False: the older right-of-track rule)
TORNADO_MPH = 30.0  # how fast a tornado moves along its path, for the replay only
QUAKE_KM_S = 3.5  # shear waves, for the replay only

# ------------------------------------------------------------------ buildings in the picked squares

_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_LOCK = threading.Lock()
_PENDING: dict[tuple, threading.Event] = {}


def _ring_key(ring: list[list[float]]) -> tuple:
    return tuple((round(x, 5), round(y, 5)) for x, y in ring)


def square_buildings(ring: list[list[float]]) -> dict:
    """odds.buildings_in, kept for a while so drawing a new path over the
    same squares runs in a moment. Two requests for one square share a fetch."""
    key = _ring_key(ring)
    while True:
        with _LOCK:
            if key in _CACHE:
                _CACHE.move_to_end(key)
                return _CACHE[key]
            ev = _PENDING.get(key)
            if ev is None:
                ev = _PENDING[key] = threading.Event()
                mine = True
            else:
                mine = False
        if not mine:
            ev.wait(240)
            with _LOCK:
                if key in _CACHE or key in _PENDING:
                    continue
            raise RuntimeError("couldn't get this square's buildings")
        try:
            got = odds.buildings_in(ring)
            with _LOCK:
                _CACHE[key] = got
                while len(_CACHE) > 400:
                    _CACHE.popitem(last=False)
            return got
        finally:
            with _LOCK:
                _PENDING.pop(key, None)
            ev.set()


# ------------------------------------------------------------------ geometry


def _xy(lon, lat, lat0: float):
    """Miles east and north of (0, lat0)."""
    k = math.cos(math.radians(lat0))
    return np.asarray(lon, float) * k * MI_PER_DEG, np.asarray(lat, float) * MI_PER_DEG


def _nearest_on_path(px: np.ndarray, py: np.ndarray, sx: np.ndarray, sy: np.ndarray):
    """For points (px, py) and a path of vertices (sx, sy) in miles: distance
    to the path, which segment, how far along it (0-1), and the distance
    along the whole path to that spot."""
    n = len(sx)
    if n == 1:
        d = np.hypot(px - sx[0], py - sy[0])
        z = np.zeros(len(px))
        return d, z.astype(int), z, z
    ax, ay, bx, by = sx[:-1], sy[:-1], sx[1:], sy[1:]
    vx, vy = bx - ax, by - ay
    L2 = np.maximum(vx * vx + vy * vy, 1e-12)
    t = np.clip(((px[:, None] - ax) * vx + (py[:, None] - ay) * vy) / L2, 0, 1)
    cx, cy = ax + t * vx, ay + t * vy
    d = np.hypot(px[:, None] - cx, py[:, None] - cy)
    seg = d.argmin(1)
    rows = np.arange(len(px))
    cum = np.concatenate([[0], np.cumsum(np.sqrt(L2))])
    tt = t[rows, seg]
    return d[rows, seg], seg, tt, cum[seg] + tt * np.sqrt(L2[seg])


def _at(values: list[float], seg: np.ndarray, t: np.ndarray) -> np.ndarray:
    v = np.asarray(values, float)
    if len(v) == 1:
        return np.full(len(seg), v[0])
    return v[seg] + t * (v[seg + 1] - v[seg])


# ------------------------------------------------------------------ hurricane


def _category(mph: float) -> str:
    kt = mph / MPH_PER_KT
    c = climate.category(kt)
    return f"Category {c}" if c else ("tropical storm" if kt >= 34 else "tropical depression")


@lru_cache(maxsize=1)
def _coast_segments():
    from shapely import STRtree
    from shapely.geometry import LineString

    segs = [(a, b) for line in hazards._table("coast.json")["lines"] for a, b in zip(line, line[1:])]
    return segs, STRtree([LineString(sg) for sg in segs])


def seaward(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Unit vectors (east, north) from each building toward open water: the side of
    the nearest coastline the sea is on (Natural Earth draws coasts with the land on
    the left)."""
    from shapely.geometry import Point

    segs, tree = _coast_segments()
    out = np.zeros((len(lon), 2))
    for i, (x, y) in enumerate(zip(lon, lat)):
        (ax, ay), (bx, by) = segs[int(tree.nearest(Point(float(x), float(y))))]
        k = math.cos(math.radians(float(y)))
        dx, dy = (bx - ax) * k, by - ay
        n = math.hypot(dx, dy) or 1.0
        out[i] = (dy / n, -dx / n)
    return out


def _running_mean(a: np.ndarray, n: int) -> np.ndarray:
    """Mean over the last n steps (fewer at the start), along each row."""
    c = np.cumsum(a, axis=1)
    out = c.copy()
    out[:, n:] = c[:, n:] - c[:, :-n]
    return out / np.minimum(np.arange(1, a.shape[1] + 1), n)[None, :]


def onshore_share(on: np.ndarray) -> np.ndarray:
    """How much of a storm's push on the water reaches a building, by how straight
    the wind blows in off the water: 1 = straight onshore (or within about 45
    degrees of it), about a fifth along the shore, none blowing out to sea."""
    return np.clip((on + 0.2) / 0.9, 0.0, 1.0)


def _size(size) -> float:
    """Times the usual radius of strongest wind: a named size, or a number (research fits)."""
    return float(size) if isinstance(size, (int, float)) else SIZE.get(size, 1.0)


def _lead_in(path: list[dict], size: str) -> list[dict]:
    """The storm as drawn starts at full strength, so it came from somewhere: add the stretch it
    travelled just before the first point (two eye radii back along the first leg, at the first
    point's strength). Without it, a building under the starting point sits in the calm eye and,
    on a short path, never feels the eyewall at all (a 150 mph storm started over a town came out
    at 0% there)."""
    if len(path) < 2:
        return path
    a, b = path[0], path[1]
    lat0 = float(a["lat"])
    k = math.cos(math.radians(lat0))
    dx, dy = (b["lon"] - a["lon"]) * k, b["lat"] - a["lat"]
    d = math.hypot(dx, dy)
    if d <= 0:
        return path
    lead_deg = 2 * climate.rmw_nm(a["mph"] / MPH_PER_KT, lat0) * _size(size) * 1.15078 / MI_PER_DEG
    first = {**a, "lon": a["lon"] - dx / d * lead_deg / k, "lat": a["lat"] - dy / d * lead_deg}
    return [first] + list(path)


def hurricane_field(path: list[dict], forward_mph: float, size: str, lon: np.ndarray, lat: np.ndarray, series: dict | None = None, wet: float = 1.0,
                    parts: dict | None = None):
    """Peak gust at each building (mph), how high the storm's water stands
    there as a share of the Category 1 worst case (climate.surge_share), and
    the hour of the peak gust; plus the sampled track for the replay.

    The water comes from the wind at the building itself: the strongest
    12-hour stretch of wind blowing in off the water (mean of its square,
    kt^2) and the strongest wind there (kt), fit at ten Gulf tide gauges
    (scripts/research_surge_big.py). `parts`, if given, gets both per
    building."""
    path = _lead_in(path, size)
    lat0 = float(np.mean([p["lat"] for p in path]))
    sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
    seglen = np.hypot(np.diff(sx), np.diff(sy))
    total = float(seglen.sum())
    steps = int(min(3000, max(60, total / 0.5)))  # every half mile
    s = np.linspace(0, total, steps)
    cum = np.concatenate([[0], np.cumsum(seglen)])
    seg = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(seglen) - 1)
    t = (s - cum[seg]) / np.maximum(seglen[seg], 1e-9)
    cx, cy = sx[seg] + t * np.diff(sx)[seg], sy[seg] + t * np.diff(sy)[seg]
    mph = _at([p["mph"] for p in path], seg, t)
    kt = mph / MPH_PER_KT
    hx, hy = np.diff(sx)[seg] / np.maximum(seglen[seg], 1e-9), np.diff(sy)[seg] / np.maximum(seglen[seg], 1e-9)
    clat = cy / MI_PER_DEG
    clon = cx / (math.cos(math.radians(lat0)) * MI_PER_DEG)
    rmax_nm = np.array([climate.rmw_nm(k, la) for k, la in zip(kt, clat)]) * _size(size)
    vt = forward_mph / MPH_PER_KT
    # is the eye near the coast (or over water) here? surge needs wind blowing in off the water
    near_coast = np.array([hazards.coast_miles(round(float(a), 2), round(float(b), 2)) <= COAST_SURGE_MI for a, b in zip(clon, clat)])

    bx, by = _xy(lon, lat, lat0)
    nm = 1 / 1.15078  # nautical miles per mile
    rm = rmax_nm[None, :]
    vmax = np.maximum(kt - 0.5 * vt, 0.0)[None, :]
    weak = kt < 34
    gust = np.zeros(len(bx))
    surge_kt = np.zeros(len(bx))
    onshore = np.zeros(len(bx))  # how straight onshore the wind was when it pushed the most water here
    sea = seaward(lon, lat) if SURGE_BY_DIRECTION else None
    ca, sa = math.cos(math.radians(INFLOW_DEG)), math.sin(math.radians(INFLOW_DEG))
    peak = np.zeros(len(bx), int)
    on12 = np.zeros(len(bx))  # strongest 12-hour mean of (onshore wind)^2, kt^2
    local = np.zeros(len(bx))  # strongest wind at the building, kt (sustained)
    push_kt = np.zeros(len(bx))
    rain_in = np.zeros(len(bx))  # rain at each building over the whole storm (R-CLIPER)
    dt_h = (total / max(steps - 1, 1)) / max(forward_mph, 1e-6)
    for i0 in range(0, len(bx), 200):  # a few hundred buildings at a time keeps memory small
        ex = (bx[i0:i0 + 200, None] - cx[None, :]) * nm  # [building, step], nm
        ey = (by[i0:i0 + 200, None] - cy[None, :]) * nm
        r = np.hypot(ex, ey)
        v = np.where(r < rm, vmax * r / rm, vmax * np.sqrt(rm / np.maximum(r, 1e-6)))
        v = np.maximum(v + 0.5 * vt * np.where(r > 0, (hy[None, :] * ex - hx[None, :] * ey) / np.maximum(r, 1e-6), 0.0), 0.0)
        v[r > climate.REACH_NM] = 0
        v[:, weak] = np.minimum(v[:, weak], kt[None, weak])
        pk = v.argmax(1)
        peak[i0:i0 + 200] = pk
        gust[i0:i0 + 200] = v[np.arange(len(pk)), pk] * MPH_PER_KT * climate.GUST * climate.LAND
        rr_ = rain.rate_in_per_day(r * 1.852, kt[None, :]) * (dt_h / 24.0 * wet)  # inches in each step
        rain_in[i0:i0 + 200] = rr_.sum(1)
        if series is not None and i0 == 0:  # the first building, step by step (for one building's story)
            series["hour"] = s / max(forward_mph, 1e-6)
            series["gust"] = v[0] * MPH_PER_KT * climate.GUST * climate.LAND
            series["miles"] = r[0] / nm
            series["lon"], series["lat"] = clon, clat
            series["push"] = np.zeros(len(s))
            series["rain"] = np.cumsum(rr_[0])
        if SURGE_BY_DIRECTION:
            # wind at the building: around the eye counterclockwise, turned in toward it
            rr = np.maximum(r, 1e-6)
            wx, wy = ca * (-ey / rr) - sa * (ex / rr), ca * (ex / rr) - sa * (ey / rr)
            sv = sea[i0:i0 + 200]
            on = -(wx * sv[:, 0:1] + wy * sv[:, 1:2])  # +1: blowing straight in off the water
            ow2 = np.where(kt[None, :] >= 34, np.clip(v * on, 0.0, None), 0.0) ** 2
            m12 = _running_mean(ow2, max(1, int(round(12 / max(dt_h, 1e-6)))))
            on12[i0:i0 + 200] = m12.max(1)
            # the older rule's number (storm's top wind while it pushed water here), kept for scripts/surge_gauges.py
            old_push = np.where((r <= climate.SURGE_REACH_NM) & near_coast[None, :] & (kt[None, :] >= 34), kt[None, :] * onshore_share(on), 0.0)
            push_kt[i0:i0 + 200] = old_push.max(1)
            local[i0:i0 + 200] = v.max(1)
            share = climate.surge_share(m12, np.maximum.accumulate(v, axis=1))
            surge_kt[i0:i0 + 200] = climate.surge_share(on12[i0:i0 + 200], local[i0:i0 + 200])
            if series is not None and i0 == 0:
                series["push"] = share[0]  # the water's share of the Category 1 level, moment by moment
            pk2 = m12.argmax(1)
            onshore[i0:i0 + 200] = np.where(m12.max(1) > 0, on[np.arange(len(pk2)), pk2], np.nan)
        else:
            right = (hx[None, :] * ey - hy[None, :] * ex) < 0
            pushes = ((r <= rm) | (right & (r <= climate.SURGE_REACH_NM))) & near_coast[None, :] & (kt[None, :] >= 34)
            push = np.where(pushes, kt[None, :], 0)
            surge_kt[i0:i0 + 200] = climate.surge_kt_share(push.max(1))
            if series is not None and i0 == 0:
                series["push"] = climate.surge_kt_share(push[0])
    if parts is not None:
        parts["on12_kt2"], parts["local_kt"], parts["push_kt"] = on12, local, push_kt
    hours = s[peak] / max(forward_mph, 1e-6)
    # how far out the storm's own winds reach, from the same wind profile as above (for drawing its size)
    vm = np.maximum(kt - 0.5 * vt, 0.0)
    r64 = np.where(vm > 64, np.minimum(rmax_nm * (vm / 64) ** 2, climate.REACH_NM), 0.0) / nm
    r34 = np.where(vm > 34, np.minimum(rmax_nm * (vm / 34) ** 2, climate.REACH_NM), 0.0) / nm
    if series is not None:
        series["r74"], series["eye"] = r64, rmax_nm / nm
    k = max(1, steps // 200)
    track = [{"lon": round(float(a), 5), "lat": round(float(b), 5), "mph": round(float(m)), "label": _category(float(m)),
              "hour": round(float(d / max(forward_mph, 1e-6)), 2), "eye_mi": round(float(e), 1), "r74_mi": round(float(h), 1),
              "r39_mi": round(float(g), 1)} for a, b, m, d, e, h, g in
             zip(clon[::k], clat[::k], mph[::k], s[::k], rmax_nm[::k] / nm, r64[::k], r34[::k])]
    return gust, surge_kt, hours, track, total / max(forward_mph, 1e-6), onshore, rain_in


# ------------------------------------------------------------------ tornado


def _ef(mph: float) -> int:
    e = -1
    for k, (lo, _hi) in enumerate(tornadoes.EF_MPH):
        if mph >= lo:
            e = k
    return e


def tornado_gust(top: float, u: float) -> float:
    """Gust at a share u of the half-width from the center line (0) to the
    edge (1), for a tornado whose top wind is `top` mph: the top wind on the
    center line, each EF level's lowest wind where survey maps show that
    level ends, down to below EF0 at the recorded edge."""
    if u > 1:
        return 0.0
    e = _ef(top)
    if e < 0:
        return top * (1 - 0.2 * u)
    shares = tornadoes.wind_shares()[e]  # shares[k]: out to this share of the half-width the wind is EF k or more
    xs, ys = [0.0], [top]
    for k in range(e, -1, -1):
        sh, lo = shares[k], tornadoes.EF_MPH[k][0]
        if sh > xs[-1] and lo < ys[-1]:
            xs.append(sh)
            ys.append(lo)
    if xs[-1] < 1:
        xs.append(1.0)
        ys.append(min(ys[-1], 55.0))
    return float(np.interp(u, xs, ys))


# ------------------------------------------------------------------ earthquake

# Boore, Stewart, Seyhan and Atkinson (2014), Earthquake Spectra 30(3), PGA row (g): magnitude
# scaling, path, linear and nonlinear site terms; unspecified faulting, California attenuation.
BSSA14_PGA = {"e0": 0.4473, "e4": 1.431, "e5": 0.05053, "e6": -0.1662, "Mh": 5.5, "c1": -1.134, "c2": 0.1917, "c3": -0.008088,
              "h": 4.5, "c": -0.6, "Vc": 1500.0, "f4": -0.15, "f5": -0.00701}


def bssa14_pga(mag: float, rjb_km: np.ndarray, vs30: float) -> np.ndarray:
    C = BSSA14_PGA
    dm = mag - C["Mh"]
    fm = C["e0"] + (C["e4"] * dm + C["e5"] * dm * dm if mag <= C["Mh"] else C["e6"] * dm)
    r = np.sqrt(np.asarray(rjb_km, float) ** 2 + C["h"] ** 2)
    fp = (C["c1"] + C["c2"] * (mag - 4.5)) * np.log(r) + C["c3"] * (r - 1)
    rock = np.exp(fm + fp)
    flin = C["c"] * math.log(min(vs30, C["Vc"]) / 760.0)
    f2 = C["f4"] * (math.exp(C["f5"] * (min(vs30, 760.0) - 360)) - math.exp(C["f5"] * 400))
    fnl = f2 * np.log((rock + 0.1) / 0.1)
    return np.exp(fm + fp + flin + fnl)


def mmi_of(pga: float) -> float:
    """Inverse of hazards._pga_for_mmi (Worden et al. 2012)."""
    return 3.70 * math.log10(max(pga, 1e-4) * 980.665) - 1.60


MMI_WORDS = [(10, "extreme"), (9, "violent"), (8, "severe"), (7, "very strong"), (6, "strong"), (5, "moderate"), (4, "light"), (0, "weak")]


def shaking_words(mmi: float) -> str:
    return next(w for lo, w in MMI_WORDS if mmi >= lo - 0.5)


# ------------------------------------------------------------------ flood ground heights

ELEV = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/getSamples"


_GROUND: dict[tuple, float | None] = {}


def _ground_chunk(chunk: list[tuple[float, float]]) -> list[float | None]:
    import json

    import requests

    geom = json.dumps({"points": [list(p) for p in chunk], "spatialReference": {"wkid": 4326}})
    for attempt in range(3):
        try:
            r = requests.post(ELEV, data={"geometry": geom, "geometryType": "esriGeometryMultipoint", "returnFirstValueOnly": "true",
                                          "f": "json"}, timeout=90)
            vals: dict[int, float] = {}
            for smp in r.json().get("samples", []):
                try:
                    v = float(smp["value"])
                except (TypeError, ValueError):
                    continue
                if v > -1000:
                    vals[int(smp["locationId"])] = v / 0.3048
            return [vals.get(k) for k in range(len(chunk))]
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
    return [None] * len(chunk)


def ground_ft(points: list[tuple[float, float]]) -> list[float | None]:
    """Ground height (ft above sea level) at each point from USGS 3DEP lidar.
    The service takes 10-20 s a call however many points, so calls go out
    together, and heights are kept for the next run."""
    keys = [(round(x, 6), round(y, 6)) for x, y in points]
    need = list(dict.fromkeys(k for k in keys if k not in _GROUND))
    chunks = [need[i:i + 120] for i in range(0, len(need), 120)]
    if chunks:
        with ThreadPoolExecutor(max_workers=min(8, len(chunks))) as pool:
            for chunk, vals in zip(chunks, pool.map(_ground_chunk, chunks)):
                for k, v in zip(chunk, vals):
                    _GROUND[k] = v
        while len(_GROUND) > 200_000:
            _GROUND.pop(next(iter(_GROUND)))
    return [_GROUND.get(k) for k in keys]


# ------------------------------------------------------------------ ground heights for the 3D view

DEM_EXPORT = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
DEM_CELL_M = 20.0
DEM_MAX = 256
_DEM: OrderedDict[tuple, dict] = OrderedDict()


def terrain(rings: list[list[list[float]]]) -> dict:
    """Ground heights (ft above average sea level, NAVD88) on a grid of about 20 m cells over the
    picked squares, from USGS 3DEP lidar in one call. Rows run north to south. Kept for a while."""
    import io

    import requests
    from PIL import Image

    xs = [x for r in rings for x, _y in r]
    ys = [y for r in rings for _x, y in r]
    pad = 0.012  # about 1 km past the squares, so the water reads as a flood and not a box
    w, s, e, n = min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    key = tuple(round(v, 4) for v in (w, s, e, n))
    if key in _DEM:
        _DEM.move_to_end(key)
        return _DEM[key]
    k = math.cos(math.radians((s + n) / 2))
    width_m, height_m = (e - w) * 111320 * k, (n - s) * 111320
    cell = max(DEM_CELL_M, width_m / DEM_MAX, height_m / DEM_MAX)
    gw, gh = max(2, round(width_m / cell)), max(2, round(height_m / cell))
    for attempt in range(3):
        try:
            r = requests.get(DEM_EXPORT, params={"bbox": f"{w},{s},{e},{n}", "bboxSR": 4326, "imageSR": 4326, "size": f"{gw},{gh}",
                                                 "format": "tiff", "pixelType": "F32", "interpolation": "RSP_BilinearInterpolation",
                                                 "f": "image"}, timeout=90)
            r.raise_for_status()
            a = np.array(Image.open(io.BytesIO(r.content)), dtype=float)
            break
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise RuntimeError("couldn't read ground heights from the USGS elevation service. Try again in a minute.") from None
    a[(a < -1000) | (a > 9000) | ~np.isfinite(a)] = np.nan  # no-data cells come back as huge numbers
    ft = a / 0.3048
    if np.isfinite(ft).any():  # a lone spike where no-data blends into a cell
        ft[ft > np.nanpercentile(ft, 99.5) + 50] = np.nan
    out = {"bbox": [w, s, e, n], "w": int(ft.shape[1]), "h": int(ft.shape[0]), "cell_m": round(cell, 1),
           # tenths of a foot, so the grid stays small; null where there's no reading
           "dft": [None if not np.isfinite(v) else int(round(v * 10)) for v in ft.ravel()],
           "source": "USGS 3DEP lidar (1 m where flown), resampled to the grid; feet above NAVD88 (about average sea level)"}
    _DEM[key] = out
    while len(_DEM) > 24:
        _DEM.popitem(last=False)
    return out


def _dem_image(w: float, s: float, e: float, n: float, gw: int, gh: int, tries: int) -> np.ndarray | None:
    """One USGS 3DEP height image (m) over (w, s, e, n) at gw x gh cells, or None after tries."""
    import io
    import time

    import requests
    from PIL import Image

    for attempt in range(tries):
        try:
            r = requests.get(DEM_EXPORT, params={"bbox": f"{w},{s},{e},{n}", "bboxSR": 4326, "imageSR": 4326, "size": f"{gw},{gh}",
                                                 "format": "tiff", "pixelType": "F32", "adjustAspectRatio": "false", "f": "image"}, timeout=90)
            r.raise_for_status()
            a = np.array(Image.open(io.BytesIO(r.content)), dtype=float)
            if a.shape == (gh, gw):
                return a
            raise ValueError(f"got {a.shape}, asked for {(gh, gw)}")
        except Exception:  # noqa: BLE001
            log.warning("USGS ground heights failed for %s", (w, s, e, n), exc_info=True)
            if attempt + 1 < tries:
                time.sleep(2 * (attempt + 1))  # the service drops calls now and then (502s): wait a moment
    return None


TERRAIN_TILE = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"


def _terrain_tiles(w: float, s: float, e: float, n: float, gw: int, gh: int, z: int = 12) -> np.ndarray | None:
    """Heights (m) on the same gw x gh grid from the AWS open terrain tiles (Terrarium PNGs;
    in the US they are USGS 3DEP/NED heights), read where the USGS image service won't
    answer. None when the tiles can't be read either."""
    import io

    import requests
    from PIL import Image

    def tx(lon):
        return (lon + 180) / 360 * 2 ** z

    def ty(lat):
        r = math.radians(lat)
        return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * 2 ** z

    x0, x1, y0, y1 = int(tx(w)), int(tx(e)), int(ty(n)), int(ty(s))
    if (x1 - x0 + 1) * (y1 - y0 + 1) > 64:
        return None
    mosaic = np.full(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.nan)
    try:
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                r = requests.get(TERRAIN_TILE.format(z=z, x=x, y=y), timeout=30)
                r.raise_for_status()
                px = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=float)
                mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = px[..., 0] * 256 + px[..., 1] + px[..., 2] / 256 - 32768
    except Exception:  # noqa: BLE001
        log.warning("terrain tiles failed for %s", (w, s, e, n), exc_info=True)
        return None
    # each cell's centre in tile pixels, then bilinear between the four nearest pixels
    lons = w + (np.arange(gw) + 0.5) * (e - w) / gw
    lats = n - (np.arange(gh) + 0.5) * (n - s) / gh
    fx = (np.array([tx(v) for v in lons]) - x0) * 256 - 0.5
    fy = (np.array([ty(v) for v in lats]) - y0) * 256 - 0.5
    ix = np.clip(np.floor(fx).astype(int), 0, mosaic.shape[1] - 2)
    iy = np.clip(np.floor(fy).astype(int), 0, mosaic.shape[0] - 2)
    dx, dy = np.clip(fx - ix, 0, 1)[None, :], np.clip(fy - iy, 0, 1)[:, None]
    I, J = iy[:, None], ix[None, :]
    return ((mosaic[I, J] * (1 - dx) + mosaic[I, J + 1] * dx) * (1 - dy)
            + (mosaic[I + 1, J] * (1 - dx) + mosaic[I + 1, J + 1] * dx) * dy)


def basin_dem(bbox: tuple) -> dict | None:
    """Ground heights (ft) on about 30 m cells over bbox (w, s, e, n), from USGS 3DEP, for
    working out where rain water runs (drainage.py) and which way a river slopes. None when
    the service can't be reached. On an area nobody has asked for lately the service often
    times out (502/504), so after two failed tries it reads the same USGS heights from the
    public AWS terrain tiles (zoom 12, about 33 m cells here) instead."""
    w, s, e, n = bbox
    k = math.cos(math.radians((s + n) / 2))
    width_m, height_m = (e - w) * 111320 * k, (n - s) * 111320
    cell = 30.0
    gw, gh = max(2, round(width_m / cell)), max(2, round(height_m / cell))
    a = _dem_image(w, s, e, n, gw, gh, tries=2)
    if a is None:
        a = _terrain_tiles(w, s, e, n, gw, gh)
    if a is None:
        return None
    a[(a < -1000) | (a > 9000) | ~np.isfinite(a)] = np.nan
    return {"z": a / 0.3048, "bbox": (w, s, e, n), "cell_m": (width_m / gw + height_m / gh) / 2}


def river_slope(point: dict, lon: np.ndarray, lat: np.ndarray) -> dict | None:
    """For a one-point flood: the river near the point, found on lidar (landfall/river.py), and
    how much higher or lower its water stands beside each building than at the point. None
    when there's no river near the point or the elevation service doesn't answer (the water
    then stays flat)."""
    from . import drainage, river

    pad_lon = max(float(np.max(np.abs(lon - point["lon"]))) if len(lon) else 0.0, 0.03) + 0.01
    pad_lat = max(float(np.max(np.abs(lat - point["lat"]))) if len(lat) else 0.0, 0.03) + 0.01
    pad_lon, pad_lat = min(max(pad_lon, 0.07), 0.16), min(max(pad_lat, 0.06), 0.15)
    try:
        dem = basin_dem((point["lon"] - pad_lon, point["lat"] - pad_lat, point["lon"] + pad_lon, point["lat"] + pad_lat))
        if dem is None:
            return None
        basin = drainage.Basin(dem["z"], dem["bbox"], dem["cell_m"])
        st = river.stem(basin, point["lon"], point["lat"])
        if st is None:
            return None
        return {"rise_ft": river.rise_ft(st, basin, lon, lat), "ft_per_mile": round(-st["slope_ft_per_m"] * 1609, 1)}
    except Exception:  # noqa: BLE001
        log.warning("flood: couldn't find the river's slope", exc_info=True)
        return None


# ------------------------------------------------------------------ the run


PUBLIC = ("lon", "lat", "year_built", "year_source", "real_year_built", "code_era", "material", "foundation", "stories", "flood_zone", "value", "occupancy", "green", "tree_cover")


def _num(x, lo, hi, default):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return min(max(v, lo), hi) if math.isfinite(v) else default


def clean(body: dict) -> dict:
    """The request, checked and clamped."""
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError("pick a hurricane, tornado, earthquake or flood")
    path = []
    for p in (body.get("path") or [])[:MAX_POINTS]:
        lon, lat = _num(p.get("lon"), -180, 180, None), _num(p.get("lat"), -80, 80, None)
        if lon is None or lat is None:
            continue
        path.append({"lon": lon, "lat": lat, "mph": _num(p.get("mph"), 20, 260, 120), "width_yd": _num(p.get("width_yd"), 20, 2600, 300),
                     "depth_ft": _num(p.get("depth_ft"), 0, 40, 4)})
    need = 2 if kind in ("hurricane", "tornado") else 1
    if len(path) < need:
        raise ValueError("draw its path first: tap at least two spots on the map" if need == 2 else "tap the map where it starts")
    squares = []
    for sq in (body.get("squares") or [])[:MAX_SQUARES]:
        rings = rings_of(sq)
        skip = set()
        for q in (sq.get("skip") or [])[:5000]:
            try:
                skip.add((round(float(q[0]), 5), round(float(q[1]), 5)))
            except (TypeError, ValueError, IndexError):
                continue
        if rings:
            squares.append({"label": str(sq.get("label") or "a square")[:80], "rings": rings, "skip": skip})
    if not squares:
        raise ValueError("pick at least one square of buildings to test")
    return {"kind": kind, "path": path, "squares": squares,
            "forward_mph": _num(body.get("forward_mph"), 3, 60, hazards.FORWARD_MPH),
            "size": body.get("size") if body.get("size") in SIZE else "average",
            "rain": body.get("rain") if body.get("rain") in rain.WETNESS else "typical",
            "magnitude": _num(body.get("magnitude"), 4.0, 9.0, 6.5),
            "ground": body.get("ground") if body.get("ground") in GROUND_VS30 else "firm",
            "reach_mi": _num(body.get("reach_mi"), 0.1, 10, 2.0),
            # "what if every picked building had been built in this year?" (None: their real years)
            "built_year": None if body.get("built_year") in (None, "", "real") else int(_num(body.get("built_year"), 1900, hazards.NOW_YEAR, hazards.NOW_YEAR)),
            # "what if they were built differently?" switches (hazards.WHAT_IF ids), as in the square panel
            "what_if": [w["id"] for w in hazards.WHAT_IF if w["id"] in set(body.get("what_if") or []) and kind in w["only_for"]],
            # 2050's higher seas and stronger hurricane winds (climate.py), hurricanes only
            "climate_2050": bool(body.get("climate_2050")) and kind == "hurricane"}


def likely_range(ps: list[float], sd: float) -> list[int] | None:
    """90% 'likely between' for a count, as the square panel gives it."""
    mu = sum(ps)
    if mu < 1:
        return None
    v = sum(p * (1 - p) for p in ps)
    s = math.sqrt(sd * sd + v / (mu * mu))
    return [math.floor(mu * math.exp(-1.645 * s)), min(len(ps), math.ceil(mu * math.exp(1.645 * s)))]


def rings_of(sq: dict) -> list[list[list[float]]]:
    """The outlines of a picked square: "polygons" (every part of it) or one "polygon"."""
    raw = sq.get("polygons") or ([sq.get("polygon")] if sq.get("polygon") else [])
    out = []
    for ring in raw[:8]:
        try:
            r = [[float(x), float(y)] for x, y in ring][:2000]
        except (TypeError, ValueError):
            continue
        if len(r) >= 4:
            out.append(r)
    return out


def square_all(rings: list[list[list[float]]]) -> dict:
    """Every building in all parts of a square (most squares have one part)."""
    got = [square_buildings(r) for r in rings]
    rows = [b for g in got for b in g["buildings"]]  # the parts don't overlap
    first = next((g for g in got if g["buildings"]), got[0]) if got else {"state": None, "site": {}}
    return {"state": first["state"], "buildings": rows, "site": first.get("site") or {}}


def _as_tested(req: dict, g: dict, keep: list[dict]) -> list[dict]:
    """The buildings as the user's test has them: built in the year they picked
    and with the changes they switched on."""
    kind = req["kind"]
    if req["built_year"]:
        from .structures import code_era

        y = req["built_year"]
        keep = [{**b, "year_built": y, "year_source": "your pick", "real_year_built": b.get("year_built"),
                 "code_era": code_era(y, g["state"], "hurricane" if kind == "tornado" else kind)} for b in keep]
    if req["what_if"]:
        from .structures import code_era

        sets = {}
        for w in hazards.WHAT_IF:
            if w["id"] in req["what_if"]:
                sets.update(w["set"])
        keep = [{**b, **sets, **({"real_year_built": b.get("real_year_built", b.get("year_built")), "year_source": "built to today's code",
                                  "code_era": code_era(sets["year_built"], g["state"], "hurricane")} if "year_built" in sets else {})} for b in keep]
    return keep


def _rain_site(rings: list, rain_max: float):
    """For one square: the rain its drains carry (NOAA Atlas 14 5-year day), where its rain water
    runs (drainage.py, on USGS lidar) and its soils (USDA SSURGO); None when the rain can't be
    more than its drains carry or the data can't be had."""
    if rain_max < 3.0:  # no place on the Gulf or Atlantic coast has a 5-year day's rain under 3.5 in
        return None
    xs = [x for r in rings for x, _ in r]
    ys = [y for r in rings for _, y in r]
    cx, cy = float(np.mean(xs)), float(np.mean(ys))
    drain = rain.design_rain(cx, cy)
    if drain is None or rain_max <= drain * 0.6:
        return None
    try:
        basin = drainage.basin_for(cx, cy, basin_dem)
    except Exception:  # noqa: BLE001
        log.warning("rain flooding: drainage failed for a square", exc_info=True)
        basin = None
    if basin is None:
        return {"no_ground": True}
    return {"drain": drain, "basin": basin, "soils": rain.soil_groups(rings), "center": (cx, cy)}


def rain_depths(site: dict, b: dict, rain_so_far: np.ndarray, hours: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    """Rain water at a building over time (ft above its ground), where it comes from at each
    moment ("dip" or "creek"), and whether its creek drains ground off the map. rain_so_far is
    the rain (inches) up to each hour. Dips fill with the runoff the drains can't carry and keep
    it; a creek rises with the runoff from everything upstream and falls once the rain eases."""
    n = len(rain_so_far)
    sp = site["basin"].spot(b["lon"], b["lat"])
    if sp is None or n == 0:
        return np.zeros(n), np.array([None] * n), False
    mix = rain.curve_numbers(b, site.get("soils"))
    run_in = np.asarray(rain.runoff_mix(np.asarray(rain_so_far, float), mix))
    excess = np.maximum(0.0, run_in - rain.runoff_mix(site["drain"], mix))
    q = drainage.creek_flow(run_in, np.asarray(hours, float), sp["area_km2"], sp["tc_h"])
    depth = np.zeros(n)
    src = np.array([None] * n, dtype=object)
    for i in range(n):
        depth[i], src[i] = site["basin"].depth_ft(sp, float(excess[i]), float(q[i]))
    return depth, src, sp["partial"]


def rain_water(req: dict, rows: list[dict], square_of: list[int], rain_in: np.ndarray) -> tuple[np.ndarray, list]:
    """Rain water at each building at its deepest (ft above its ground) and where it comes from
    (drainage.py): a dip that fills, or a creek that rises."""
    out = np.zeros(len(rows))
    src: list = [None] * len(rows)
    sqs = sorted(set(square_of))
    top = {k: max((float(rain_in[i]) for i in range(len(rows)) if square_of[i] == k), default=0.0) for k in sqs}
    with ThreadPoolExecutor(max_workers=min(8, len(sqs) or 1)) as pool:
        sites = dict(zip(sqs, pool.map(lambda k: _rain_site(req["squares"][k]["rings"], top[k]), sqs)))
    req["_rain_unknown"] = sum(1 for v in sites.values() if v and v.get("no_ground"))
    req["_rain_partial"] = 0
    series: dict[int, tuple] = {}
    for i, b in enumerate(rows):
        k = square_of[i]
        site = sites.get(k)
        if not site or site.get("no_ground") or rain_in[i] <= 0:
            continue
        if k not in series:  # how the rain comes over the hours, at the square's middle
            ser: dict = {}
            cx, cy = site["center"]
            hurricane_field(req["path"], req["forward_mph"], req["size"], np.array([cx]), np.array([cy]), series=ser, wet=rain.WETNESS[req["rain"]])
            series[k] = (np.asarray(ser["rain"], float), np.asarray(ser["hour"], float))
        r, hrs = series[k]
        if not len(r) or r[-1] <= 0:
            continue
        sp = site["basin"].spot(b["lon"], b["lat"])
        if sp is None:
            continue
        # its deepest: a dip only fills (deepest at the end), a creek is highest at its biggest flow
        mix = rain.curve_numbers(b, site.get("soils"))
        run_in = np.asarray(rain.runoff_mix(r * float(rain_in[i]) / r[-1], mix))
        excess = max(0.0, float(run_in[-1]) - rain.runoff_mix(site["drain"], mix))
        q = drainage.creek_flow(run_in, hrs, sp["area_km2"], sp["tc_h"])
        d, s_ = site["basin"].depth_ft(sp, excess, float(q.max()))
        if d > 0:
            out[i], src[i] = d, s_
            req["_rain_partial"] += int(sp["partial"] and s_ == "creek")
    return out, src


def run(body: dict) -> dict:
    req = clean(body)
    kind, path = req["kind"], req["path"]
    with ThreadPoolExecutor(max_workers=min(8, len(req["squares"]))) as pool:
        got = list(pool.map(lambda sq: square_all(sq["rings"]), req["squares"]))
    rows: list[dict] = []
    square_of: list[int] = []
    states = []
    for k, g in enumerate(got):
        skip = req["squares"][k]["skip"]  # buildings the user took out of the test
        keep = _as_tested(req, g, [b for b in g["buildings"] if (round(b["lon"], 5), round(b["lat"], 5)) not in skip])
        if body.get("_only"):  # one building (by where it is), the rest of its square only setting the scene
            ox, oy = body["_only"]
            keep = [b for b in keep if abs(b["lon"] - ox) < 1e-6 and abs(b["lat"] - oy) < 1e-6][:1]
        rows += keep
        square_of += [k] * len(keep)
        states.append(g["state"])
    if not rows:
        return {"kind": kind, "buildings": 0, "points": [], "squares": [{"label": s["label"], "buildings": 0} for s in req["squares"]],
                "summary": "There are no buildings on record in the squares you picked. Try squares with houses in them.", "path": path}
    lon = np.array([b["lon"] for b in rows])
    lat = np.array([b["lat"] for b in rows])
    n = len(rows)
    hits: list[dict] = [{} for _ in range(n)]
    when = np.zeros(n)
    notes: list[str] = []
    replay: dict = {}
    memo: dict[tuple, tuple] = {}

    def state_of(i):
        return states[square_of[i]]

    out = np.zeros((n, 4))  # damaged, badly, repair share, water above first floor
    has_repair, has_wet = False, False

    rise_ft = 0.0
    if req["climate_2050"]:
        # stronger winds (median of Knutson et al. 2020 scaled to 2041-2060) and the sea level rise
        # still to come between now and 2050 (NOAA 2022 Intermediate at the nearest tide gauge, the
        # straight-line share of its rise since 1992)
        sl = climate.sea_level_2050(float(np.mean(lon)), float(np.mean(lat)))
        rise_ft = round(sl["med"] * (2050 - hazards.NOW_YEAR) / (2050 - 1992), 2)
        path = [{**p, "mph": p["mph"] * climate.WIND_2050[1]} for p in path]
        notes.append(f"In 2050's climate: the storm's winds are {round(100 * (climate.WIND_2050[1] - 1), 1)}% stronger all along its path "
                     f"(the middle estimate for warming by then) and the sea is {rise_ft:g} ft higher than today ({sl['where']}, "
                     "NOAA's intermediate scenario), so the same storm pushes water that much higher.")
    if kind == "hurricane":
        gust, surge_kt, hours, track, duration, onshore, rain_in = hurricane_field(path, req["forward_mph"], req["size"], lon, lat, wet=rain.WETNESS[req["rain"]])
        t_rain = time.perf_counter()
        rain_ft, rain_src = rain_water(req, rows, square_of, rain_in)
        logging.getLogger("uvicorn.error").info("sim run: rain water for %d buildings in %d squares took %.1f s", len(rows), len(req["squares"]), time.perf_counter() - t_rain)
        level1 = {k: climate.cat1_level(g["buildings"]) if (g.get("site") or {}).get("surge_checked") else 0.0 for k, g in enumerate(got)}
        surface = {k: climate.cat1_surface(g["buildings"]) for k, g in enumerate(got)}
        for i, b in enumerate(rows):
            lv = level1[square_of[i]]
            h = climate.surge_from_share(float(surge_kt[i]), lv)
            if rise_ft and h > 0:
                h += rise_ft
            depth = climate.building_surge(b, lv, h, surface[square_of[i]])
            surge_ft = depth
            depth = max(depth, rain_ft[i])  # rain standing in a low spot, where it's deeper than the surge
            g = round(float(gust[i]) / 2) * 2
            key = (hazards.class_key(b, state_of(i)), g, depth)
            if key not in memo:
                memo[key] = hazards.hurricane(g, depth, b, state_of(i)) if g >= 30 or depth else (0.0, 0.0, 0.0, 0.0)
            out[i] = memo[key]
            hits[i] = {"gust_mph": int(g), "water_ft": depth, "rain_in": round(float(rain_in[i]), 1)}
            if rain_ft[i] > surge_ft:
                hits[i]["water_from"] = "rain"
                hits[i]["rain_water"] = rain_src[i]  # "dip": a low spot that fills; "creek": a creek that rises
            if max(b.get("surge") or (0,)) and onshore[i] == onshore[i]:  # in the surge zone, and the storm pushed water here
                hits[i]["wind_in"] = "straight in" if onshore[i] > 0.5 else "along the shore" if onshore[i] > -0.2 else "out to sea"
        when = hours
        has_repair = has_wet = True
        replay = {"track": track, "hours": round(duration, 1), "unit": "hours"}
        top = max(p["mph"] for p in path)
        notes.append(f"Winds are the storm's top wind (1-minute, as the National Hurricane Center gives it), changing smoothly between your points; "
                     f"the strongest you set is {round(top)} mph ({_category(top)}). The storm moves at {round(req['forward_mph'])} mph and is "
                     f"{req['size']} for its strength. Gusts at the buildings are lower than the top wind: they're on land and usually off to the side of the eye.")
        wet_n = int(sum(1 for h_ in hits if h_.get("water_from") == "rain"))
        lo_r, hi_r = float(rain_in.min()), float(rain_in.max())
        notes.append(f"Rain: about {lo_r:.0f} to {hi_r:.0f} inches at these buildings ({ {'typical': 'typical for a storm this strong and fast', 'wet': 'very wet, like the wettest quarter of storms', 'record': 'record rain, like the wettest storm in twenty'}[req['rain']] }; "
                     "the National Hurricane Center's R-CLIPER rain model). Rain beyond what the storm drains carry (the 5-year day's rain at the place, NOAA Atlas 14, Florida DOT's storm drain standard), on the soil there (USDA soil survey), "
                     "runs downhill on USGS ground heights: it fills closed dips until they spill over, and the rest runs to the creeks, which rise with the rain from all the ground upstream "
                     "(the height-above-creek method NOAA uses for its flood maps)"
                     + (f": {wet_n} building{'s' if wet_n != 1 else ''} stand in rain water deeper than any surge." if wet_n else ": none of these buildings is in a dip that fills or beside a creek that rises over it.")
                     + (f" {req['_rain_partial']} of them sit by a creek that also drains ground beyond the map, so its water may run deeper." if req.get("_rain_partial") else "")
                     + (f" The USGS ground-height service didn't answer for {req['_rain_unknown']} square{'s' if req['_rain_unknown'] != 1 else ''}, so rain water isn't counted there; run it again in a minute." if req.get("_rain_unknown") else ""))
        notes.append("Storm surge counts only while the eye is within 40 miles of the coast, and is a share of the National Hurricane Center's "
                     "worst case for the square, by how strong the storm was near it and which way its wind blew there. Hurricane winds turn "
                     "counterclockwise around the eye: wind blowing straight in off the water piles it up on shore, wind along the shore "
                     "pushes about a fifth as much, and wind blowing out to sea pushes none. So where the eye passes, and which way it moves, "
                     "changes the water.")
    elif kind == "tornado":
        lat0 = float(np.mean(lat))
        sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
        bx, by = _xy(lon, lat, lat0)
        d, seg, t, along = _nearest_on_path(bx, by, sx, sy)
        mph = _at([p["mph"] for p in path], seg, t)
        half = _at([p["width_yd"] for p in path], seg, t) / 1760 / 2
        for i, b in enumerate(rows):
            g = round(tornado_gust(float(mph[i]), float(d[i] / max(half[i], 1e-6))))
            if g <= 0:
                hits[i] = {"gust_mph": 0, "outside": True}
                continue
            key = ("manufactured" in (b.get("material") or ""), g)
            if key not in memo:
                memo[key] = (*hazards.tornado(g, b), 0.0, 0.0)
            out[i] = memo[key]
            hits[i] = {"gust_mph": int(g)}
        when = along / TORNADO_MPH * 60  # minutes
        L = float(np.hypot(np.diff(sx), np.diff(sy)).sum())
        replay = {"track": [{"lon": p["lon"], "lat": p["lat"], "mph": round(p["mph"]), "width_yd": round(p["width_yd"]),
                             "label": f"EF{_ef(p['mph'])}" if _ef(p["mph"]) >= 0 else "below EF0"} for p in path],
                  "minutes": round(L / TORNADO_MPH * 60, 1), "unit": "minutes"}
        notes.append("Wind is the tornado's top gust on the Enhanced Fujita scale, changing smoothly between your points. Across the path it drops "
                     "from that on the center line to below EF0 at the edge, as NWS damage surveys show, so most of a wide path sees much less "
                     "than the top wind. Buildings outside the path aren't hurt in this model.")
        notes.append("Tornado damage follows the Enhanced Fujita scale's damage indicators for houses and mobile homes, which don't tell houses "
                     "apart by age, and has no repair costs.")
    elif kind == "earthquake":
        lat0 = float(np.mean(lat))
        sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
        bx, by = _xy(lon, lat, lat0)
        d, _seg, _t, _a = _nearest_on_path(bx, by, sx, sy)
        rjb = d * KM_PER_MI
        pga = bssa14_pga(req["magnitude"], rjb, GROUND_VS30[req["ground"]])
        for i, b in enumerate(rows):
            p = round(float(pga[i]), 3)
            key = (hazards.class_key(b, state_of(i)), p)
            if key not in memo:
                memo[key] = (*hazards.quake(p, b, state_of(i)), 0.0)
            out[i] = memo[key]
            m = mmi_of(p)
            hits[i] = {"pga_g": p, "mmi": round(m, 1), "shaking": shaking_words(m), "miles": round(float(d[i]), 1)}
        when = rjb / QUAKE_KM_S
        has_repair = True
        replay = {"track": [{"lon": p["lon"], "lat": p["lat"]} for p in path], "seconds": round(float(when.max()), 1), "unit": "seconds"}
        notes.append(f"A magnitude {req['magnitude']:.1f} earthquake on {req['ground']} ground. Shaking at each building comes from its distance to "
                     "where the fault breaks (NGA-West2 model of Boore and others, 2014); real shaking can be twice or half this from place to "
                     "place. Checked against seismic stations: after Ridgecrest 2019 (M7.1) 79% recorded within twice or half of this; after "
                     "South Napa 2014 (M6.0) shaking 20 km or more away was about a third of this, and stronger than this close in. Damage and repair costs follow FEMA's Hazus earthquake curves, by how and when each building was built.")
    else:  # flood
        pts = [(p["lon"], p["lat"]) for p in path] + list(zip(lon.tolist(), lat.tolist()))
        try:
            ground = ground_ft(pts)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("couldn't read ground heights from the USGS elevation service, so the flood can't be placed. Try again in a minute.") from e
        g_path = [g if g is not None else 0.0 for g in ground[: len(path)]]
        surface = [g + p["depth_ft"] for g, p in zip(g_path, path)]
        lat0 = float(np.mean(lat))
        sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
        bx, by = _xy(lon, lat, lat0)
        d, seg, t, _a = _nearest_on_path(bx, by, sx, sy)
        level = _at(surface, seg, t)
        sloped = river_slope(path[0], lon, lat) if len(path) == 1 else None
        if sloped is not None:
            level = level + sloped["rise_ft"]
        for i, b in enumerate(rows):
            gb = ground[len(path) + i]
            if gb is None or d[i] > req["reach_mi"]:
                hits[i] = {"water_ft": 0.0, "ground_ft": None if gb is None else round(gb, 1)}
                continue
            depth = round(max(0.0, float(level[i]) - gb), 1)
            if depth > 0:
                key = (hazards.class_key(b, state_of(i)), depth)
                if key not in memo:
                    memo[key] = hazards.flood(depth, b, state_of(i))
                out[i] = memo[key]
            hits[i] = {"water_ft": depth, "ground_ft": round(gb, 1)}
        when = d
        has_repair = has_wet = True
        replay = {"track": [{"lon": p["lon"], "lat": p["lat"], "depth_ft": p["depth_ft"]} for p in path], "reach_mi": req["reach_mi"], "unit": "miles"}
        if sloped is not None:
            notes.append(f"The water stands {path[0]['depth_ft']:g} ft above the ground where you put it. It follows the river there: the lidar shows "
                         f"the river dropping about {sloped['ft_per_mile']:g} ft a mile, so the water is that much higher upstream and lower downstream, "
                         f"and it fills every lower spot within {req['reach_mi']:g} miles. Checked against the Guadalupe's high-water marks after the "
                         "July 2025 flood, one point carried this way was typically off by about 3 ft within 2 miles (a flat surface: about 5.5 ft). "
                         "It's a simple fill: it doesn't know about levees, pumps, bends that hold water back or how long the water stays. "
                         "Add points along the river with their own depths where you know them.")
        else:
            notes.append(f"The water stands {', '.join(f'{p['depth_ft']:g}' for p in path)} ft above the ground where you put it, and fills every lower spot "
                         f"within {req['reach_mi']:g} miles. Ground heights are USGS lidar. It's a simple fill: it doesn't know about levees, "
                         "pumps or how long the water stays. On a river the water slopes downhill (about 17 ft per mile on the Guadalupe in July 2025), "
                         "so with one point and no river found near it, the depth is only good near where you put it. Add points along the river with their own depths.")
        notes.append("Damage means harm to the walls, floors or foundation at that much water above the first floor, as measured after Helene. "
                     "Water inside is shown on its own and isn't counted as damage.")

    sd = odds.range_sd()["hurricane" if kind == "hurricane" else "other"]
    pts = []
    for i, b in enumerate(rows):
        dmg, bad, loss, wet = (float(x) for x in out[i])
        p = {k: b.get(k) for k in PUBLIC}
        p.update({"square": square_of[i], "chance_damaged": round(dmg, 3), "chance_severe": round(min(bad, dmg), 3),
                  "repair": round(loss, 4) if has_repair else None,
                  "dollars": round(loss * (b.get("value") or 0)) if has_repair and b.get("value") else None,
                  "flooded": round(wet, 3) if has_wet else None, "hit": hits[i], "when": round(float(when[i]), 2)})
        pts.append(p)

    def totals(ps: list[dict]) -> dict:
        dm = [p["chance_damaged"] for p in ps]
        bd = [p["chance_severe"] for p in ps]
        return {"buildings": len(ps), "expected_damaged": round(sum(dm), 1), "damaged_range": likely_range(dm, sd),
                "expected_badly": round(sum(bd), 1), "badly_range": likely_range(bd, sd),
                "repair_dollars": round(sum(p["dollars"] or 0 for p in ps)) if has_repair else None,
                "rebuild_value": round(sum(p["value"] or 0 for p in ps)),
                "water_inside": round(sum(p["flooded"] or 0 for p in ps), 1) if has_wet else None,
                "reached": sum(1 for p in ps if _reached(kind, p["hit"]))}

    sq_out = []
    for k, s in enumerate(req["squares"]):
        ps = [p for p in pts if p["square"] == k]
        sq_out.append({"label": s["label"], **totals(ps), "strongest": _strongest(kind, [p["hit"] for p in ps])})
    allt = totals(pts)
    extra = {}
    if req["what_if"]:
        names = [w["label"].lower() for w in hazards.WHAT_IF if w["id"] in req["what_if"]]
        notes.append("Built differently: " + ", ".join(names) + " on every building you picked. " +
                     " ".join(w["source"][0].upper() + w["source"][1:] + "." for w in hazards.WHAT_IF if w["id"] in req["what_if"]))
    if req["built_year"] or req["what_if"] or req["climate_2050"]:
        # the same disaster on the same buildings as they really are, in today's climate, to compare with
        base = run({**body, "built_year": None, "what_if": [], "climate_2050": False})
        extra = {"built_year": req["built_year"], "what_if": req["what_if"], "climate_2050": req["climate_2050"], "rise_ft": rise_ft, "as_built": {k: base[k] for k in ("expected_damaged", "damaged_range", "expected_badly", "badly_range", "repair_dollars", "water_inside")},
                 "as_built_squares": [{k: q.get(k) for k in ("expected_damaged", "expected_badly", "repair_dollars")} for q in base["squares"]]}
        if kind == "tornado":
            notes.append("Tornado damage in this model doesn't change with the year a building went up, so the year you pick changes nothing here.")
    return {"kind": kind, **allt, **extra, "strongest": _strongest(kind, [p["hit"] for p in pts]), "squares": sq_out, "points": pts,
            "replay": replay, "path": path, "settings": {k: req[k] for k in ("forward_mph", "size", "rain", "magnitude", "ground", "reach_mi")},
            "summary": _summary(kind, allt), "notes": notes, "range_sd_log": sd,
            "source": hazards.SOURCES.get(kind, "")}


def _reached(kind: str, h: dict) -> bool:
    if kind == "hurricane":
        return h.get("gust_mph", 0) >= 58 or h.get("water_ft", 0) > 0  # damaging gusts (severe-thunderstorm strength) or water
    if kind == "tornado":
        return not h.get("outside") and h.get("gust_mph", 0) >= 65
    if kind == "earthquake":
        return h.get("mmi", 0) >= 5.5
    return h.get("water_ft", 0) > 0


def _strongest(kind: str, hs: list[dict]) -> dict | None:
    if not hs:
        return None
    if kind in ("hurricane", "tornado"):
        g = max(h.get("gust_mph", 0) for h in hs)
        w = max(h.get("water_ft", 0) for h in hs)
        return {"gust_mph": g, **({"water_ft": w} if kind == "hurricane" else {})}
    if kind == "earthquake":
        m = max(h.get("mmi", 0) for h in hs)
        return {"mmi": round(m, 1), "shaking": shaking_words(m), "pga_g": max(h.get("pga_g", 0) for h in hs)}
    return {"water_ft": max(h.get("water_ft", 0) for h in hs)}


def _summary(kind: str, t: dict) -> str:
    n = t["buildings"]
    d = math.floor(t["expected_damaged"] + 0.5)  # rounded as the panel rounds it
    reach = {"hurricane": "felt damaging winds or water", "tornado": "were inside the tornado's path", "earthquake": "felt strong shaking or worse",
             "flood": "got water around them"}[kind]
    s = f"Of the {n:,} buildings you picked, {t['reached']:,} {reach}. "
    bad = math.floor(t["expected_badly"] + 0.5)
    if d < 1:
        s += "Fewer than one is likely to be damaged."
    else:
        r = t["damaged_range"]
        s += f"About {d:,} would likely be damaged" + (f" (likely between {r[0]:,} and {r[1]:,})" if r else "") + \
             (f", and about {bad:,} badly damaged or destroyed." if bad >= 1 else ", and fewer than one badly damaged.")
    if t.get("repair_dollars"):
        s += f" Repairs would cost about ${t['repair_dollars'] / 1e6:,.1f} million." if t["repair_dollars"] >= 1e6 else f" Repairs would cost about ${t['repair_dollars']:,.0f}."
    return s


# ---- Replay a real storm: Helene at Cedar Key, step by step ----

@lru_cache(maxsize=1)
def helene_replay() -> dict:
    """What the Helene replay plays back: the tide gauge's water and wind every 6
    minutes, the NHC best track, and the 771 buildings rated after the storm, each
    with the time the water reached its ground and its first floor (from the gauge,
    which is in town). Built by scripts/build_helene_replay.py."""
    d = json.loads((climate.HISTORY / "helene_replay.json").read_text())
    s = next(s for s in climate.tracks()["storms"] if s["id"] == "AL092024")
    t0 = datetime.fromisoformat(s["start"].replace("Z", "+00:00"))
    start = datetime.fromisoformat(d["start"].replace("Z", "+00:00"))
    off = (start - t0).total_seconds() / 3600  # track hours -> replay hours
    track = [{"h": round(t - off, 2), "lon": lo, "lat": la, "mph": round(kt * 1.15078 / 5) * 5, "category": climate.category(kt)}
             for t, lo, la, kt in zip(s["t"], s["lon"], s["lat"], s["kt"])]
    water = d["gauge"]["water_ft"]
    step = d["step_min"] / 60

    def first_over(level):
        if level is None:
            return None
        for k, v in enumerate(water):
            if v is not None and v > level:
                return round(k * step, 2)
        return None

    # the highest normal tide in these days: ground below it is the water's edge (docks,
    # seawalls), wet at every high tide, so water there only counts once it tops the tide
    high_tide = max(v for v in d["gauge"]["tide_ft"] if v is not None)
    cols = d["buildings_cols"]
    out = []
    for row in d["buildings"]:
        b = dict(zip(cols, row))
        floor = b["floor_ft"] if b["floor_ft"] is not None else b["ground_ft"]
        b["wet_ft"] = None if b["ground_ft"] is None else round(max(b["ground_ft"], high_tide), 2)
        b["in_ft"] = None if floor is None else round(max(floor, high_tide), 2)
        b["wet_h"] = first_over(b["wet_ft"])         # water reached the ground around it
        b["inside_h"] = first_over(b["in_ft"])       # water reached its first floor
        b["floor_known"] = b["floor_ft"] is not None
        out.append(b)
    return {**{k: v for k, v in d.items() if k not in ("buildings", "buildings_cols")}, "hours": round((len(water) - 1) * step, 2), "high_tide_ft": high_tide,
            "track": track, "landfall": {"h": round(s["t"][s["landfall"][0]] - off, 2), "lon": s["lon"][s["landfall"][0]], "lat": s["lat"][s["landfall"][0]],
                                          "mph": round(s["kt"][s["landfall"][0]] * 1.15078 / 5) * 5, "where": "Big Bend coast near Perry, FL"},
            "buildings": out}


# ---- Predicted strength along a drawn path ----

def on_land(lon: float, lat: float) -> bool:
    """Is this spot on land? The side of the nearest Gulf/Atlantic coastline it's on
    (Natural Earth draws coasts with the land on the left)."""
    from shapely.geometry import Point

    segs, tree = _coast_segments()
    (ax, ay), (bx, by) = segs[int(tree.nearest(Point(lon, lat)))]
    k = math.cos(math.radians(lat))
    dx, dy = (bx - ax) * k, by - ay
    L2 = dx * dx + dy * dy or 1e-12
    px, py = (lon - ax) * k, lat - ay
    t = max(0.0, min(1.0, (px * dx + py * dy) / L2))
    vx, vy = px - t * dx, py - t * dy  # from the coast to the spot
    return bool(vx * dy - vy * dx < 0)  # left of the coast's direction = land


def predict(body: dict) -> dict:
    """The strength at each point of a drawn path, from the strength at its start.

    Hurricane: holds its wind over water (it can't know about warm or cool water,
    dry air or wind shear ahead), loses 10% at landfall and then fades over land as
    Kaplan and DeMaria (1995) measured for US landfalls: toward 27 kt, about 9% an
    hour at first, faster for faster-moving storms. Back over water it holds again.
    Tornado: a typical life, not a forecast: it holds its strength through most of
    its path and weakens over the last fifth as it lifts."""
    kind = body.get("kind")
    pts = [(float(p["lon"]), float(p["lat"])) for p in (body.get("path") or [])[:MAX_POINTS]]
    start = _num(body.get("start_mph"), 20, 260, 120)
    if len(pts) < 2 or kind not in ("hurricane", "tornado"):
        return {"mph": [round(start)] * len(pts), "land": []}
    lat0 = sum(y for _x, y in pts) / len(pts)
    sx, sy = _xy([x for x, _y in pts], [y for _x, y in pts], lat0)
    seg = np.hypot(np.diff(sx), np.diff(sy))
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1]) or 1e-9
    if kind == "tornado":
        f = cum / total
        mph = [start * (1.0 if x <= 0.8 else 1 - 0.35 * (x - 0.8) / 0.2) for x in f]
        return {"mph": [int(round(m / 5) * 5) for m in mph], "land": [], "note": "A typical tornado: about as strong through most of its path, weakening over the last fifth as it lifts."}
    fwd = _num(body.get("forward_mph"), 3, 60, hazards.FORWARD_MPH)
    step = 1.0  # mile
    n = int(min(2000, max(2, total / step)))
    kt = start / MPH_PER_KT
    over_land, t_land, v0 = False, 0.0, kt
    out = [round(start)]
    land_at, land_flags = None, [on_land(*pts[0])]
    k_seg = 0
    prev_s = 0.0
    samples = np.linspace(0, total, n + 1)
    for s in samples[1:]:
        while k_seg < len(seg) - 1 and s > cum[k_seg + 1]:
            k_seg += 1
        u = (s - cum[k_seg]) / max(seg[k_seg], 1e-9)
        lon = pts[k_seg][0] + u * (pts[k_seg + 1][0] - pts[k_seg][0])
        lat = pts[k_seg][1] + u * (pts[k_seg + 1][1] - pts[k_seg][1])
        land = on_land(lon, lat)
        if land and not over_land:
            over_land, t_land, v0 = True, 0.0, kt
            if land_at is None:
                land_at = [round(float(lon), 4), round(float(lat), 4)]
        elif not land:
            over_land = False
        if over_land:
            t_land += (s - prev_s) / max(fwd, 1e-6)
            kt = hazards.KD_VB_KT + (hazards.KD_R * v0 - hazards.KD_VB_KT) * math.exp(-hazards.KD_ALPHA * t_land)
        prev_s = s
        for j in range(1, len(pts)):  # the user's points this sample has reached
            if len(out) == j and s >= cum[j] - 1e-6:
                out.append(round(kt * MPH_PER_KT))
                land_flags.append(land)
    while len(out) < len(pts):
        out.append(round(kt * MPH_PER_KT)); land_flags.append(over_land)
    return {"mph": [int(max(40, round(m / 5) * 5)) for m in out], "land": land_flags, "landfall": land_at,
            "note": "Predicted from the starting wind: it holds over water and weakens over land the way US hurricanes have "
                    "(Kaplan and DeMaria 1995), faster when the storm moves slowly over land. Real storms can also strengthen "
                    "over warm water or weaken from dry air and wind shear, which this doesn't know."}


def reach_mi(mph: float, lat: float, size: str = "average", forward_mph: float = 13.6) -> float:
    """How far out from the eye this storm's winds reach hurricane force (74 mph sustained),
    from the same wind profile the run uses (miles; 0 for a tropical storm)."""
    kt = mph / MPH_PER_KT
    vm = max(kt - 0.5 * forward_mph / MPH_PER_KT, 0.0)
    if vm <= 64:
        return 0.0
    rm = climate.rmw_nm(kt, lat) * SIZE.get(size, 1.0)
    return min(rm * (vm / 64) ** 2, climate.REACH_NM) * 1.15078


def range_squares(body: dict, limit: int = 300) -> dict:
    """Square miles of land within the storm's damaging range, in the order to look for buildings.

    A hurricane: every square-mile cell whose middle is within hurricane-force reach of the
    track. A tornado: within its path width (and the square next to it). They come spread out:
    near the track, then farther out, round and round, each ring from where the storm comes
    ashore inland, so the first squares with buildings sample the whole range and not only the
    line the eye takes. Cells are on fixed lines of latitude and longitude, the same as the map's
    square-mile grid where there is no land survey."""
    req = clean({**body, "squares": [{"polygons": [[[0, 0], [0, 1], [1, 1], [0, 0]]]}]})
    kind, path = req["kind"], req["path"]
    if kind not in ("hurricane", "tornado"):
        raise ValueError("only a hurricane or tornado has a range along its path")
    lat0 = float(np.mean([p["lat"] for p in path]))
    if kind == "hurricane":
        reach = [reach_mi(p["mph"], p["lat"], req["size"], req["forward_mph"]) for p in path]
    else:
        reach = [p["width_yd"] / 1760 / 2 + 0.7 for p in path]
    sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
    R = max(reach) if reach else 0.0
    out = {"reach_mi": [round(r, 1) for r in reach], "squares": [], "checked_land": 0}
    if R <= 0:
        return out
    d_lat = 1609.344 / 111320
    d_lon = 1609.344 / (111320 * math.cos(math.radians(round(lat0))))
    lats = [p["lat"] for p in path]
    lons = [p["lon"] for p in path]
    pad_lat, pad_lon = R / MI_PER_DEG, R / (MI_PER_DEG * math.cos(math.radians(lat0)))
    i0, i1 = math.floor((min(lats) - pad_lat) / d_lat), math.ceil((max(lats) + pad_lat) / d_lat)
    j0, j1 = math.floor((min(lons) - pad_lon) / d_lon), math.ceil((max(lons) + pad_lon) / d_lon)
    step = 1 if kind == "tornado" or (i1 - i0) * (j1 - j0) < 40000 else 2  # big storms: every other cell
    ii, jj = np.meshgrid(np.arange(i0, i1, step), np.arange(j0, j1, step), indexing="ij")
    ii, jj = ii.ravel(), jj.ravel()
    clat, clon = (ii + 0.5) * d_lat, (jj + 0.5) * d_lon
    px, py = _xy(clon, clat, lat0)
    d, seg, t, along = _nearest_on_path(px, py, sx, sy)
    r_here = _at(reach, seg, t)
    keep = d <= np.maximum(r_here, 0.7)
    if kind == "hurricane":
        keep &= r_here > 0
    idx = np.flatnonzero(keep)
    # land only: a square counts if its middle or any corner is ashore
    land = []
    for k in idx:
        la, lo = float(clat[k]), float(clon[k])
        if any(on_land(lo + a * d_lon / 2, la + b * d_lat / 2) for a, b in ((0, 0), (-1, -1), (1, -1), (1, 1), (-1, 1))):
            land.append(k)
    out["checked_land"] = len(idx)
    if not land:
        return out
    land = np.array(land)
    # where it first comes ashore along the track
    ashore = None
    total = float(np.hypot(np.diff(sx), np.diff(sy)).sum())
    for s in np.linspace(0, total, max(2, int(total) + 1)):
        cum = np.concatenate([[0], np.cumsum(np.hypot(np.diff(sx), np.diff(sy)))])
        g = min(int(np.searchsorted(cum, s, side="right")) - 1, len(sx) - 2) if len(sx) > 1 else 0
        f = (s - cum[g]) / max(cum[g + 1] - cum[g], 1e-9) if len(sx) > 1 else 0
        x, y = sx[g] + f * (sx[min(g + 1, len(sx) - 1)] - sx[g]), sy[g] + f * (sy[min(g + 1, len(sy) - 1)] - sy[g])
        if on_land(x / (math.cos(math.radians(lat0)) * MI_PER_DEG), y / MI_PER_DEG):
            ashore = s
            break
    a0 = ashore if ashore is not None else 0.0
    rel = along[land] - a0
    order_along = np.where(rel >= 0, rel, -1.5 * rel)  # inland from landfall first, then back out
    ring = np.minimum((d[land] / np.maximum(r_here[land], 0.7) * 4).astype(int), 3)  # 4 rings out from the track
    side = np.sign((sx[np.minimum(seg[land] + 1, len(sx) - 1)] - sx[seg[land]]) * (py[land] - sy[seg[land]])
                   - (sy[np.minimum(seg[land] + 1, len(sy) - 1)] - sy[seg[land]]) * (px[land] - sx[seg[land]]))
    groups = []
    for r in range(4):
        for sd in (1, -1, 0):
            m = (ring == r) & (side == sd)
            if m.any():
                groups.append(list(land[m][np.argsort(order_along[m])]))
    ordered = []
    while len(ordered) < min(limit, len(land)) and any(groups):
        for g in groups:
            if g:
                ordered.append(g.pop(0))
    for k in ordered[:limit]:
        s_, n_ = float(ii[k] * d_lat), float((ii[k] + 1) * d_lat)
        w_, e_ = float(jj[k] * d_lon), float((jj[k] + 1) * d_lon)
        out["squares"].append({"label": f"the square mile at {(s_ + n_) / 2:.4f}, {(w_ + e_) / 2:.4f}",
                               "miles": round(float(d[k]), 1), "box": (w_, s_, e_, n_),
                               "polygons": [[[w_, s_], [e_, s_], [e_, n_], [w_, n_], [w_, s_]]]})
    pick = int(body.get("pick") or 0)
    if pick > 0:
        out["squares"], out["checked"] = _with_buildings(out["squares"], min(pick, MAX_SQUARES))
    for q in out["squares"]:
        q.pop("box", None)
    return out


CELL_DEG = 0.1  # the structure inventory is asked about this much of the map at a time when picking squares


@lru_cache(maxsize=512)
def _cell_points(i: int, j: int) -> tuple[tuple[float, float], ...]:
    """Where the structure inventory has buildings in one cell (with a little extra round
    it, so a square on the cell's edge is counted whole)."""
    from .structures import _query

    pad = 0.02
    box = (j * CELL_DEG - pad, i * CELL_DEG - pad, (j + 1) * CELL_DEG + pad, (i + 1) * CELL_DEG + pad)
    return tuple((float(p["x"]), float(p["y"])) for p in _query(box, timeout=60))


def _with_buildings(squares: list[dict], want: int) -> tuple[list[dict], int]:
    """The first `want` squares, in order, that have buildings on record: one structure
    inventory call per 0.1-degree cell (many squares each) instead of one per square, a
    few cells at a time. Each square found gets "count"."""
    from concurrent.futures import ThreadPoolExecutor

    def cell_of(q):
        w, s, e, n = q["box"]
        return (math.floor((s + n) / 2 / CELL_DEG), math.floor((w + e) / 2 / CELL_DEG))

    found, pos, checked = [], 0, 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        while pos < len(squares) and len(found) < want:
            chunk = squares[pos:pos + 40]
            pos += len(chunk)
            cells = list(dict.fromkeys(cell_of(q) for q in chunk))
            got = dict(zip(cells, pool.map(lambda c: _safe_cell(*c), cells)))
            for q in chunk:
                pts = got.get(cell_of(q))
                if pts is None:
                    continue  # the inventory didn't answer for this cell
                checked += 1
                w, s, e, n = q["box"]
                c = sum(1 for x, y in pts if w <= x < e and s <= y < n)
                if c:
                    found.append({**q, "count": c})
                    if len(found) >= want:
                        break
    return found, checked


def _safe_cell(i: int, j: int):
    try:
        return _cell_points(i, j)
    except Exception as e:  # noqa: BLE001
        log.warning("structure inventory cell %s,%s failed: %s", i, j, e)
        return None


# ------------------------------------------------------------------ one building, moment by moment

STORY_STEPS = 120


def _thin(n: int) -> np.ndarray:
    return np.unique(np.linspace(0, n - 1, min(n, STORY_STEPS)).round().astype(int))


def building_story(body: dict) -> dict:
    """One building through the disaster, moment by moment: the wind (and, for a
    hurricane, the water) at it, how far the storm is, and its chance of damage so
    far, from the same model as the run. The chance so far uses the strongest wind
    and deepest water it has had up to then, since damage done stays done."""
    req = clean(body)
    want = body.get("building") or {}
    try:
        k = int(want.get("square", -1))
        blon, blat = float(want["lon"]), float(want["lat"])
    except (TypeError, ValueError, KeyError) as e:
        raise ValueError("building needs square, lon and lat") from e
    if not 0 <= k < len(req["squares"]):
        raise ValueError("no such square")
    kind, path = req["kind"], req["path"]
    g = square_all(req["squares"][k]["rings"])
    blds = _as_tested(req, g, g["buildings"])
    if not blds:
        raise ValueError("no buildings in that square")
    b = min(blds, key=lambda x: (x["lon"] - blon) ** 2 + (x["lat"] - blat) ** 2)
    if abs(b["lon"] - blon) > 2e-4 or abs(b["lat"] - blat) > 2e-4:
        raise ValueError("that building isn't in the square")
    state = g["state"]
    steps: list[dict] = []
    if kind == "hurricane":
        rise_ft = 0.0
        if req["climate_2050"]:
            sl = climate.sea_level_2050(b["lon"], b["lat"])
            rise_ft = sl["med"] * (2050 - hazards.NOW_YEAR) / (2050 - 1992)
            path = [{**p, "mph": p["mph"] * climate.WIND_2050[1]} for p in path]
        ser: dict = {}
        hurricane_field(path, req["forward_mph"], req["size"], np.array([b["lon"]]), np.array([b["lat"]]), series=ser, wet=rain.WETNESS[req["rain"]])
        lv = climate.cat1_level(g["buildings"]) if (g.get("site") or {}).get("surge_checked") else 0.0
        surface = climate.cat1_surface(g["buildings"])
        top_g = top_d = 0.0
        memo: dict = {}
        gust_all, push_all, rain_all = ser["gust"], ser["push"], ser["rain"]
        keep = set(_thin(len(gust_all)).tolist()) | {int(gust_all.argmax()), int(push_all.argmax())}
        # rain water: dips that fill and creeks that rise (drainage.py), as the rain adds up
        site = _rain_site(req["squares"][k]["rings"], float(rain_all[-1])) if len(rain_all) else None
        if site and site.get("no_ground"):
            site = None
        rain_d = rain_depths(site, b, np.asarray(rain_all, float), np.asarray(ser["hour"], float))[0] if site else None
        for i in range(len(gust_all)):
            gi = float(gust_all[i])
            h = climate.surge_from_share(float(push_all[i]), lv)
            if rise_ft and h > 0:
                h += rise_ft
            surge = climate.building_surge(b, lv, h, surface)
            depth = surge
            if rain_d is not None:
                depth = max(depth, float(rain_d[i]))
            top_g, top_d = max(top_g, gi), max(top_d, depth)
            if i not in keep:
                continue
            key = (round(top_g / 2) * 2, top_d)
            if key not in memo:
                memo[key] = hazards.hurricane(key[0], top_d, b, state) if key[0] >= 30 or top_d else (0.0, 0.0, 0.0, 0.0)
            dmg, bad, _loss, wet = memo[key]
            steps.append({"t": round(float(ser["hour"][i]), 2), "gust_mph": round(gi), "water_ft": depth, "surge_ft": surge, "rain_in": round(float(rain_all[i]), 1), "miles": round(float(ser["miles"][i]), 1),
                          "lon": round(float(ser["lon"][i]), 4), "lat": round(float(ser["lat"][i]), 4), "r74_mi": round(float(ser["r74"][i]), 1), "eye_mi": round(float(ser["eye"][i]), 1),
                          "damaged": round(float(dmg), 3), "severe": round(float(min(bad, dmg)), 3), "water_inside": round(float(wet), 3)})
        unit = "hours"
    elif kind == "tornado":
        lat0 = b["lat"]
        sx, sy = _xy([p["lon"] for p in path], [p["lat"] for p in path], lat0)
        seglen = np.hypot(np.diff(sx), np.diff(sy)) if len(sx) > 1 else np.zeros(0)
        total = float(seglen.sum())
        n = int(min(2000, max(60, total / 0.01)))  # every ~50 ft
        s_ = np.linspace(0, total, n)
        if len(sx) > 1:
            cum = np.concatenate([[0], np.cumsum(seglen)])
            seg = np.clip(np.searchsorted(cum, s_, side="right") - 1, 0, len(seglen) - 1)
            t = (s_ - cum[seg]) / np.maximum(seglen[seg], 1e-9)
            cx, cy = sx[seg] + t * np.diff(sx)[seg], sy[seg] + t * np.diff(sy)[seg]
        else:
            seg, t = np.zeros(n, int), np.zeros(n)
            cx, cy = np.full(n, sx[0]), np.full(n, sy[0])
        mph = _at([p["mph"] for p in path], seg, t)
        half = _at([p["width_yd"] for p in path], seg, t) / 1760 / 2
        bx, by = _xy([b["lon"]], [b["lat"]], lat0)
        dist = np.hypot(cx - bx[0], cy - by[0])
        gust = np.array([tornado_gust(float(m), float(d / max(hw, 1e-6))) for m, d, hw in zip(mph, dist, half)])
        keep = set(_thin(n).tolist()) | {int(gust.argmax())}
        top = 0.0
        for i in range(n):
            top = max(top, float(gust[i]))
            if i not in keep:
                continue
            g_ = round(top)
            dmg, bad = hazards.tornado(g_, b) if g_ > 0 else (0.0, 0.0)
            steps.append({"t": round(float(s_[i] / TORNADO_MPH * 60), 2), "gust_mph": round(float(gust[i])), "miles": round(float(dist[i]), 2),
                          "lon": round(float(cx[i] / (math.cos(math.radians(lat0)) * MI_PER_DEG)), 5), "lat": round(float(cy[i] / MI_PER_DEG), 5),
                          "half_mi": round(float(half[i]), 3),
                          "damaged": round(float(dmg), 3), "severe": round(float(min(bad, dmg)), 3)})
        unit = "minutes"
    else:
        raise ValueError("moment by moment is for hurricanes and tornadoes; earthquakes and floods hit all at once")
    if steps and (steps[0]["gust_mph"] > 0 or steps[0]["damaged"] > 0):
        # the storm starts out already over the building (a hurricane's winds reach far beyond
        # its eye; a tornado drawn starting on it): begin with the calm before it, a moment earlier
        lead = max(0.1 if kind == "hurricane" else 0.02, round(steps[-1]["t"] * 0.01, 2))
        for q in steps:
            q["t"] = round(q["t"] + lead, 2)
        steps.insert(0, {**steps[0], "t": 0.0, "gust_mph": 0, "damaged": 0.0, "severe": 0.0,
                         **({"water_ft": 0.0, "water_inside": 0.0} if kind == "hurricane" else {})})
    return {"kind": kind, "unit": unit, "steps": steps, "lon": b["lon"], "lat": b["lat"]}


def mile_cell(lon: float, lat: float, lat0: float) -> list[list[float]]:
    """The square mile around a spot, on the same fixed lines as the squares picked in a storm's range."""
    d_lat = 1609.344 / 111320
    d_lon = 1609.344 / (111320 * math.cos(math.radians(round(lat0))))
    i, j = math.floor(lat / d_lat), math.floor(lon / d_lon)
    s_, n_, w_, e_ = i * d_lat, (i + 1) * d_lat, j * d_lon, (j + 1) * d_lon
    return [[w_, s_], [e_, s_], [e_, n_], [w_, n_], [w_, s_]]


NEAR_M = 60  # a tap this close to a building picks it
NEAR_BOX = 0.004  # a building tapped on its own is tested with the buildings in about a quarter mile around it


def near_box(lon: float, lat: float) -> list[list[float]]:
    """About a quarter mile around a spot, on fixed lines (so taps close together share one lookup)."""
    h = NEAR_BOX / 2
    cx, cy = round(lon / h) * h, round(lat / h) * h
    w_, e_, s_, n_ = cx - NEAR_BOX * 0.75, cx + NEAR_BOX * 0.75, cy - NEAR_BOX * 0.75, cy + NEAR_BOX * 0.75
    return [[w_, s_], [e_, s_], [e_, n_], [w_, n_], [w_, s_]]


def points_in(w: float, s: float, e: float, n: float) -> list[list[float]]:
    """Where the structure inventory has buildings in a box on screen (to tap one)."""
    from .structures import _query

    if e - w > 0.06 or n - s > 0.06:
        raise ValueError("zoom in to see the buildings")
    return [[round(float(p["x"]), 6), round(float(p["y"]), 6)] for p in _query((w, s, e, n), timeout=30)][:6000]


def one_building(body: dict) -> dict:
    """One building in the user's disaster, picked by a tap anywhere: the building as it stands
    (before), what the disaster does to it (after), moment by moment for a hurricane or tornado,
    and the same again if it were built differently ("what_if", "built_year"), with the rest of
    its square mile setting the scene (the local storm surge level) as in a full run."""
    at = body.get("at") or {}
    try:
        lon, lat = float(at["lon"]), float(at["lat"])
    except (TypeError, ValueError, KeyError) as e:
        raise ValueError("needs where you tapped: at.lon, at.lat") from e
    path = body.get("path") or []
    if not path:
        raise ValueError("draw the disaster first, then tap a building")
    lat0 = float(np.mean([float(p["lat"]) for p in path]))
    sq = body.get("square") or {}
    polys = sq.get("polygons") or [near_box(lon, lat)]
    square = {"label": str(sq.get("label") or "the blocks around it")[:80], "polygons": polys}
    g = square_all(rings_of(square))
    k = math.cos(math.radians(lat))
    dist = lambda b: math.hypot((b["lon"] - lon) * k, b["lat"] - lat) * 111320
    near = min(g["buildings"], key=dist, default=None)
    if near is None or dist(near) > NEAR_M:
        raise LookupError("No building on record right there. Tap on a roof (zoom in to see them).")
    only = [near["lon"], near["lat"]]
    common = {**body, "squares": [square], "_only": only}
    common.pop("at", None)
    common.pop("square", None)
    common.pop("building", None)
    base_body = {**common, "what_if": [], "built_year": None}
    base = run(base_body)
    changed_body = None
    if body.get("what_if") or body.get("built_year"):
        changed_body = common
    out_changed = run(changed_body) if changed_body else None
    kind = base["kind"]
    moving = kind in ("hurricane", "tornado")

    def story(b):
        if not moving:
            return None
        return building_story({**b, "_only": None, "building": {"square": 0, "lon": near["lon"], "lat": near["lat"]}})

    def part(r, b):
        if not r["points"]:
            return None
        p = r["points"][0]
        return {"point": p, "story": story(b), "reached": _reached(kind, p["hit"])}

    return {"kind": kind, "square": square, "before": {k_: near.get(k_) for k_ in PUBLIC}, "distance_m": round(dist(near)),
            "after": part(base, base_body), "changed": part(out_changed, changed_body) if out_changed else None,
            "what_if": list(body.get("what_if") or []), "built_year": body.get("built_year"), "climate_2050": bool(body.get("climate_2050")),
            "source": base.get("source", "")}
