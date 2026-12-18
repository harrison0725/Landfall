"""Tree cover around each building, for the fallen-tree risk in hazards.wind.

From the USFS / NLCD tree canopy cover map (percent of each 30 m cell under tree crowns,
conterminous US, one map a year; served by the federal GeoPlatform). The fit that uses it
(scripts/research_tree_risk.py) read the map for the year before the storm; a prediction reads
the newest year. Outside the conterminous US, or when the service doesn't answer, cover is
unknown (None) and hazards.wind uses the typical cover from the fit.
"""

from __future__ import annotations

import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger(__name__)

CANOPY = "https://imagery.geoplatform.gov/iipp/rest/services/Vegetation/USFS_EDW_NLCD_TCC_CONUS/ImageServer"
NEWEST_YEAR = 2025
_CACHE: dict[tuple[float, float, int], float | None] = {}


def raster_id(year: int) -> int:
    """The service's raster for a year: 1985 -> 40 ... 2024 -> 79, 2025 -> 80."""
    return min(max(int(year), 1985), NEWEST_YEAR) - 1945


def _batch(pts: list[tuple[float, float]], year: int) -> list[float | None]:
    import requests

    r = requests.post(CANOPY + "/getSamples", data={
        "geometry": json.dumps({"points": [list(p) for p in pts], "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryMultipoint", "returnFirstValueOnly": "true",
        "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [raster_id(year)]}), "f": "json"}, timeout=30)
    r.raise_for_status()
    out: list[float | None] = [None] * len(pts)
    for s in r.json().get("samples", []):
        try:
            v = float(s["value"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= v <= 100:  # 254/255 mark no data and background
            out[s["locationId"]] = v
    return out


def cover_at(points: list[tuple[float, float]], year: int = NEWEST_YEAR) -> list[float | None]:
    """Percent tree cover at each (lon, lat), or None where unknown."""
    keys = [(round(x, 5), round(y, 5), year) for x, y in points]
    need = list(dict.fromkeys(k for k in keys if k not in _CACHE))
    chunks = [need[i:i + 800] for i in range(0, len(need), 800)]
    if chunks:
        def one(chunk):
            try:
                return _batch([(k[0], k[1]) for k in chunk], year)
            except Exception:  # noqa: BLE001 - no tree cover only means the typical cover is used
                log.warning("tree cover: the canopy service didn't answer", exc_info=True)
                return [math.nan] * len(chunk)
        with ThreadPoolExecutor(4) as pool:
            for chunk, vals in zip(chunks, pool.map(one, chunks)):
                for k, v in zip(chunk, vals):
                    if not (isinstance(v, float) and math.isnan(v)):  # don't remember a failed call
                        _CACHE[k] = v
        while len(_CACHE) > 300_000:
            _CACHE.pop(next(iter(_CACHE)))
    return [_CACHE.get(k) for k in keys]
