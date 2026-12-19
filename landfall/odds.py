"""Damage odds for the buildings in a 1-mile grid square, from past disasters
with buildings like them. No photos of a new disaster are needed.

For a square anywhere in the US it gathers each building's history:
- the year built: Florida's statewide parcel layer (the county tax roll) in
  Florida, else the USACE National Structure Inventory, whose year is the
  median for the census block, not the house;
- wall material, foundation and stories: the National Structure Inventory
  (often wrong: in Cedar Key it called most wood houses masonry);
- the green around it: mostly trees, some trees or lawn, or little green,
  read from Esri's satellite photo within about 12 m of the building;
and the building-rules era its year falls in (structures.code_era).

It groups the buildings by era, construction and green, then looks each
group up in the history: buildings that went through a disaster of the
same kind and were inspected afterwards (landfall/history/*.csv). The
share of look-alikes that were damaged is the group's odds, with a 90%
interval; when too few look-alikes match every factor, it drops the least
telling factor first (green, then foundation, then material) and says so.

Every square also carries each building's odds for every disaster type and
category in hazards.SCENARIOS (hurricane Category 1 to 5, tornado EF0 to EF5,
earthquake shaking, flood depth from damage curves; storm surge and wildfire
from the look-alikes above), so the map can switch between them.
"""

from __future__ import annotations

import csv
import io
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import debris, displaced, power
from .structures import FOUNDATION, MATERIAL, STATE_FIPS, _inside, _query, code_era

log = logging.getLogger(__name__)

HISTORY = Path(__file__).resolve().parent / "history"
ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
GREEN_ZOOM = 18
GREEN_RADIUS_M = 12.0
MIN_MATCH = 15
FACTORS = ["age", "construction", "green"]

# what each history counts as damaged, in the words shown to people
HISTORIES = {
    "hurricane": {
        "file": "helene_cedar_key.csv",
        "source": "Hurricane Helene (2024), Cedar Key, Florida: 771 buildings rated by the DesignSafe PRJ-6245 survey (checked against StEER field teams)",
        "damaged": "damaged (survey damage state 2 or worse: more than light damage)",
        "severe": "badly damaged or destroyed (damage state 4 or worse)",
    },
    "wildfire": {
        "file": "la_fires_dins.csv",
        "source": "2025 Eaton and Palisades fires, Los Angeles: about 30,000 buildings inspected by CAL FIRE",
        "damaged": "damaged (CAL FIRE minor or worse)",
        "severe": "destroyed (CAL FIRE: more than half gone)",
    },
}


# Fire jumps from house to house: in the 2025 Los Angeles fires, buildings 20 m or more from the
# nearest other building were damaged 44% of the time, closer ones 62% (scripts/research_fire_test.py).
SPACING_M = 20.0
SPACING = ("under 20 m to the next building", "20 m or more to the next building")


def spacing_labels(points: list[tuple[float, float]], others: list[tuple[float, float]] | None = None) -> list[str | None]:
    """How far each point stands from the nearest other building (others:
    the buildings to measure to, default the points themselves; sheds and
    garages are left out, as in the national structure inventory)."""
    if not points:
        return []
    others = others if others is not None else points
    if len(others) < 2:
        return [None] * len(points)
    lat0 = sum(y for _, y in points) / len(points)
    k = math.cos(math.radians(lat0))
    to = lambda pts: np.array([(x * 111320 * k, y * 111320) for x, y in pts], dtype=float)  # noqa: E731
    a, o = to(points), to(others)
    # numpy only (the website doesn't install scipy): is any other building within SPACING_M?
    # Buckets of SPACING_M, so each point only looks at the 9 around it.
    cell = {}
    for j, (cx, cy) in enumerate(np.floor(o / SPACING_M).astype(int)):
        cell.setdefault((cx, cy), []).append(j)
    out = []
    for (x, y), (cx, cy) in zip(a, np.floor(a / SPACING_M).astype(int)):
        near = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in cell.get((cx + dx, cy + dy), ())]
        d = np.hypot(o[near, 0] - x, o[near, 1] - y) if near else np.zeros(0)
        d = d[d > 0.5]  # the point itself, when it is one of the others
        out.append(SPACING[0] if d.size and d.min() < SPACING_M else SPACING[1])
    return out


# ---------------------------------------------------------------- the buildings in a square


def bbox_of(ring: list[list[float]]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


PARCEL_FIELDS = "ACT_YR_BLT,JV_HMSTD,DOR_UC,PHY_ADDR1,PHY_CITY,NO_RES_UNT"


def parcels_fl(bbox: tuple[float, float, float, float]) -> list[tuple[list, int, dict]]:
    """Florida parcels in a box with their year built and tax-roll facts:
    [(ring, year, {homestead, land_use, address, city})]."""
    import requests

    from .cost import CADASTRAL

    out, offset = [], 0
    while True:
        r = requests.get(CADASTRAL, params=dict(
            geometry=",".join(map(str, bbox)), geometryType="esriGeometryEnvelope", inSR=4326, outSR=4326,
            spatialRel="esriSpatialRelIntersects", outFields=PARCEL_FIELDS, where="ACT_YR_BLT>0", returnGeometry="true",
            geometryPrecision=6, resultOffset=offset, resultRecordCount=2000, f="geojson"), timeout=120)
        r.raise_for_status()
        feats = r.json().get("features", [])
        for f in feats:
            g, a = f.get("geometry") or {}, f.get("properties") or {}
            y = a.get("ACT_YR_BLT")
            facts = {"homestead": (a.get("JV_HMSTD") or 0) > 0, "land_use": (a.get("DOR_UC") or "").strip(),
                     "address": (a.get("PHY_ADDR1") or "").strip(), "city": (a.get("PHY_CITY") or "").strip(), "res_units": int(a.get("NO_RES_UNT") or 0)}
            rings = [g["coordinates"][0]] if g.get("type") == "Polygon" else [p[0] for p in g.get("coordinates", [])] if g.get("type") == "MultiPolygon" else []
            for ring in rings:
                out.append((ring, int(y), facts))
        if len(feats) < 2000 or offset > 20000:
            break
        offset += len(feats)
    return out


def _tile_xy(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


@lru_cache(maxsize=4096)
def _tile(z: int, x: int, y: int) -> np.ndarray | None:
    import requests
    from PIL import Image

    try:
        r = requests.get(ESRI.format(z=z, x=x, y=y), timeout=30)
        r.raise_for_status()
        return np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"))
    except Exception:  # noqa: BLE001 - a missing tile only leaves green unknown
        return None


def green_masks(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Trees and lawn in an Esri satellite tile. Trees are green and rough;
    lawn is green, smooth and bright. Smooth dark olive (muddy water) is
    neither."""
    import cv2

    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV).astype(np.float32)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
    std = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2, 0))
    greenish = (h >= 30) & (h <= 90) & (s >= 40)
    return greenish & (std >= 9) & (v >= 35), greenish & (std < 9) & (v >= 95)


def green_label(trees: float, lawn: float) -> str:
    if trees >= 0.35:
        return "mostly trees"
    if trees + lawn < 0.15:
        return "little green (pavement, sand, water or bare ground)"
    return "some trees or lawn"


def green_at(points: list[tuple[float, float]], z: int = GREEN_ZOOM) -> list[str | None]:
    """The green around each point (lon, lat) from Esri's satellite photo."""

    if not points:
        return []
    tiles = {(int(x), int(y)) for x, y in (_tile_xy(lon, lat, z) for lon, lat in points)}
    with ThreadPoolExecutor(8) as pool:
        got = dict(zip(tiles, pool.map(lambda t: _tile(z, *t), tiles)))
    out = []
    for lon, lat in points:
        fx, fy = _tile_xy(lon, lat, z)
        img = got.get((int(fx), int(fy)))
        if img is None:
            out.append(None)
            continue
        m_px = 156543.03392 * math.cos(math.radians(lat)) / 2 ** z
        rad = max(3, int(GREEN_RADIUS_M / m_px))
        cx, cy = int((fx % 1) * img.shape[1]), int((fy % 1) * img.shape[0])
        y0, y1, x0, x1 = max(0, cy - rad), min(img.shape[0], cy + rad + 1), max(0, cx - rad), min(img.shape[1], cx + rad + 1)
        crop = img[y0:y1, x0:x1]
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d2 = (yy - cy) ** 2 + (xx - cx) ** 2
        ring = (d2 <= rad**2) & (d2 >= (rad * 0.4) ** 2)  # around the building, not its roof
        if ring.sum() < 10:
            out.append(None)
            continue
        trees, lawn = green_masks(crop)
        n = ring.sum()
        out.append(green_label(float((trees & ring).sum()) / n, float((lawn & ring).sum()) / n))
    return out


def buildings_in(ring: list[list[float]], kind: str = "hurricane") -> dict:
    """Every building in a square with its history: year, era, material,
    foundation, stories, green, and where each fact came from.

    The lookups after the structure inventory (tax roll, green, design wind, seismic level,
    the coast, surge maps) don't need each other, so they run at the same time."""
    from . import hazards, trees

    bbox = bbox_of(ring)
    near = _query(bbox, timeout=90)
    nsi = [p for p in near if _inside(p["x"], p["y"], ring)]
    states = [STATE_FIPS.get(str(p.get("cbfips", ""))[:2]) for p in nsi]
    state = max(set(states), key=states.count) if states else None
    pts = [(round(p["x"], 6), round(p["y"], 6)) for p in nsi]
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    with ThreadPoolExecutor(max_workers=6) as pool:
        f_parcels = pool.submit(parcels_fl, bbox) if state == "FL" else None
        f_green = pool.submit(green_at, pts)
        f_trees = pool.submit(trees.cover_at, pts) if kind == "hurricane" else None
        f_place = pool.submit(hazards.site, bbox)
        f_wind = pool.submit(hazards.design_wind, round(cx, 3), round(cy, 3)) if nsi else None
        f_seis = pool.submit(hazards.seismic_level, round(cx, 2), round(cy, 2)) if nsi and state else None
        place = f_place.result()
        f_bands = pool.submit(hazards.surge_bands, bbox, pts) if nsi and place["surge_checked"] else None
        parcels = f_parcels.result() if f_parcels else []
        greens = f_green.result()
        covers = f_trees.result() if f_trees else [None] * len(pts)
        v = f_wind.result() if f_wind else None
        seismic = f_seis.result() if f_seis else None
        bands = f_bands.result() if f_bands else None
    # condo units stack on one footprint with one street address: count them per address
    from .occupancy import norm

    condo: dict[str, list[bool]] = {}
    for _ring, _y, f in parcels:
        if f["land_use"] == "004" and f["address"]:
            condo.setdefault(f"{f['city'].upper()}|{norm(f['address'])}", []).append(f["homestead"])
    rows = []
    for p in nsi:
        year, year_src, facts = None, None, None
        for pring, y, f in parcels:
            if _inside(p["x"], p["y"], pring):
                year, year_src, facts = y, "county tax roll", f
                break
        if year is None and p.get("med_yr_blt"):
            year, year_src = int(p["med_yr_blt"]), "structure inventory (median year for the block)"
        rows.append({
            "lon": round(p["x"], 6), "lat": round(p["y"], 6),
            "year_built": year, "year_source": year_src,
            "code_era": code_era(year, state, kind),
            "material": MATERIAL.get(p.get("bldgtype")),
            "foundation": FOUNDATION.get(p.get("found_type")),
            "stories": p.get("num_story"),
            "occtype": p.get("occtype"),  # the structure inventory's use code (RES1 house, RES3 apartments...)
            "flood_zone": p.get("firmzone"),
            # ground height, ft NAVD88 (the structure inventory's, from USGS elevation data; within 0.3 ft of the
            # surveyors' at Cedar Key and Horseshoe Beach, median of 1,057 buildings): sets surge depth
            "ground_ft": round(p["ground_elv"], 1) if p.get("ground_elv") is not None else None,
            # what it would cost to rebuild the structure (not the land or contents): the national structure
            # inventory's depreciated value raised to full rebuild cost at 2024 prices (hazards.rebuild_factor)
            "value": hazards.rebuild_value(p.get("val_struct")),
            # who uses it (landfall/occupancy.py); the address is only used to look up rental licenses
            **({"homestead": facts["homestead"], "land_use": facts["land_use"], "res_units": facts["res_units"], "_addr": facts["address"], "_city": facts["city"]} if facts else {}),
            **({"_units": len(cu), "_hmst_units": sum(cu)} if facts and (cu := condo.get(f"{facts['city'].upper()}|{norm(facts['address'])}")) else {}),
        })
    from . import survey

    survey.attach(rows, state, kind)  # county records where a street survey is planned or done
    for r, g, c in zip(rows, greens, covers):
        r["green"] = g
        r["tree_cover"] = c  # percent of the ground under tree crowns (USFS/NLCD map): fallen-tree risk in hazards.wind
    # spacing to the nearest other building, counting buildings just outside the square too
    for r, sp in zip(rows, spacing_labels([(r["lon"], r["lat"]) for r in rows], [(p["x"], p["y"]) for p in near])):
        r["spacing"] = sp
    if v is None and rows and place["coast_miles"] > hazards.INLAND_DESIGN_MI:
        v = hazards.INLAND_DESIGN_MPH  # ASCE's service down, far inland: the code's speed for the US interior
    for r in rows:
        r["v_ult"] = v  # ASCE 7 design wind speed at the square's center
        r["seismic"] = seismic  # ASCE 7 seismic design category there (USGS), for the Hazus design level
    if rows and place["surge_checked"]:
        place["surge_map_read"] = bands is not None  # without the live map, the 160 m depth data alone
        cats = list(hazards.SURGE_LAYERS)
        for k, r in enumerate(rows):
            # water above the ground in Category 1..5, whole feet (0: dry)
            r["surge"] = [hazards.surge_depth(c, r["lon"], r["lat"], bands[k][i] if bands else None) for i, c in enumerate(cats)]
    from . import occupancy, upkeep

    occupancy.mark(rows)
    upkeep.attach(rows)
    for r in rows:
        r["occupancy"] = occupancy.label(r)
    return {"state": state, "buildings": rows, "site": place}


# ---------------------------------------------------------------- the history


def age(r: dict) -> str:
    return r.get("code_era") or "year built unknown"


def construction(r: dict) -> str:
    m, f = r.get("material"), r.get("foundation")
    if not m and not f:
        return "construction unknown"
    return f"{m or 'unknown material'} on {f or 'unknown foundation'}"


def green(r: dict) -> str:
    return r.get("green") or "green unknown"


KEY = {"age": age, "construction": construction, "green": green}


@lru_cache(maxsize=8)
def history(kind: str) -> list[dict]:
    """Past buildings of this disaster kind: year, material, foundation,
    green, damaged (0/1), severe (0/1)."""
    h = HISTORIES.get(kind)
    if not h or not (HISTORY / h["file"]).exists():
        return []
    rows = []
    with (HISTORY / h["file"]).open() as fh:
        for r in csv.DictReader(fh):
            rows.append({
                "year_built": int(r["year_built"]) if r.get("year_built") else None,
                "material": r.get("material") or None,
                "foundation": r.get("foundation") or None,
                "green": r.get("green") or None,
                "spacing": r.get("spacing") or None,
                "damaged": int(r["damaged"]),
                "severe": int(r["severe"]),
            })
    return rows


def wilson(k: int, n: int, z: float = 1.645) -> tuple[float, float]:
    """90% interval for a share k of n."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


MATCH = {  # the factors a group is matched on, least telling dropped first
    "spacing": lambda r, state, kind: r.get("spacing"),
    "green": lambda r, state, kind: r.get("green"),
    "foundation": lambda r, state, kind: r.get("foundation"),
    "material": lambda r, state, kind: r.get("material"),
    "age": lambda r, state, kind: code_era(r.get("year_built"), state, kind),
}


def lookup(member: dict, past: list[dict], state: str | None, kind: str) -> dict:
    """Odds for a group (given one of its buildings) from the past buildings
    most like it."""
    have = [f for f in ("spacing", "age", "material", "foundation", "green")
            if MATCH[f](member, state, kind) and any(p.get(f if f != "age" else "year_built") for p in past)]
    use = list(have)
    while True:
        want = {f: MATCH[f](member, state, kind) for f in use}
        like = [p for p in past if all(MATCH[f](p, state, kind) == v for f, v in want.items())]
        if len(like) >= MIN_MATCH or not use:
            break
        use.pop()  # have is ordered spacing, age, material, foundation, green: drop from the end
    n = len(like)
    k = sum(p["damaged"] for p in like)
    s = sum(p["severe"] for p in like)
    lo, hi = wilson(k, n)
    return {
        "matched_on": use or ["nothing (all past buildings)"],
        "look_alikes": n,
        "chance_damaged": round(k / n, 2) if n else None,
        "chance_damaged_90pct": [round(lo, 2), round(hi, 2)],
        "chance_badly_damaged_or_destroyed": round(s / n, 2) if n else None,
    }


def range_sd() -> dict:
    """Model spread (log scale) for the 'likely between' ranges, by disaster type."""
    from . import hazards

    cal = hazards.calibration()
    hurricane = (cal or {}).get("range_sd_log", 0.3)
    return {"hurricane": hurricane, "other": max(0.5, hurricane)}


def estimate(ring: list[list[float]], kind: str = "hurricane", label: str = "", scenario: str | None = None, read_upkeep: bool = False) -> dict:
    """Group the buildings in a square and give each group's odds in one
    disaster scenario (a type and category, hazards.SCENARIOS), plus every
    scenario's odds for each kind of building so the map can switch."""
    from . import hazards

    got = buildings_in(ring, kind)
    rows, state = got["buildings"], got["state"]
    from . import upkeep

    new_reads = upkeep.read_square(rows) if read_upkeep and rows else None
    if new_reads:
        upkeep.attach(rows)
        from . import occupancy

        for r in rows:
            r["occupancy"] = occupancy.label(r)
    read = [r for r in rows if r.get("upkeep_points") is not None]
    upkeep_info = {
        "buildings_read": len(read),
        "run_down": sum(1 for r in read if r["upkeep_points"] >= 3),
        "unread": sum(1 for r in rows if not r.get("upkeep") and not r.get("upkeep_tried")),
        "no_photo": sum(1 for r in rows if r.get("upkeep_tried")),
        "unclear": sum(1 for r in rows if r.get("upkeep") and r.get("upkeep_points") is None),
        "looks_vacant": sum(1 for r in rows if (r.get("upkeep") or {}).get("looks_vacant") == "yes"),
        "photo_dates": sorted({r["upkeep"]["photo_date"][:7] for r in read if r["upkeep"].get("photo_date")}),
        "just_read": new_reads,
        "occupancy": {k: sum(1 for r in rows if r.get("occupancy") == k) for k in ("owner", "apartments", "rental", "other", "vacant")},
        "occupancy_labels": __import__("landfall.occupancy", fromlist=["LABELS"]).LABELS,
        "occupancy_means": "Florida only, from today's records: homestead exemption and multi-family land use with unit counts (tax roll), state vacation-rental licenses (DBPR) and the street-photo upkeep read. "
                           "Long-term rentals have no public list, so they count as second home or rental.",
        "occupancy_unknown": sum(1 for r in rows if r.get("occupancy") is None),
        "means": "AI read of street photos (Mapillary): neglect points 0-4 from overgrowth, roof wear, wall wear, sagging and yard junk. "
                 f"In hurricanes each point above 1 raises the odds of damage {upkeep.ODDS_DAMAGED}x and of bad damage {upkeep.ODDS_SEVERE}x, "
                 "as measured on 404 Cedar Key buildings after Helene; other disasters don't use it yet.",
    }
    sid = scenario if scenario in hazards.scenario_ids() else hazards.default_scenario(kind)
    t, cid = sid.split(":")
    place = got.get("site") or {}
    classes, index = hazards.odds_table(rows, state, place)
    for r, i in zip(rows, index):
        r["cls"] = i
        r["chance_damaged"] = classes[i]["odds"][sid][0]
    groups: dict[str, dict] = {}
    for r in rows:
        f = {k: KEY[k](r) for k in FACTORS}
        name = " · ".join(f[k] for k in FACTORS)
        g = groups.setdefault(name, {"group": name, **f, "buildings": 0, "_members": []})
        g["buildings"] += 1
        g["_members"].append(r)
        r["group"] = name
    measured = t in hazards.MEASURED
    hkind = hazards.MEASURED.get(t)
    past = history(hkind) if measured else []
    h = HISTORIES.get(hkind) if measured else None
    for g in groups.values():
        ms = g.pop("_members")
        if measured:
            g.update(lookup(ms[0], past, state, hkind) if past else {})
            if past:  # members can differ in what isn't in the group's name (spacing): average their own odds
                own = [classes[m["cls"]]["odds"][sid] for m in ms]
                if all(o[0] is not None for o in own):
                    g["chance_damaged"] = round(sum(o[0] for o in own) / len(own), 2)
                    g["chance_badly_damaged_or_destroyed"] = round(sum(o[1] for o in own) / len(own), 2)
        else:
            sev = [classes[m["cls"]]["odds"][sid][1] for m in ms]
            g["chance_damaged"] = round(sum(m["chance_damaged"] for m in ms) / len(ms), 2)
            g["chance_badly_damaged_or_destroyed"] = round(sum(sev) / len(sev), 2)
            loss = [classes[m["cls"]]["odds"][sid][2] for m in ms]
            if loss and loss[0] is not None:
                g["expected_repair_cost_share_of_value"] = round(sum(loss) / len(loss), 3)
                g["expected_repair_dollars"] = round(sum(x * (m.get("value") or 0) for x, m in zip(loss, ms)))
            wet = [classes[m["cls"]]["odds"][sid][3] for m in ms]
            if wet and wet[0] is not None:
                g["chance_water_above_first_floor"] = round(sum(wet) / len(wet), 2)
            g["from"] = "damage curves"
    rows_sorted = sorted(groups.values(), key=lambda g: -g["buildings"])
    outlook = None
    if rows:
        try:
            from . import climate

            lon = sum(p[0] for p in ring) / len(ring)
            lat = sum(p[1] for p in ring) / len(ring)
            outlook = climate.outlook(rows, classes, index, state, place, lon, lat, range_sd()["hurricane"])
        except Exception:  # noqa: BLE001  (the square's odds still stand without it)
            outlook = None
        if outlook is not None and state:  # NOAA's tornado record covers the US only
            try:
                from . import tornadoes

                outlook["tornado"] = tornadoes.outlook(rows, lon, lat)
            except Exception:  # noqa: BLE001
                outlook["tornado"] = None
    what_if = None
    if rows:
        try:
            what_if = hazards.what_if(rows, state, place)
        except Exception:  # noqa: BLE001  (the square's odds still stand without it)
            log.exception("what-if totals failed; the panel hides its switches")
            what_if = None
    strengthen = None
    if rows and state:  # hurricanes only; the roof and code surveys are of US houses
        try:
            from . import strengthen as _strengthen

            strengthen = _strengthen.blocks(rows, state, place, ring)
        except Exception:  # noqa: BLE001  (the square's odds still stand without it)
            log.exception("strengthen-first blocks failed; the panel hides its tab")
    known = [r["chance_damaged"] for r in rows if r["chance_damaged"] is not None]
    sc = hazards.SCENARIOS[t]
    cat_label = next(c[1] for c in sc["categories"] if c[0] == cid)
    if measured:
        source = h["source"] if h and past else f"no past {hkind} with inspected buildings in Landfall yet"
        notes = ("These are odds from look-alike buildings in one past disaster, not a forecast of this place: how hard it hits "
                 "(surge depth, distance from the fire) matters more than how a house was built. ")
    else:
        source = hazards.SOURCES[t]
        notes = (f"These are odds for a {sc['name'].lower()} at {cat_label}, {sc['note']}. ")
        if t == "hurricane" and place:
            gust = place["gusts"][cid]
            sb = sorted(r["surge"][list(hazards.SURGE_LAYERS).index(cid)] for r in rows if r.get("surge"))
            sb = [b for b in sb if b]
            wet = len(sb)
            inside = sum(classes[i]["odds"][sid][3] or 0 for i in index)
            notes += (f"The square is {place['coast_miles']} miles from the nearest coast, so a {cat_label} storm's winds are down to about "
                      f"{gust} mph gusts here (Kaplan and DeMaria inland decay, at {place['forward_mph']:.0f} mph forward speed"
                      + (f"; {place['gusts_slow'][cid]} to {place['gusts_fast'][cid]} mph if it moves at {place['slow_mph']:.0f} to {place['fast_mph']:.0f} mph, "
                         "which inland can change the odds a lot" if place['gusts_slow'][cid] != place['gusts_fast'][cid] else "") + "). ")
            if not place.get("surge_checked"):
                notes += "It is too far inland for storm surge. "
            else:
                notes += (f"In the National Hurricane Center's worst case for a {cat_label} storm at high tide, {wet} of {len(rows)} "
                          f"buildings have surge water" + (f" (typically {sb[len(sb) // 2]} ft deep), and about {round(inside)} would have water "
                          "above the first floor. Water inside is flooding, which isn't counted as damage. " if sb else ". "))
                if place.get("surge_map_read") is False:
                    notes += "The live 10 m surge map couldn't be read, so the 160 m depth data alone says which buildings get wet. "
    for r in rows:  # homes in each building, for the homes-people-can't-live-in tile
        r["households"] = debris.households(r)
    return {
        "square": label or "the picked square",
        "disaster_kind": kind,
        "scenario": sid,
        "scenario_label": f"{sc['name']}: {cat_label}",
        "state": state,
        "buildings": len(rows),
        "expected_damaged": round(sum(known)) if known else None,
        "groups": rows_sorted,
        "by_category": hazards.by_category(rows, classes, index, t),
        "site": place,
        "expected_repair_dollars": (round(sum((classes[i]["odds"][sid][2] or 0) * (r.get("value") or 0) for r, i in zip(rows, index)))
                                    if index and classes[index[0]]["odds"][sid][2] is not None else None),
        "rebuild_value_dollars": round(sum(r.get("value") or 0 for r in rows)),
        # interior water repairs (drywall, insulation, wood panels): apart from the damage counts, already inside
        # expected_repair_dollars
        "expected_water_repair_dollars": (round(sum((classes[i]["odds"][sid][4] or 0) * (r.get("value") or 0) for r, i in zip(rows, index)))
                                          if index and classes[index[0]]["odds"][sid][4] is not None else None),
        "debris": (debris.square(rows, place["gusts"]) if t == "hurricane" and place and place.get("gusts") else None),
        "displaced": displaced.rule() if t == "hurricane" else None,
        "power": (power.square(sum(r["households"] for r in rows), place["gusts"], state)
                  if t == "hurricane" and place and place.get("gusts") else None),
        "water_repairs_means": {"what": "expected cost to replace what water above the first floor ruins (drywall, insulation, "
                                        "wood panels and floors); included in the repair total, not counted as damage",
                                "source": hazards.WATER_REPAIR_SOURCE, "evidence": hazards.WATER_REPAIR_EVIDENCE},
        "range_sd_log": range_sd(),
        "outlook": outlook,
        "what_if": what_if,
        "strengthen": strengthen,
        "upkeep": upkeep_info,
        "range_means": "90% 'likely between' range for counts: chance from building to building plus how far off Landfall was at 7 surveyed "
                       "hurricane places (eval/research); other disasters are untested, so their range is wider",
        "expected_repair_cost_share_of_value": (round(sum(classes[i]["odds"][sid][2] for i in index) / len(index), 3)
                                                if index and classes[index[0]]["odds"][sid][2] is not None else None),
        "history": source,
        "damaged_means": h["damaged"] if h else "more than light damage to the building itself (flooding inside is given separately)",
        "severe_means": h["severe"] if h else "badly damaged or destroyed",
        "points": rows,
        "classes": classes,
        "notes": notes + "Repair dollars are the expected repair share times each building's rebuild cost from the national structure inventory "
        "(the structure only, not land or belongings). Year built is from the county tax roll in Florida, elsewhere the block's median year. Material and foundation come from "
        "the national structure inventory, which is often wrong (unknown material is treated as wood frame). Green is from today's satellite photo. "
        "The map can switch to any disaster type and category without asking again.",
    }
