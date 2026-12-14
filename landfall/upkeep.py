"""How well each building was kept up, read by AI from street photos.

A house that is falling apart before a storm (rusted or curling roof,
rotted siding, sagging porch, brush grown over it) is weaker when the wind
and water come. In Cedar Key, buildings the AI rated as run-down in street
photos taken 13 months before Hurricane Helene were damaged far more often:
each "neglect point" below raised the odds of damage 1.26x and of bad
damage 1.30x, with flood zone, first-floor height and build era held
fixed (404 surveyed buildings; eval/vacancy_check.md). Holding distance
to open water and the measured water fixed too, Cedar Key homes still
showed it (1.37x per point; eval/research/README.md section 9); in
Horseshoe Beach, with about 10 ft of water, it did not show clearly
(1.44x, p = 0.13; 0.79x for bad damage), so the numbers stay at the
first study's. The same reads say whether a building looks vacant.

Photos come from Mapillary (landfall/street.py): for each building the
newest photo within 35 m that looks toward it, cut from the full-size
image so paint, rust and rot show. Reads are kept on disk, so a square read
once is instant after that. Cedar Key starts with the reads from that study
(history/upkeep_cedar_key.json, photos of Aug 29, 2023).

Neglect points (0-4): the sum of five 0-3 signs (overgrowth, roof wear,
wall wear, sagging structure, yard debris), capped at 4. Boarded windows
are read but not counted: in the study's photos they were storm shutters
going up the day before Hurricane Idalia, not abandonment.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from . import street

SIGNS = ["overgrowth", "openings", "roof", "walls", "structure", "debris"]
COUNTED = ["overgrowth", "roof", "walls", "structure", "debris"]
MAX_POINTS = 4
# Odds ratio per neglect point, centered on the study's average (1.0 point), so an unread
# building keeps the odds it had. Logistic regression on 404 Cedar Key buildings, Helene
# DS2+ / DS4+ (PRJ-6245), with flood zone, first floor and build era held fixed.
ODDS_DAMAGED = 1.26  # 95% CI 1.05-1.52
ODDS_SEVERE = 1.30  # 95% CI 1.04-1.64
MEAN_POINTS = 1.0
RADIUS_M = 35
MAX_READS = 150  # per square per click: about two minutes
STORE = Path(os.environ.get("LANDFALL_DATA", "data")) / "cache" / "upkeep.json"
SEED = Path(__file__).parent / "history" / "upkeep_cedar_key.json"
_lock = threading.Lock()

PROMPT = """You look at street photos of one building. Judge how well it is kept up and whether anyone seems to live in or use it. Judge only the building closest to the middle of the photos; if the photos don't show a building clearly, set "visible" to false.

Rate each sign 0 (none) to 3 (severe): 1 = a little, in one spot; 2 = clear, on a good part of the building or yard; 3 = over most of it. Give 0 when you can't clearly see the sign.
- "overgrowth": weeds, vines on the walls, uncut lawn, trees or brush grown over the house or driveway
- "openings": boarded, broken or missing windows or doors
- "roof": tarp, missing or curling shingles, rust, holes, sagging roofline, moss
- "walls": peeling, faded or chalky paint; mildew, rust or water stains; rotted, warped, loose or missing boards or siding; patched or mismatched panels; cracks; gray, weathered bare wood; stained or dirty block. Look at every wall you can see, not only the front
- "structure": sagging porch or deck, leaning walls or stairs, damaged pilings
- "debris": junk, trash, abandoned cars or furniture in the yard

Signs someone lives in or uses it: cars parked, curtains or blinds, plants in pots, mowed lawn, lights, furniture on the porch, mailbox, open business. List what you see. An empty driveway or parking lot alone does not make a building look vacant (many are second homes or closed for the day): say "yes" only with clear neglect (broken openings, heavy overgrowth, a roof or walls left in disrepair), "maybe" for some neglect with no signs of use, else "no".

Also read its roof. "roof_shape": "hip" if it slopes down on all four sides with no flat triangular wall at the ends; "gable" if two sloped sides meet at a ridge with a flat triangular wall at each end; "hip and gable" for a main roof of one kind with a wing or porch of the other; "complex" for many ridges and valleys; "flat"; null if you can't see it. "roof_cover": "asphalt shingles" (small overlapping flat tabs), "metal" (long panels with raised seams or corrugations), "tile" (curved or thick clay or concrete pieces), "other", or null.

If the building has fresh damage from a storm, fire or flood (a roof torn off, walls punched in, a debris pile from a disaster, a brand-new blue tarp), set "storm_damage" to true: that is not upkeep.

Answer only with JSON:
{"visible": true or false, "storm_damage": true or false, "roof_shape": "hip" | "gable" | "hip and gable" | "complex" | "flat" | null, "roof_cover": "asphalt shingles" | "metal" | "tile" | "other" | null, "overgrowth": 0-3, "openings": 0-3, "roof": 0-3, "walls": 0-3, "structure": 0-3, "debris": 0-3,
 "lived_in_signs": [short strings], "condition": "good" | "fair" | "poor" | "derelict",
 "looks_vacant": "yes" | "maybe" | "no", "evidence": "one sentence"}"""


def points(read: dict) -> int | None:
    """Neglect points 0-4, or None when the read doesn't count."""
    if not read or not read.get("visible") or read.get("storm_damage") or "error" in read:
        return None
    return min(MAX_POINTS, sum(int(read.get(k) or 0) for k in COUNTED))


def adjust(p: float, pts: int | None, severe: bool = False) -> float:
    """Move a chance of damage by the building's neglect points (odds scale)."""
    if pts is None or p <= 0 or p >= 1:
        return p
    f = (ODDS_SEVERE if severe else ODDS_DAMAGED) ** (pts - MEAN_POINTS)
    return p * f / (1 - p + p * f)


def _key(lon: float, lat: float) -> str:
    return f"{lon:.5f},{lat:.5f}"


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _near(reads: dict, lon: float, lat: float, within_m: float) -> dict | None:
    best, bd = None, within_m
    for k, v in reads.items():
        x, y = map(float, k.split(","))
        d = math.hypot((x - lon) * street.M_PER_DEG_LAT * math.cos(math.radians(lat)), (y - lat) * street.M_PER_DEG_LAT)
        if d <= bd:
            best, bd = v, d
    return best


def summary(read: dict) -> dict:
    """What the map card shows for one building."""
    signs = [k for k in SIGNS if int(read.get(k) or 0) >= 2]
    return {
        "points": points(read), "condition": read.get("condition"), "looks_vacant": read.get("looks_vacant"),
        "signs": signs, "lived_in": (read.get("lived_in_signs") or [])[:3], "evidence": read.get("evidence", ""),
        "photo_date": read.get("photo_date"), "photo_id": read.get("photo_id"),
        "roof_shape": read.get("roof_shape"), "roof_cover": read.get("roof_cover"),
    }


def roof(read: dict) -> tuple[str | None, str | None]:
    """Roof shape and covering for the hurricane odds (hazards._roof_shape_adjust,
    _roof_cover_adjust). Checked against field engineers on 546 houses after
    Harvey, Irma, Michael and Laura (scripts/research_roof_reads.py): where
    both call it hip or gable they agree 87% of the time; covering 96%
    (metal right 78% of the times the AI says metal, tile 8 of 9). Shingles
    stay unknown: 3-tab and laminated, which differ in the odds, look alike."""
    if not read or not read.get("visible") or "error" in read:
        return None, None
    shape = read.get("roof_shape") if read.get("roof_shape") in ("hip", "gable") else None
    cover = read.get("roof_cover") if read.get("roof_cover") in ("metal", "tile") else None
    return shape, cover


def attach(rows: list[dict]) -> int:
    """Put stored reads on the buildings (r["upkeep"], r["upkeep_points"]).
    Seed reads match within 15 m (the study's survey points sit inside the
    outlines; the structure inventory's points are near their middle)."""
    store = _load(STORE)
    seed = _load(SEED)
    n = 0
    for r in rows:
        read = store.get(_key(r["lon"], r["lat"])) or (_near(seed, r["lon"], r["lat"], 15) if seed else None)
        if read and read.get("no_photo"):
            r["upkeep_tried"] = True  # no street photo of it (as of that day)
        elif read and "error" not in read:
            r["upkeep"] = summary(read)
            r["upkeep_points"] = points(read)
            shape, cover = roof(read)
            if shape and not r.get("roof_shape"):
                r["roof_shape"] = shape
            if cover and not r.get("roof_cover"):
                r["roof_cover"] = cover
            n += 1
    return n


def _photos(rows: list[dict], log) -> dict[str, list[dict]]:
    """The newest photo looking at each building, any date up to today."""
    tok = street.token()
    if not tok or not rows:
        return {}
    pad = RADIUS_M / street.M_PER_DEG_LAT * 1.5
    lons, lats = [r["lon"] for r in rows], [r["lat"] for r in rows]
    shots = street.search((min(lons) - pad, min(lats) - pad, max(lons) + pad, max(lats) + pad), date(2014, 1, 1), datetime.now(timezone.utc).date(), tok)
    log("upkeep_photos", photos=len(shots))
    out = {}
    for r in rows:
        cands = street.pick(shots, r["lon"], r["lat"], radius_m=RADIUS_M, per_building=12)
        if not cands:
            continue
        newest = max(c["captured"] for c in cands)
        out[_key(r["lon"], r["lat"])] = [c for c in cands if c["captured"] == newest][:2]
    return out


def _image(p: dict) -> str | None:
    import requests
    from PIL import Image

    tok = street.token()
    try:
        url = street._get(p["image_id"], {"fields": "thumb_original_url"}, tok).get("thumb_original_url") or p["url"]
        img = Image.open(io.BytesIO(requests.get(url, timeout=90).content)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    v = street.view_toward(img, p["heading"], p["bearing"], p["is_pano"], fov=70)
    if p["is_pano"]:
        w, h = v.size
        v = v.crop((0, int(h * 0.2), w, h))  # less sky
    v.thumbnail((1280, 1280))
    buf = io.BytesIO()
    v.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _read(photos: list[dict]) -> dict:
    from .agent import muse_chat

    parts = [{"type": "text", "text": PROMPT}]
    for i, p in enumerate(photos, 1):
        url = _image(p)
        if url:
            parts += [{"type": "text", "text": f"Photo {i}: taken {p['captured']}, {p['distance_m']:.0f} m away."}, {"type": "image_url", "image_url": {"url": url}}]
    if len(parts) == 1:
        return {"error": "photos could not be downloaded"}
    last = ""
    for _ in range(3):
        try:
            text, model = muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=3000)
            out = json.loads(text[text.find('{'):text.rfind('}') + 1])
            return {**out, "model": model, "photo_date": photos[0]["captured"], "photo_id": photos[0]["image_id"]}
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
    return {"error": last}


def read_square(rows: list[dict], log=lambda *a, **k: None, cap: int = MAX_READS) -> dict:
    """Read upkeep for buildings in a square that have no read yet, up to
    `cap` per call, nearest to the middle first. Returns counts."""
    store = _load(STORE)
    seed = _load(SEED)
    todo = [r for r in rows if _key(r["lon"], r["lat"]) not in store and not (seed and _near(seed, r["lon"], r["lat"], 15))]
    if not todo:
        return {"read": 0, "no_photo": 0, "left": 0}
    cx, cy = sum(r["lon"] for r in rows) / len(rows), sum(r["lat"] for r in rows) / len(rows)
    todo.sort(key=lambda r: (r["lon"] - cx) ** 2 + (r["lat"] - cy) ** 2)
    photos = _photos(todo, log)
    have = [r for r in todo if _key(r["lon"], r["lat"]) in photos][:cap]
    new: dict[str, dict] = {}
    with ThreadPoolExecutor(12) as ex:
        for r, read in zip(have, ex.map(lambda r: _read(photos[_key(r["lon"], r["lat"])]), have)):
            if "error" not in read:
                new[_key(r["lon"], r["lat"])] = read
    today = datetime.now(timezone.utc).date().isoformat()
    for r in todo:
        if _key(r["lon"], r["lat"]) not in photos:
            new[_key(r["lon"], r["lat"])] = {"no_photo": today}  # not searched again
    with _lock:
        store = _load(STORE)
        store.update(new)
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(store))
    left = len([r for r in todo if _key(r["lon"], r["lat"]) in photos]) - len(have)
    log("upkeep", read=len(have), no_photo=len(todo) - len(photos), left=left)
    return {"read": len(new) - (len(todo) - len(photos)), "no_photo": len(todo) - len(photos), "left": left}
