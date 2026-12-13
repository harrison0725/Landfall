"""Which way a river's flood water slopes, from one point the user puts on it.

A one-point flood used to be a flat surface: the ground there plus the depth, carried
everywhere. On a river the water runs downhill (about 17 ft a mile on the Guadalupe in July
2025), so a flat surface is right only near the click (eval/research/README.md, section 13).

Here the river is found on USGS 3DEP lidar heights, the way drainage.py finds creeks: water
runs to the lowest neighbor (priority flood), and the river is the path through the cell near
the click with the most ground draining to it, followed downstream and back upstream along its
biggest branch. The lidar shows the river's water surface, which bridges and banks make noisy,
so a straight line is fit to its height along the way (with the worst-fitting cells dropped
and fit again). The flood's surface then runs parallel to that line: at a building it is the
click's surface plus the line's rise or fall between the click and the stretch of river
nearest the building. Checked on the Guadalupe's high-water marks
(scripts/research_river_slope.py).
"""

from __future__ import annotations

import math

import numpy as np

SNAP_M = 100.0  # look this far from the click for the river
RIVER_KM2 = 2.0  # a river has at least this much ground draining to it (on the map)
DOWNHILL_M = 1000.0  # from the click, walk downhill at most this far to reach it; none: the water stays flat
MILES = 4.0  # follow the river this far each way from the click
UPSTREAM = "mirror"  # "branch": follow the biggest branch upstream; "mirror": only downstream, carried back along its direction


def stem(basin, lon: float, lat: float, miles: float = MILES) -> dict | None:
    """The river through the click: its cells from upstream to downstream, their distance
    along it (m) and lidar heights (ft), the line fit to them, and where the click sits."""
    k0 = basin.ij(lon, lat)
    if k0 is None:
        return None
    h, w = basin.h, basin.w
    i0, j0 = divmod(k0, w)
    cy = (basin.n0 - basin.s0) * 111320 / h
    cx = (basin.e0 - basin.w0) * 111320 * math.cos(math.radians((basin.n0 + basin.s0) / 2)) / w
    ri, rj = max(1, int(SNAP_M / cy)), max(1, int(SNAP_M / cx))
    ii, jj = np.mgrid[max(0, i0 - ri):min(h, i0 + ri + 1), max(0, j0 - rj):min(w, j0 + rj + 1)]
    ks = (ii * w + jj).ravel()
    k = int(ks[np.argmax(basin.acc[ks])])
    down, acc = basin.down, basin.acc
    # the click may sit on a bank or a slope beside the river on the lidar grid: walk downhill to it
    run = 0.0
    while acc[k] * basin.cell_km2 < RIVER_KM2:
        if down[k] < 0 or run > DOWNHILL_M:
            return None
        k = int(down[k])
        run += (cx + cy) / 2 * 1.2
    # each cell's biggest upstream neighbor (the main branch)
    src = np.nonzero(down >= 0)[0]
    best = np.full(len(down), -1, np.int64)
    order = src[np.argsort(acc[src], kind="stable")]  # smaller first, so the biggest wins
    best[down[order]] = order
    step = (cx + cy) / 2 * 1.2
    up = []
    u, run = k, 0.0
    while UPSTREAM == "branch" and run < miles * 1609 and best[u] >= 0:
        u = int(best[u])
        up.append(u)
        run += step
    dn = []
    d, run = k, 0.0
    while run < miles * 1609 and down[d] >= 0:
        d = int(down[d])
        dn.append(d)
        run += step
    cells = np.array(up[::-1] + [k] + dn, np.int64)
    si, sj = np.divmod(cells, w)
    along = np.cumsum(np.r_[0.0, np.hypot(np.diff(si) * cy, np.diff(sj) * cx)])
    z = basin.z.ravel()[cells]
    ok = np.isfinite(z)
    if ok.sum() < 10:
        return None
    a, b = np.polyfit(along[ok], z[ok], 1)
    res = np.abs(z - (a * along + b))
    keep = ok & (res <= np.nanpercentile(res[ok], 80))
    if keep.sum() >= 10:
        a, b = np.polyfit(along[keep], z[keep], 1)
    if a > 0:  # the line rises downstream: not a river this map can follow
        return None
    return {"lon": lon, "lat": lat, "cells": cells, "i": si, "j": sj, "along_m": along, "z_ft": z, "slope_ft_per_m": float(a), "click": len(up),
            "cy": cy, "cx": cx, "area_km2": float(basin.acc[k] * basin.cell_km2)}


def _along(st: dict, bi: float, bj: float) -> float:
    """How far along the river (m) the spot at grid row bi, column bj sits beside it. Ground
    behind the first cell is placed back along the river's own direction."""
    c0 = 0
    q = int(np.argmin(np.hypot((st["i"] - bi) * st["cy"], (st["j"] - bj) * st["cx"])))
    if q > c0 or st["click"] > 0:
        return float(st["along_m"][q])
    m = min(len(st["i"]) - 1, max(1, int(300 / ((st["cy"] + st["cx"]) / 2))))
    di, dj = (st["i"][m] - st["i"][0]) * st["cy"], (st["j"][m] - st["j"][0]) * st["cx"]
    dn = math.hypot(di, dj) or 1.0
    return min(0.0, ((bi - st["i"][0]) * st["cy"] * di + (bj - st["j"][0]) * st["cx"] * dj) / dn)


def rise_ft(st: dict, basin, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """How much higher (+) or lower (-) the river's line stands beside each building than
    beside the click, ft."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    to_i = lambda y: (basin.n0 - y) / (basin.n0 - basin.s0) * (basin.h - 1)  # noqa: E731
    to_j = lambda x: (x - basin.w0) / (basin.e0 - basin.w0) * (basin.w - 1)  # noqa: E731
    base = _along(st, to_i(st["lat"]), to_j(st["lon"]))
    return np.array([st["slope_ft_per_m"] * (_along(st, a, b) - base) for a, b in zip(to_i(lat), to_j(lon))])
