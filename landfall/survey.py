"""Street-survey areas: every parcel's county record, its roof permits and
flood zone, and (once photos come in) what the AI reads off the survey's
street photos. Put on the buildings of any square that falls inside one.

The first is northwest Gainesville, Florida (NW 23rd to 39th Avenue, NW 43rd
to 83rd Street), where a 360-degree street-photo survey is planned. Its
records are built ahead of the photos by scripts/build_survey.py from:

- the Alachua County Property Appraiser's free bulk CAMA download (year
  built, effective year, heated area, stories, exterior wall, roof type,
  roofing, units, and the permits the appraiser keeps) and its public
  parcel outlines. Owner names are not kept.
- the City of Gainesville's building permits (dataGNV, 2011 to early 2023)
  for re-roofs inside city limits, as a cross-check on the appraiser's list.
- FEMA's National Flood Hazard Layer for each parcel's flood zone.
- the national structure inventory's points, so each parcel knows where its
  buildings stand (what a street photo has to look toward).

What the county calls the walls is the outside finish ("hardiboard",
"face brick"), not always the structure: brick is often a veneer on a wood
frame, so brick and stone leave the structure unknown. The roof "type" is
"gable/hip" for almost every house, so it doesn't say which; only a street
photo can. A re-roof permit dates the roof: since 2010 for the appraiser's
list, so "no permit" means the roof is older than that or went on without
one, not that it is original.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
SURVEYS = {
    "gainesville": {
        "label": "Northwest Gainesville street survey",
        "file": "survey_gainesville.json",
        # NW 83rd St to NW 43rd St, NW 23rd Ave to NW 39th Ave, padded ~60 m so
        # the houses on the far side of each boundary road are in too
        "box": (-82.4325, 29.6725, -82.3870, 29.6905),
    },
}

# the appraiser's exterior-wall codes -> the structure they imply (None: can't tell)
WALLS = {
    "CONCRETE BLOCK": "masonry", "CB STUCCO": "masonry", "CEMENT BRICK": "masonry", "PRECAST PANEL": "concrete",
    "HARDIBOARD": "wood frame", "ALUMINUM SIDNG": "wood frame", "CEDAR/REDWOOD": "wood frame", "SINGLE SIDING": "wood frame",
    "BOARD & BATTEN": "wood frame", "BD AND BAT AAV": "wood frame", "WOOD SHEATH": "wood frame", "WOOD SHINGLE": "wood frame",
    "TILE/WD STUCCO": "wood frame", "MODULAR METAL": "steel", "PRE-FINSH METL": "steel",
}
FRAME = {"MASONRY": "masonry", "WOOD FRAME": "wood frame", "STEEL": "steel", "REINFORCED CONC": "concrete", "FIREPROOF STL": "steel"}
# the appraiser's roofing codes -> the covers the hurricane odds know (shingles: 3-tab or laminated, can't tell)
ROOF_COVER = {"MODULAR METAL": "metal", "CLAY TILE": "tile", "CONCRETE TILE": "tile"}
# the codes in plain words for the map card
PLAIN = {
    "TILE/WD STUCCO": "stucco on wood frame", "CB STUCCO": "stucco on concrete block", "CONCRETE BLOCK": "concrete block",
    "HARDIBOARD": "fiber-cement siding", "ALUMINUM SIDNG": "aluminum siding", "CEDAR/REDWOOD": "cedar or redwood siding",
    "FACE BRICK": "face brick", "COMMON BRICK": "common brick", "CEMENT BRICK": "cement brick", "SINGLE SIDING": "single-layer siding",
    "BOARD & BATTEN": "board and batten", "BD AND BAT AAV": "board and batten", "WOOD SHEATH": "wood sheathing", "WOOD SHINGLE": "wood shingles",
    "MODULAR METAL": "metal panels", "PRE-FINSH METL": "prefinished metal", "STONE": "stone", "PRECAST PANEL": "precast concrete panels",
    "AVERAGE": None, "ABOVE AVERAGE": None,  # a grade, not a material: the record doesn't say
    "ASPHALT": "asphalt shingles", "MINIMUM": "basic roofing (grade only)", "TAR & GRAVEL": "tar and gravel (flat)", "ROLLED COMP": "rolled roofing",
    "CLAY TILE": "clay tile", "CONCRETE TILE": "concrete tile", "ASBESTOS SHING": "asbestos shingles", "WOOD SHINGLE ": "wood shingles",
    "GABLE/HIP": "gable or hip", "WOOD TRUSS": "wood truss", "FLAT": "flat", "RIGID FR/JOIST": "rigid frame or joists", "STEEL FR/TRUSS": "steel frame or truss",
    "SHED": "shed (one slope)", "IRREGULAR": "irregular", "MANSARD": "mansard",
}
CELL = 0.002  # deg, for finding a point's parcel quickly


def _desc(code: str | None) -> str | None:
    """'15-CONCRETE BLOCK' -> 'CONCRETE BLOCK'; codes meaning nothing -> None."""
    if not code:
        return None
    s = code.split("-", 1)[-1].strip()
    return None if s in ("N/A", "NONE", "") else s


def plain(code: str | None) -> str | None:
    d = _desc(code)
    return PLAIN.get(d, d.lower()) if d else None


def structure(walls: str | None, frame: str | None) -> str | None:
    """The structure (as the odds name it) the county's codes imply."""
    return FRAME.get(_desc(frame) or "") or WALLS.get(_desc(walls) or "")


def cover(roofing: str | None) -> str | None:
    return ROOF_COVER.get(_desc(roofing) or "")


@lru_cache(maxsize=4)
def load(name: str) -> dict | None:
    s = SURVEYS.get(name)
    p = DATA / s["file"] if s else None
    if not p or not p.exists():
        return None
    d = json.loads(p.read_text())
    st = DATA / s["file"].replace(".json", "_street.json")  # the AI's reads of the survey's photos (scripts/ingest_panos.py)
    if st.exists():
        sj = json.loads(st.read_text())
        reads = sj["buildings"]
        d["meta"]["street_source"] = sj.get("source")
        for r in d["parcels"]:
            if r["id"] in reads:
                r["street"] = {**reads[r["id"]], "source": sj.get("source")}
    for r in d["parcels"]:
        r["_survey"] = name
    grid: dict[tuple[int, int], list[int]] = {}
    for k, r in enumerate(d["parcels"]):
        xs = [x for x, _ in r["ring"]] or [r["pt"][0]]
        ys = [y for _, y in r["ring"]] or [r["pt"][1]]
        for i in range(int(min(xs) // CELL), int(max(xs) // CELL) + 1):
            for j in range(int(min(ys) // CELL), int(max(ys) // CELL) + 1):
                grid.setdefault((i, j), []).append(k)
    d["_grid"] = grid
    return d


def _inside(x: float, y: float, ring: list) -> bool:
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def which(lon: float, lat: float) -> str | None:
    """The survey area a point is in."""
    for name, s in SURVEYS.items():
        w, so, e, n = s["box"]
        if w <= lon <= e and so <= lat <= n:
            return name
    return None


def parcel_at(lon: float, lat: float) -> dict | None:
    """The surveyed parcel a point stands in, if any."""
    name = which(lon, lat)
    d = load(name) if name else None
    if not d:
        return None
    for k in d["_grid"].get((int(lon // CELL), int(lat // CELL)), []):
        r = d["parcels"][k]
        if r["ring"] and _inside(lon, lat, r["ring"]):
            return r
    return None


def roof_age(r: dict, today: int | None = None) -> dict:
    """How old the roof is, as far as the records say."""
    import datetime

    today = today or datetime.date.today().year
    permits = [p for p in r.get("roof_permits") or [] if p[0][:4].isdigit() and int(p[0][:4]) <= today]
    if permits:
        y = max(int(p[0][:4]) for p in permits)
        return {"roof_year": y, "roof_years_old": today - y, "roof_basis": "re-roof permit"}
    yb = r.get("eyb") if r.get("yb") is None else r.get("yb")
    since = (d := load(r.get("_survey", "gainesville"))) and d["meta"].get("permits_since")
    if yb and since and yb >= int(since[:4]):
        return {"roof_year": yb, "roof_years_old": today - yb, "roof_basis": "built then, no re-roof permit since"}
    if yb:
        return {"roof_year": None, "roof_years_old": None,
                "roof_basis": f"no re-roof permit on file since {since[:4] if since else 'the records began'}: older than that, or put on without one"}
    return {"roof_year": None, "roof_years_old": None, "roof_basis": "unknown"}


def facts(r: dict) -> dict:
    """What the map card shows from the county record of one parcel."""
    return {
        "parcel": r["id"], "address": r.get("addr"), "use": r.get("use"),
        "year_built": r.get("yb"), "effective_year": r.get("eyb"), "heated_sqft": r.get("sqft"), "stories": r.get("stories"),
        "walls": plain(r.get("walls")), "frame": _desc(r.get("frame")), "roof_type": plain(r.get("roof_type")), "roofing": plain(r.get("roofing")),
        "units": r.get("units"), "flood_zone": r.get("zone"), "roof_permits": len(r.get("roof_permits") or []),
        **roof_age(r),
        "street": r.get("street"),  # the AI's read of the survey's street photo, once there is one
    }


def attach(rows: list[dict], state: str | None = "FL", kind: str = "hurricane") -> int:
    """Put the county record (r["county"]) on every building inside a survey
    parcel, and let it fill or correct what the structure inventory guessed:
    year built (the county's own), structure (where the walls say), stories,
    roof cover (metal or tile), flood zone (FEMA's current map). Street-photo
    reads fill roof shape. Returns how many buildings got one."""
    from .structures import code_era

    n = 0
    for b in rows:
        r = parcel_at(b["lon"], b["lat"])
        if not r:
            continue
        f = facts(r)
        b["county"] = f
        if r.get("yb"):
            b["year_built"], b["year_source"] = r["yb"], "county property appraiser"
            b["code_era"] = code_era(r["yb"], state, kind)
        m = structure(r.get("walls"), r.get("frame"))
        if m:
            b["material"] = m
        if r.get("stories"):
            b["stories"] = r["stories"]
        c = cover(r.get("roofing"))
        if c:
            b["roof_cover"] = c
        if r.get("zone"):
            b["flood_zone"] = r["zone"]
        st = r.get("street") or {}
        if st.get("roof_shape") in ("hip", "gable") and not b.get("roof_shape"):
            b["roof_shape"] = st["roof_shape"]
        if not b.get("roof_cover") and st.get("roof_cover") in ("metal", "tile"):
            b["roof_cover"] = st["roof_cover"]
        n += 1
    return n


def targets(name: str) -> list[dict]:
    """The buildings a street photo has to look at: each surveyed parcel with a
    building on it, at its structure-inventory point (where the house stands)
    or, without one, the middle of the parcel."""
    d = load(name)
    out = []
    for r in d["parcels"] if d else []:
        if not r.get("yb") and not r.get("sqft"):
            continue  # vacant land
        pts = r.get("nsi") or [r["pt"]]
        out.append({"id": r["id"], "lon": pts[0][0], "lat": pts[0][1], "addr": r.get("addr")})
    return out


def distance_m(lon: float, lat: float, lon2: float, lat2: float) -> float:
    k = 111_320.0
    return math.hypot((lon2 - lon) * k * math.cos(math.radians(lat)), (lat2 - lat) * k)
