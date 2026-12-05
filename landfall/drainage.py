"""Where a hurricane's rain water goes once it hits the ground, on USGS 3DEP lidar heights.

Water runs downhill. Some of it ends in closed dips (a yard, a street sag, a sinkhole pond) and
stands there until the dip is full; then it spills over and runs on. The rest reaches a creek,
which rises with the rain from everything upstream of it, and floods the low ground beside it.
This follows the methods NOAA's Office of Water Prediction uses for its flood inundation maps:

- Dips and flow: priority-flood depression filling with an epsilon slope, which also gives each
  cell the neighbor its water runs to (Barnes, Lehman and Mulla 2014, Computers & Geosciences
  62: 117-127). A dip holds water up to the height where it spills (its filled height).
- Creeks: every cell with at least CHANNEL_KM2 draining to it. Each piece of ground drains to
  the first creek cell downhill; its height above that cell is its HAND, height above nearest
  drainage (Nobre et al. 2011, Journal of Hydrology 404: 13-29).
- How high a creek rises: a synthetic rating curve from Manning's equation on the HAND geometry
  of each stretch of creek (Zheng, Tarboton et al. 2018, JAWRA 54: 785-806; NOAA OWP's SRC
  fact sheet, 2025): cross-section = water volume / length, wetted perimeter = flooded bed area /
  length, Manning's n = 0.05 (the constant NOAA's National Water Model HAND mapping adopted).
- How much water the creek carries: the rain's runoff from everything upstream (TR-55, rain.py),
  averaged over the time water takes to reach the creek (velocity method, 0.3 m/s shallow flow).

The lidar shows a creek's water surface, not its bed, so stages are rises above normal water.
Ground drained from outside the map (big rivers) is not counted: those buildings are flagged.
"""

from __future__ import annotations

import heapq
import math
import os
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

CHANNEL_KM2 = 0.5  # creeks start where half a square kilometer drains to a cell
MANNING_N = 0.05
FLOW_M_S = 0.3  # how fast water moves to the creek over flat Florida ground (TR-55 shallow flow, unpaved, ~0.5% slope)
REACH_M = 300.0  # creeks are rated in stretches about this long
# Checked against USGS creek gauges (scripts/check_drainage.py -> eval/drainage_check.csv): 184
# storm rises at 29 small Florida creeks in 8 storms, 2017-2024. The rating curves above put the
# rise at 0.46x what the gauges measured at the median (the 30 m lidar grid and a single
# Manning's n make creeks look wider and smoother than they are), steadily so: refit leaving out
# each storm in turn, the factor stays between 1.8 and 2.3. So rises are doubled, the way NOAA
# calibrates its own synthetic rating curves against USGS gauges. After that the middle error is
# about 0.3 ft, but any one creek can be off by about 2 ft either way (mean miss 2.1 ft).
STAGE_FACTOR = 2.0
BASIN_DEG = 0.045  # the map around a square reaches about 5 km out each way, for the ground upstream
SNAP_DEG = 0.02  # squares near each other share a map
_lock = threading.Lock()
_cache: OrderedDict[tuple, Basin] = OrderedDict()
NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


class Basin:
    """The drainage of a patch of ground: dips, creeks, and each cell's height above its creek."""

    def __init__(self, z_ft: np.ndarray, bbox: tuple, cell_m: float):
        self.z = z_ft.astype(float)
        self.h, self.w = self.z.shape
        self.w0, self.s0, self.e0, self.n0 = bbox
        self.cell_m = float(cell_m)
        n = self.h * self.w
        zf = self.z.ravel()
        nan = ~np.isfinite(zf)
        # priority flood from the edges (and from no-data, which is water leaving the map)
        filled = np.where(nan, -1e9, zf).copy()
        down = np.full(n, -1, np.int64)
        done = nan.copy()
        order: list[int] = []
        heap: list[tuple[float, int]] = []
        for i in range(self.h):
            for j in range(self.w):
                k = i * self.w + j
                if done[k]:
                    continue
                edge = i in (0, self.h - 1) or j in (0, self.w - 1)
                if not edge:
                    for di, dj in NB:
                        if nan[(i + di) * self.w + j + dj]:
                            edge = True
                            break
                if edge:
                    done[k] = True
                    heapq.heappush(heap, (filled[k], k))
        eps = 1e-4
        w, h = self.w, self.h
        while heap:
            lv, k = heapq.heappop(heap)
            order.append(k)
            i, j = divmod(k, w)
            for di, dj in NB:
                ii, jj = i + di, j + dj
                if 0 <= ii < h and 0 <= jj < w:
                    m = ii * w + jj
                    if not done[m]:
                        done[m] = True
                        filled[m] = max(zf[m], lv + eps)
                        down[m] = k
                        heapq.heappush(heap, (filled[m], m))
        self.order = np.array(order, np.int64)  # outlets first, then uphill
        self.down = down
        self.filled = filled
        # how many cells drain through each cell
        acc = np.where(nan, 0, 1).astype(np.int64)
        for k in self.order[::-1]:
            d = down[k]
            if d >= 0:
                acc[d] += acc[k]
        self.acc = acc
        # does ground from off the map drain through here? (edge cells collect from outside)
        self.cell_km2 = (self.cell_m / 1000.0) ** 2
        chan = acc * self.cell_km2 >= CHANNEL_KM2
        self.chan = chan
        target = np.full(n, -1, np.int64)
        for k in self.order:
            if chan[k]:
                target[k] = k
            elif down[k] >= 0:
                target[k] = target[down[k]]
        self.target = target
        # ground near the map's edge may have more ground beyond it draining the same way: a creek
        # whose ground reaches the edge may carry water from off the map
        near = np.zeros((self.h, self.w), bool)
        near[:3, :] = near[-3:, :] = near[:, :3] = near[:, -3:] = True
        touch = near.ravel().copy()
        for k in self.order[::-1]:
            d = down[k]
            if d >= 0 and touch[k]:
                touch[d] = True
        self.touch = touch
        zc = np.where(target >= 0, zf[np.maximum(target, 0)], np.nan)
        self.hand = zf - zc
        self._reaches()
        self._dips()

    # ---------------------------------------------------------------- creeks
    def _reaches(self):
        """Cut the creeks into stretches about REACH_M long, split where creeks join, and give
        each its rating curve (stage ft -> flow m3/s)."""
        n = self.h * self.w
        step = self.cell_m * 1.2  # average of straight and diagonal steps
        ups = np.zeros(n, np.int64)  # creek cells flowing into each cell
        for k in np.nonzero(self.chan)[0]:
            d = self.down[k]
            if d >= 0:
                ups[d] += 1
        reach = np.full(n, -1, np.int64)
        run = np.zeros(n)
        nr = 0
        for k in self.order:
            if not self.chan[k]:
                continue
            d = self.down[k]
            if d >= 0 and self.chan[d] and ups[d] == 1 and run[d] < REACH_M:
                reach[k] = reach[d]
                run[k] = run[d] + step
            else:
                reach[k] = nr
                run[k] = step
                nr += 1
        self.reach_of_cell = reach
        tr = np.where(self.target >= 0, reach[np.maximum(self.target, 0)], -1)
        self.reach = tr
        hs = np.arange(0, 40.25, 0.25)  # stage, ft above the creek's water
        self.stages = hs
        self.rating = []
        self.reach_area = []
        self.reach_partial = []
        zf = self.z.ravel()
        for r in range(nr):
            cells = np.nonzero(reach == r)[0]
            L = max(len(cells) * step, step)
            area_km2 = float(self.acc[cells].max() * self.cell_km2)
            zc = zf[cells]
            slope = max((float(np.nanmax(zc)) - float(np.nanmin(zc))) * 0.3048 / L, 1e-4)
            hand = self.hand[tr == r]
            hand = np.sort(hand[np.isfinite(hand)]) * 0.3048  # m
            q = np.zeros(len(hs))
            for i, hft in enumerate(hs[1:], 1):
                hm = hft * 0.3048
                wet = hand[hand < hm]
                if not len(wet):
                    continue
                vol = float((hm - wet).sum()) * self.cell_m ** 2
                bed = len(wet) * self.cell_m ** 2
                a = vol / L
                p = bed / L
                q[i] = a * (a / p) ** (2 / 3) * math.sqrt(slope) / MANNING_N
            self.rating.append(np.maximum.accumulate(q))
            self.reach_area.append(area_km2)
            self.reach_partial.append(bool(self.touch[cells].any()))

    def stage_ft(self, reach: int, q_m3s: float) -> float:
        """How high the creek stands (ft above its normal water) carrying q_m3s."""
        if reach < 0 or q_m3s <= 0:
            return 0.0
        qs = self.rating[reach]
        if q_m3s >= qs[-1]:
            return float(self.stages[-1])
        return min(float(np.interp(q_m3s, qs, self.stages)) * STAGE_FACTOR, float(self.stages[-1]))

    # ---------------------------------------------------------------- dips
    def _dips(self):
        """Closed dips: ground below its filled (spill) height, in connected pieces."""
        import cv2

        zf = self.z.ravel()
        deep = (self.filled - np.where(np.isfinite(zf), zf, self.filled)) > 0.1
        nlab, lab = cv2.connectedComponents(deep.reshape(self.h, self.w).astype(np.uint8), connectivity=8)
        self.dip = lab.ravel().astype(np.int64) - 1  # -1: not in a dip
        self.dip_info = []
        for d in range(nlab - 1):
            cells = np.nonzero(self.dip == d)[0]
            # where the dip spills: the cell whose water leaves it; everything uphill of it drains in
            out = [k for k in cells if self.down[k] < 0 or self.dip[self.down[k]] != d]
            pour = max(out, key=lambda k: self.acc[k]) if out else cells[0]
            zs = np.sort(zf[cells])
            spill = float(self.filled[cells].min())
            self.dip_info.append({"zs": zs, "spill": spill, "area_cells": int(self.acc[pour])})

    def dip_level(self, d: int, excess_in: float) -> float:
        """Water level (ft) in dip d once the runoff beyond the drains (inches over everything
        draining into it) has run in; never above where it spills."""
        info = self.dip_info[d]
        zs, spill = info["zs"], info["spill"]
        need = excess_in / 12.0 * info["area_cells"]  # ft x cells
        if need <= 0:
            return float(zs[0])
        k = np.arange(1, len(zs) + 1)
        lvl = (need + np.cumsum(zs)) / k
        ok = np.nonzero(np.append(lvl[:-1] <= zs[1:], True))[0][0]
        return min(float(lvl[ok]), spill)

    # ---------------------------------------------------------------- a building
    def ij(self, lon: float, lat: float) -> int | None:
        i = int(round((self.n0 - lat) / (self.n0 - self.s0) * (self.h - 1)))
        j = int(round((lon - self.w0) / (self.e0 - self.w0) * (self.w - 1)))
        if not (0 <= i < self.h and 0 <= j < self.w):
            return None
        return i * self.w + j

    def spot(self, lon: float, lat: float) -> dict | None:
        """What the water does at a building: its ground, its dip, its creek stretch and height
        above it, the ground draining to that creek, and how long water takes to get there."""
        k = self.ij(lon, lat)
        if k is None or not np.isfinite(self.z.ravel()[k]):
            return None
        r = int(self.reach[k])
        area = self.reach_area[r] if r >= 0 else 0.0
        # does the creek's ground run off the map? then the creek also carries water we can't see
        partial = bool(r >= 0 and self.reach_partial[r])
        tc_h = max(1.0, 1.5 * math.sqrt(area * 1e6) / FLOW_M_S / 3600) if area else 1.0
        return {"z": float(self.z.ravel()[k]), "dip": int(self.dip[k]), "reach": r, "hand": float(self.hand[k]) if r >= 0 else None,
                "area_km2": area, "tc_h": tc_h, "partial": partial}

    def depth_ft(self, sp: dict, excess_dip_in: float, creek_q_m3s: float) -> tuple[float, str | None]:
        """Water above the building's ground: the deeper of its dip's pond and its creek's flood."""
        dip_d = 0.0
        if sp["dip"] >= 0:
            dip_d = max(0.0, self.dip_level(sp["dip"], excess_dip_in) - sp["z"])
        creek_d = 0.0
        if sp["reach"] >= 0 and sp["hand"] is not None:
            creek_d = max(0.0, self.stage_ft(sp["reach"], creek_q_m3s) - sp["hand"])
        if max(dip_d, creek_d) <= 0:
            return 0.0, None
        return round(max(dip_d, creek_d), 1), ("dip" if dip_d >= creek_d else "creek")


def creek_flow(runoff_in: np.ndarray, hours: np.ndarray, area_km2: float, tc_h: float) -> np.ndarray:
    """Creek flow (m3/s) over time from the runoff so far (inches) over the ground draining to it:
    the runoff of the last tc_h hours, spread over those hours."""
    if area_km2 <= 0 or len(runoff_in) == 0:
        return np.zeros(len(runoff_in))
    back = np.interp(hours - tc_h, hours, runoff_in, left=0.0)
    return (runoff_in - back) * 0.0254 * area_km2 * 1e6 / (tc_h * 3600)


DISK = Path(os.environ.get("LANDFALL_DATA", "data")) / "cache" / "basins"
DISK_MAX = 600  # ground-height maps kept on disk (about 0.3 MB each)
_inflight: dict[tuple, threading.Event] = {}


def _from_disk(key: tuple) -> dict | None:
    f = DISK / f"{key[0]:.3f}_{key[1]:.3f}.npz"
    if not f.exists():
        return None
    try:
        with np.load(f) as d:
            return {"z": d["z"].astype(float), "bbox": tuple(float(v) for v in d["bbox"]), "cell_m": float(d["cell_m"])}
    except (OSError, ValueError, KeyError):
        return None


def _to_disk(key: tuple, dem: dict) -> None:
    try:
        DISK.mkdir(parents=True, exist_ok=True)
        f = DISK / f"{key[0]:.3f}_{key[1]:.3f}.npz"
        tmp = f.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, z=dem["z"].astype(np.float32), bbox=np.array(dem["bbox"]), cell_m=np.array(dem["cell_m"]))
        tmp.replace(f)
        old = sorted(DISK.glob("*.npz"), key=lambda p: p.stat().st_mtime)
        for p in old[:-DISK_MAX]:
            p.unlink(missing_ok=True)
    except OSError:
        pass


def basin_for(lon: float, lat: float, fetch) -> Basin | None:
    """The drainage map around a place, shared by nearby squares. fetch(bbox) -> dem dict.
    Ground heights are kept on disk, so a place's map is downloaded once (about 15 s)."""
    cx = round(lon / SNAP_DEG) * SNAP_DEG
    cy = round(lat / SNAP_DEG) * SNAP_DEG
    key = (round(cx, 3), round(cy, 3))
    while True:
        with _lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
            ev = _inflight.get(key)
            if ev is None:  # this thread builds it; others asking for the same place wait for it
                _inflight[key] = threading.Event()
                break
        ev.wait(180)
    try:
        dem = _from_disk(key)
        if dem is None:
            k = math.cos(math.radians(cy))
            bbox = (cx - BASIN_DEG / k, cy - BASIN_DEG, cx + BASIN_DEG / k, cy + BASIN_DEG)
            dem = fetch(bbox)
            if dem is None:
                return None
            _to_disk(key, dem)
        b = Basin(dem["z"], dem["bbox"], dem["cell_m"])
        with _lock:
            _cache[key] = b
            while len(_cache) > 48:
                _cache.popitem(last=False)
        return b
    finally:
        with _lock:
            _inflight.pop(key).set()


def prefetch(squares: list[list], fetch, soils) -> None:
    """Get the drainage maps and soils of picked squares ready in the background, while the
    person looks at the squares, so the run doesn't wait for the downloads."""
    from concurrent.futures import ThreadPoolExecutor

    def one(rings):
        xs = [x for r in rings for x, _ in r]
        ys = [y for r in rings for _, y in r]
        try:
            basin_for(float(np.mean(xs)), float(np.mean(ys)), fetch)
            soils(rings)
        except Exception:  # noqa: BLE001
            pass

    def run():
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(one, squares))

    threading.Thread(target=run, daemon=True).start()
