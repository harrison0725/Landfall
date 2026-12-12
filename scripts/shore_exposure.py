"""How close each surveyed building stands to open water, and how much open
water faces it. Writes eval/research/shore.csv.

Step 4 of the December 2026 plan: water damage learned in one town didn't
carry over to another (Cedar Key 1.75 times too high, Horseshoe Beach 0.72
times too low). The town-level shore distance in buildings.csv comes from a
coarse world coastline (tenths of a mile, and over a mile for every Fort
Myers Beach house on a barrier island), so this measures it properly.

Water = USGS 3DEP ground at or below 0.5 ft NAVD88 (about mean high water
on this coast; lidar flattens water surfaces), on 10 m cells, plus cells the
service leaves empty (open water). For each building:

* shore_m: distance to the nearest water cell;
* fetch_km: the longest straight run of water in any of 16 directions,
  starting at the first water within 300 m (waves grow with the open water
  the wind blows across, up to 5 km here);
* water_share_500m: share of the ground within 500 m that is water.

Run: python scripts/shore_exposure.py
"""

from __future__ import annotations

import io
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "eval" / "research"
CELL = 10.0
WATER_FT = 0.5
PAD_KM = 5.0
MAX_FETCH_KM = 5.0
DIRS = 16


def dem(w, s, e, n) -> np.ndarray:
    import requests
    from PIL import Image

    from landfall.simulate import DEM_EXPORT

    k = math.cos(math.radians((s + n) / 2))
    gw, gh = round((e - w) * 111320 * k / CELL), round((n - s) * 111320 / CELL)
    # the export refuses very large images: fetch in strips
    step = max(1, math.ceil(gh / 500))
    rows = []
    for i in range(step):
        s_i = s + (n - s) * i / step
        n_i = s + (n - s) * (i + 1) / step
        h_i = round(gh / step)
        cols = []
        cstep = max(1, math.ceil(gw / 500))
        for j in range(cstep):
            w_j = w + (e - w) * j / cstep
            e_j = w + (e - w) * (j + 1) / cstep
            for attempt in range(8):
                try:
                    r = requests.get(DEM_EXPORT, params={"bbox": f"{w_j},{s_i},{e_j},{n_i}", "bboxSR": 4326, "imageSR": 4326,
                                                         "size": f"{round(gw / cstep)},{h_i}", "format": "tiff", "pixelType": "F32", "f": "image"}, timeout=180)
                    r.raise_for_status()
                    try:
                        import tifffile

                        a = np.asarray(tifffile.imread(io.BytesIO(r.content)), dtype=float)
                    except ImportError:
                        a = np.array(Image.open(io.BytesIO(r.content)), dtype=float)
                    cols.append(a)
                    break
                except Exception as ex:  # noqa: BLE001
                    print("dem retry", str(ex)[:80], flush=True)
                    import time

                    time.sleep(3 * (attempt + 1))
            else:
                raise RuntimeError("USGS elevation service failed")
        rows.append(np.hstack(cols))
    return np.vstack(rows[::-1])  # strips were fetched south to north; images are north-up


def measure(g: pd.DataFrame) -> pd.DataFrame:
    from scipy import ndimage

    lat0 = float(g["lat"].mean())
    k = math.cos(math.radians(lat0))
    pad_lat, pad_lon = PAD_KM / 111.32, PAD_KM / (111.32 * k)
    w, e = g["lon"].min() - pad_lon, g["lon"].max() + pad_lon
    s, n = g["lat"].min() - pad_lat, g["lat"].max() + pad_lat
    z = dem(w, s, e, n)
    z[(z < -1000) | (z > 9000)] = np.nan
    water = ~np.isfinite(z) | (z / 0.3048 <= WATER_FT)
    # specks of low ground inland (ditches, ponds) aren't open water: keep water bodies of 1 ha or more
    lab, nlab = ndimage.label(water)
    sizes = ndimage.sum(water, lab, range(1, nlab + 1))
    keep = np.zeros(nlab + 1, bool)
    keep[1:] = sizes * CELL * CELL >= 10_000
    water = keep[lab]
    dist = ndimage.distance_transform_edt(~water) * CELL
    H, W = water.shape
    yy, xx = np.mgrid[-50:51, -50:51]
    disk = (yy ** 2 + xx ** 2) <= 50 ** 2
    out = []
    for r in g.itertuples():
        x = int((r.lon - w) / (e - w) * W)
        y = int((n - r.lat) / (n - s) * H)
        if not (0 <= x < W and 0 <= y < H):
            out.append({"id": r.id})
            continue
        best = 0.0
        for a in range(DIRS):
            dx, dy = math.sin(2 * math.pi * a / DIRS), -math.cos(2 * math.pi * a / DIRS)
            started, run = False, 0.0
            for step in range(1, int(MAX_FETCH_KM * 1000 / CELL) + int(300 / CELL)):
                px, py = int(x + dx * step), int(y + dy * step)
                if not (0 <= px < W and 0 <= py < H):
                    break
                if water[py, px]:
                    started = True
                    run += CELL
                    if run >= MAX_FETCH_KM * 1000:
                        break
                elif started:
                    break
                elif step * CELL > 300:
                    break
            best = max(best, run)
        y0, y1, x0, x1 = max(0, y - 50), min(H, y + 51), max(0, x - 50), min(W, x + 51)
        sub = water[y0:y1, x0:x1]
        dmask = disk[(y0 - y + 50):(y1 - y + 50), (x0 - x + 50):(x1 - x + 50)]
        out.append({"id": r.id, "shore_m": round(float(dist[y, x]), 0), "fetch_km": round(best / 1000, 2),
                    "water_share_500m": round(float(sub[dmask].mean()), 3)})
    return pd.DataFrame(out)


def main() -> None:
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    # only the towns where the survey measured the water (Cedar Key, Horseshoe Beach, Fort Myers Beach),
    # in 0.1 degree blocks so the few far-off buildings don't stretch one town's map over 40 km
    t = t[t["event"].isin(["Helene 2024", "Ian 2022"]) & t["water_ft"].notna()]
    parts = []
    for town, g in t.groupby([t["lon"].round(1), t["lat"].round(1)]):
        m = measure(g)
        print(town, m.describe().round(2).to_string(), flush=True)
        parts.append(m)
    pd.concat(parts).to_csv(OUT / "shore.csv", index=False)
    print("wrote", OUT / "shore.csv")


if __name__ == "__main__":
    main()
