"""Street-survey photos in: match each building to its best photos, cut the
view toward it out of each 360-degree panorama, and have the AI read how it
is built.

The survey firm delivers full-size equirectangular panoramas and a table with
one row per photo: file name, time, latitude, longitude, camera heading. Column
names vary between firms, so several spellings are accepted (see COLUMNS).
Heading is taken as the compass direction of the MIDDLE column of the
panorama (as Mapillary stores it). If a firm's heading means something else
(the left edge, or travel direction with the camera turned), pass
heading_offset: the "check" sheet (scripts/ingest_panos.py ... check) shows
twelve crops with their addresses so a person can see in a minute whether
the crops face the right houses.

A plain (not 360) photo is used as it is, if the building is within
`max_offset_deg` of where the camera points.

What the AI reads matches the earlier research reads of Mapillary photos
(scripts/research_street_facts.py), so the two can be compared: walls,
foundation, stories, first-floor height, roof shape and roof covering.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path

from . import street

COLUMNS = {
    "file": ("file", "filename", "file_name", "image", "image_name", "name", "photo"),
    "time": ("time", "timestamp", "datetime", "date_time", "captured", "captured_at", "gps_time", "date"),
    "lat": ("lat", "latitude", "gps_lat", "y"),
    "lon": ("lon", "lng", "long", "longitude", "gps_lon", "gps_lng", "x"),
    "heading": ("heading", "yaw", "bearing", "compass", "compass_angle", "azimuth", "direction", "course"),
    "is_pano": ("is_pano", "pano", "panorama", "type"),
}
PROMPT = """You see street photos of one building. Read how the building is built. Judge only the building closest to the middle of the photos. If no building is clearly visible, say so and leave the rest null. If a house number is readable on the building, mailbox or curb, give it.

Answer only with JSON:
{"visible": true or false,
 "material": "wood frame" | "masonry" | "concrete" | "steel" | "manufactured (mobile) home" | null,
 "wall_finish": "brick" | "stucco" | "painted block" | "siding" | "wood" | "stone" | "metal" | "other" | null,
 "foundation": "slab" | "crawlspace" | "piers" | "piles" | "solid wall" | "fill" | null,
 "stories": 1 | 2 | 3 | 4 | null,
 "first_floor_ft": number (height of the first living floor above the ground, in feet) or null,
 "roof_shape": "hip" | "gable" | "hip and gable" | "flat" | "complex" | null,
 "roof_cover": "shingle" | "metal" | "tile" | "other" | null,
 "roof_condition": "new or like new" | "fair" | "worn" | "damaged" | null,
 "house_number": "digits as written" or null,
 "sure": 0 to 1,
 "evidence": "one sentence"}

Notes:
- material is the walls' structure, not the siding: vinyl or wood siding on studs is "wood frame"; block walls are "masonry". Brick can be a veneer on a wood frame: call it "masonry" only if you see block or solid brick (for example at an unfinished corner or a garage), otherwise null with wall_finish "brick".
- foundation: "slab" if the floor is at the ground; "crawlspace" if raised a little on a closed short wall; "piers" if on short open posts or blocks; "piles" if raised high on tall posts or pilings; "solid wall" if raised high on closed walls; "fill" if it sits on a built-up mound.
- roof_condition: "worn" for curling, missing or stained shingles, moss, patches or sagging; "damaged" for holes, tarps or missing sections."""
MATERIALS = {"wood frame", "masonry", "concrete", "steel", "manufactured (mobile) home"}
FOUNDATIONS = {"slab", "crawlspace", "piers", "piles", "solid wall", "fill"}
SHAPES = {"hip", "gable", "hip and gable", "flat", "complex"}
COVERS = {"shingle": "asphalt shingles", "metal": "metal", "tile": "tile", "other": "other"}


@dataclass(frozen=True)
class Photo:
    file: str
    time: str
    lon: float
    lat: float
    heading: float
    is_pano: bool | None  # None: decide from the image's shape


def _pick_col(head: list[str], want: str) -> str | None:
    low = {h.strip().lower(): h for h in head}
    return next((low[c] for c in COLUMNS[want] if c in low), None)


def read_table(path: Path, heading_offset: float = 0.0) -> list[Photo]:
    """The firm's per-photo table (CSV or tab-separated)."""
    text = path.read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;")
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    if not rows:
        return []
    head = list(rows[0].keys())
    col = {k: _pick_col(head, k) for k in COLUMNS}
    missing = [k for k in ("file", "lat", "lon", "heading") if not col[k]]
    if missing:
        raise ValueError(f"the photo table has no column for {', '.join(missing)} (columns: {', '.join(head)})")
    out = []
    for r in rows:
        try:
            lat, lon, hd = float(r[col["lat"]]), float(r[col["lon"]]), float(r[col["heading"]])
        except (TypeError, ValueError):
            continue  # a photo with no position can't be matched
        pano = None
        if col["is_pano"]:
            v = str(r[col["is_pano"]]).strip().lower()
            pano = v in ("1", "true", "yes", "pano", "panorama", "360", "equirectangular") if v else None
        out.append(Photo(r[col["file"]].strip(), (r[col["time"]] or "").strip() if col["time"] else "", lon, lat, (hd + heading_offset) % 360, pano))
    return out


def match(photos: list[Photo], targets: list[dict], radius_m: float = 30, per_building: int = 2,
          max_offset_deg: float = 35, min_apart_m: float = 8) -> dict[str, list[dict]]:
    """For each building ({id, lon, lat}), its best photos: close, and seeing
    the front square-on (for a panorama, the building off to the side of the
    direction of travel rather than straight ahead). Photos picked for one
    building are at least `min_apart_m` apart, so the second shows another side."""
    cell = radius_m / street.M_PER_DEG_LAT
    grid: dict[tuple[int, int], list[Photo]] = {}
    for p in photos:
        grid.setdefault((int(p.lon // cell), int(p.lat // cell)), []).append(p)
    out = {}
    for t in targets:
        i, j = int(t["lon"] // cell), int(t["lat"] // cell)
        cands = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for p in grid.get((i + di, j + dj), []):
                    dist, bearing = street._offset(p.lon, p.lat, t["lon"], t["lat"])
                    if dist > radius_m or dist < 5:
                        continue  # closer than 5 m the photo shows a wall, not the building
                    off = street._angle(p.heading, bearing)
                    if p.is_pano is False and off > max_offset_deg:
                        continue
                    # panorama: best at 90 degrees to the travel direction; plain photo: straight ahead
                    skew = abs(90 - off) if p.is_pano is not False else off
                    cands.append((dist + 0.15 * skew, dist, bearing, off, p))
        cands.sort(key=lambda c: c[0])
        kept: list[tuple] = []
        for c in cands:
            if all(street._offset(c[4].lon, c[4].lat, k[4].lon, k[4].lat)[0] >= min_apart_m for k in kept):
                kept.append(c)
            if len(kept) == per_building:
                break
        if kept:
            out[t["id"]] = [dict(file=p.file, time=p.time, distance_m=round(d, 1), bearing=round(b), heading=round(p.heading),
                                 offset_deg=round(o), is_pano=p.is_pano) for _, d, b, o, p in kept]
    return out


def crop(img, heading: float, bearing: float, is_pano: bool | None, fov: float = 70.0, side: int = 1280):
    """The view toward the building: for a panorama (2:1 image), the part facing
    it; a plain photo as it is. Shrunk to `side` pixels."""
    if is_pano is None:
        is_pano = abs(img.size[0] / img.size[1] - 2.0) < 0.05
    out = street.view_toward(img.convert("RGB"), heading, bearing, is_pano, fov=fov)
    out.thumbnail((side, side))
    return out


def ask(crops: list[Path], picks: list[dict]) -> dict:
    """The AI's read of one building from its crops."""
    from . import agent

    parts = [{"type": "text", "text": PROMPT}]
    for k, (f, p) in enumerate(zip(crops, picks), 1):
        when = f"taken {p['time'][:10]}, " if p.get("time") else ""
        parts.append({"type": "text", "text": f"Photo {k}: {when}{p['distance_m']:.0f} m from the building."})
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode()}})
    err = ""
    for _ in range(3):
        try:
            txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=3000)
            return json.loads(txt[txt.find("{"): txt.rfind("}") + 1]) | {"model": model}
        except Exception as e:  # noqa: BLE001 - try again, then keep the error
            err = str(e)[:200]
    return {"error": err}


def clean(read: dict, picks: list[dict]) -> dict:
    """A read kept to the allowed answers, for the map and the odds."""
    ok = "error" not in read and bool(read.get("visible"))
    st, ff = read.get("stories"), read.get("first_floor_ft")
    hn = read.get("house_number")
    return {
        "visible": ok,
        "material": read.get("material") if ok and read.get("material") in MATERIALS else None,
        "wall_finish": read.get("wall_finish") if ok else None,
        "foundation": read.get("foundation") if ok and read.get("foundation") in FOUNDATIONS else None,
        "stories": int(st) if ok and isinstance(st, (int, float)) and 1 <= st <= 6 else None,
        "first_floor_ft": float(ff) if ok and isinstance(ff, (int, float)) and -1 <= ff <= 30 else None,
        "roof_shape": read.get("roof_shape") if ok and read.get("roof_shape") in SHAPES else None,
        "roof_cover": COVERS.get(read.get("roof_cover")) if ok else None,
        "roof_condition": read.get("roof_condition") if ok else None,
        "house_number": str(hn).strip() if ok and hn not in (None, "", "null") else None,
        "sure": read.get("sure") if ok else None,
        "evidence": str(read.get("evidence") or "")[:300],
        "photo_date": max((p.get("time") or "")[:10] for p in picks) or None,
        "photos": [p["file"] for p in picks],
        "model": read.get("model"),
    }


def number_matches(read: dict, address: str | None) -> bool | None:
    """Does the house number the AI read match the parcel's address? None if
    either is missing. A check that the photo matched the right parcel."""
    hn, addr = read.get("house_number"), (address or "").split(" ")[0]
    if not hn or not addr.isdigit():
        return None
    return "".join(ch for ch in hn if ch.isdigit()) == addr


def distance(a: dict, b: dict) -> float:
    return math.hypot((a["lon"] - b["lon"]) * street.M_PER_DEG_LAT * math.cos(math.radians(a["lat"])), (a["lat"] - b["lat"]) * street.M_PER_DEG_LAT)
