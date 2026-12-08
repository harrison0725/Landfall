"""A country's disasters over time: which ones hit, what they cost, and how
long the lights took to come back.

Sources (built by scripts/build_timeline.py into history/timeline/):

* Which disasters: GDACS orange and red alerts since 2000 (cyclones,
  earthquakes, floods, volcanoes, droughts, wildfires), newer alerts fetched
  live. In the US, NOAA's billion-dollar disasters (1980-2024) add severe
  storms, winter storms, freezes and the cost of each event.
* Losses per year: EM-DAT (CRED / UCLouvain) damages and deaths by type,
  via Our World in Data. EM-DAT's own event table needs an account, so the
  loss graph is by year, not by event (except NOAA's US events).
* Recovery: there is no standard record of how long places take to recover.
  We use the time until the lights at night came back: NASA's Black Marble
  daily night lights (VNP46A2, gap-filled and moonlight-corrected, served by
  NASA GIBS) summed over the area GDACS marked as hit hardest, compared with
  the five weeks before. Lights come back when power and people do; it does
  not mean every building was rebuilt. Only since 2012 (the satellite's
  start) and only for disasters with a place (cyclones, earthquakes, floods).
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import logging
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import requests

log = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent / "history" / "timeline"
CACHE = Path(os.environ.get("LANDFALL_DATA", "data")) / "cache" / "timeline"
GDACS_LIST = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
GDACS_GEO = "https://www.gdacs.org/gdacsapi/api/polygons/getgeometry"
GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
LIGHTS_LAYER = "VIIRS_SNPP_GapFilled_BRDF_Corrected_DayNightBand_Radiance"
LIGHTS_START = dt.date(2012, 3, 1)
UA = {"User-Agent": "landfall-research (country timeline)"}

# GDACS event type -> our kind; NOAA disaster type -> our kind
GDACS_KIND = {"TC": "cyclone", "EQ": "earthquake", "FL": "flood", "VO": "volcano", "DR": "drought", "WF": "wildfire"}
NOAA_KIND = {"Tropical Cyclone": "cyclone", "Severe Storm": "storm", "Flooding": "flood", "Drought": "drought",
             "Wildfire": "wildfire", "Winter Storm": "winter", "Freeze": "cold"}
# which EM-DAT loss type each kind falls under
LOSS_TYPE = {"cyclone": "storm", "storm": "storm", "winter": "storm", "earthquake": "earthquake", "flood": "flood",
             "volcano": "volcano", "drought": "drought", "wildfire": "wildfire", "cold": "extreme_temperature"}
MEASURABLE = {"cyclone", "earthquake", "flood"}
# NOAA's US list counts the territories too (Maria is a US billion-dollar disaster)
US_TERRITORIES = ["PRI", "VIR", "GUM", "ASM", "MNP"]

# night-lights rules
# A lit place (500 m pixel at least LIT bright in the five weeks before) "went
# dark" on a night when it shines at less than half its before level. Some
# places get brighter after a disaster (rescue lights, generators, people who
# moved), so we count dark places instead of adding up all light. Even on
# ordinary nights a few places look dark (clouds, satellite angle): that
# share, measured on the nights before, is the "normal" level.
LIT = 3.0            # nW/(cm2 sr)
HALF = 0.5
MIN_LIT = 25         # fewer lit places than this: too dark to measure
ROUGH_LIT = 250      # fewer than this: measured, but rough (a few clouds or lamps swing the share)
DIP_MARGIN = 0.08    # worst night within 8 points of normal: lights barely went out
BACK_SHARE = 0.2     # "most lights back": 80% of the outage gone (dark share under normal + 20% of the outage)...
STAY_SHARE = 0.35    # ...and still under normal + 35% of it at the next look
METRIC_V = 2        # bump when the measurement changes, so old results are measured again
AFTER_DAYS = [3, 7, 10, 14, 21, 28, 35, 42, 56, 70, 90, 120, 150, 180, 240, 300, 365, 450, 540, 730]


# ---------------------------------------------------------------- built data
@lru_cache(maxsize=1)
def _losses() -> dict:
    return json.loads((HERE / "yearly_losses.json").read_text())


@lru_cache(maxsize=1)
def _gdacs_built() -> dict:
    with gzip.open(HERE / "gdacs_events.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _noaa() -> list[dict]:
    lines = (HERE / "us_billion.csv").read_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Name,"))
    out = []
    for r in csv.DictReader(lines[start:]):
        b, e = r["Begin Date"], r["End Date"]
        out.append({"name": r["Name"].strip(), "kind": NOAA_KIND.get(r["Disaster"], "storm"),
                    "from": f"{b[:4]}-{b[4:6]}-{b[6:8]}", "to": f"{e[:4]}-{e[4:6]}-{e[6:8]}",
                    "cost": round(float(r["CPI-Adjusted Cost"]) * 1e6), "deaths": int(float(r["Deaths"] or 0))})
    return out


_live: dict = {"at": 0.0, "events": []}
_live_lock = threading.Lock()


def _gdacs_live() -> list[dict]:
    """Alerts newer than the built file. Refreshed in the background every 6 hours, so a
    slow GDACS never holds up the page."""
    with _live_lock:
        stale = time.time() - _live["at"] > 6 * 3600
        if stale and not _live.get("busy"):
            _live["busy"] = True
            threading.Thread(target=_refresh_live, daemon=True).start()
        return _live["events"]


def _refresh_live() -> None:
    since = _gdacs_built().get("built") or "2026-01-01"
    start = (dt.date.fromisoformat(since) - dt.timedelta(days=10)).isoformat()
    out: list[dict] = []
    try:
        for page in range(1, 6):
            r = requests.get(GDACS_LIST, params={"eventlist": "EQ;TC;FL;VO;DR;WF", "alertlevel": "orange;red",
                                                 "fromdate": start, "todate": dt.date.today().isoformat(),
                                                 "pagenumber": page}, headers=UA, timeout=30)
            if r.status_code != 200 or not r.text.strip():
                break
            feats = r.json().get("features") or []
            out += [_gdacs_row(f) for f in feats]
            if len(feats) < 100:
                break
    except (requests.RequestException, ValueError) as e:
        log.warning("GDACS live list failed: %s", e)
    with _live_lock:
        if out or not _live["events"]:
            _live["events"] = out
        _live.update(at=time.time(), busy=False)


def _gdacs_row(f: dict) -> dict:
    p = f["properties"]
    lon, lat = (f.get("geometry") or {}).get("coordinates") or [None, None]
    return {"id": f"{p['eventtype']}{p['eventid']}", "type": p["eventtype"], "eventid": p["eventid"],
            "episode": p.get("episodeid"), "name": (p.get("name") or "").strip(),
            "eventname": (p.get("eventname") or "").strip(), "from": (p.get("fromdate") or "")[:10],
            "to": (p.get("todate") or "")[:10], "alert": (p.get("alertlevel") or "").lower(),
            "severity": ((p.get("severitydata") or {}).get("severitytext") or "").strip(),
            "lon": lon, "lat": lat, "glide": p.get("glide") or "",
            "iso3": sorted({c.get("iso3") for c in (p.get("affectedcountries") or []) if c.get("iso3")}
                           | ({p["iso3"]} if p.get("iso3") else set()))}


def _gdacs_all() -> dict[str, dict]:
    out = {e["id"]: e for e in _gdacs_built()["events"]}
    for e in _gdacs_live():
        out[e["id"]] = e
    return out


# ---------------------------------------------------------------- wording
def _storm_word(iso3: str, lon: float | None) -> str:
    if iso3 in ("USA", "MEX", "CUB", "JAM", "HTI", "DOM", "PRI", "BHS", "HND", "NIC", "BLZ", "GTM", "CAN") or (
            lon is not None and lon < -30):
        return "Hurricane"
    if lon is not None and 95 <= lon <= 180:
        return "Typhoon"
    return "Cyclone"


def _plain_name(e: dict, iso3: str) -> str:
    t = e["type"]
    if t == "TC":
        nm = re.sub(r"-\d+$", "", e.get("eventname") or "").title()
        return f"{_storm_word(iso3, e.get('lon'))} {nm}".strip()
    if t == "EQ":
        m = re.search(r"Magnitude\s*([\d.]+)", e.get("severity") or "")
        return f"Magnitude {float(m.group(1)):.1f} earthquake" if m else "Earthquake"
    if t == "VO":
        nm = re.sub(r"^Eruption\s*", "", e.get("name") or "").strip()
        return f"{nm} volcano erupts" if nm else "Volcano erupts"
    if t == "FL":
        return "Flood"
    if t == "DR":
        return "Drought"
    if t == "WF":
        return "Wildfire"
    return e.get("name") or "Disaster"


def _severity_plain(e: dict) -> str:
    s = e.get("severity") or ""
    if e["type"] == "TC":
        m = re.search(r"maximum wind speed of (\d+) km/h", s)
        if m:
            mph = round(int(m.group(1)) * 0.621371)
            return f"Top winds about {mph} mph"
    if e["type"] == "EQ":
        m = re.search(r"Depth:\s*([\d.]+)\s*km", s)
        if m:
            return f"{float(m.group(1)):.0f} km deep"
    return ""


ALERT_WORDS = {"red": "Red alert: expected to hit many people hard",
               "orange": "Orange alert: expected to hit people moderately"}


# ---------------------------------------------------------------- countries and events
def countries() -> list[dict]:
    names = _losses()["names"]
    return sorted(({"iso3": k, "name": v} for k, v in names.items()), key=lambda c: c["name"])


def _match_noaa(noaa_tc: list[dict], e: dict) -> dict | None:
    nm = re.sub(r"-\d+$", "", e.get("eventname") or "").lower()
    if not nm:
        return None
    for n in noaa_tc:
        if n["from"][:4] == e["from"][:4] and re.search(rf"\b{re.escape(nm)}\b", n["name"].lower()):
            return n
    return None


def country(iso3: str) -> dict:
    iso3 = (iso3 or "").upper()
    L = _losses()
    if iso3 not in L["names"]:
        raise KeyError(iso3)
    events: list[dict] = []
    noaa = _noaa() if iso3 == "USA" else []
    noaa_tc = [n for n in noaa if n["kind"] == "cyclone"]
    used: set[str] = set()
    for e in _gdacs_all().values():
        where = iso3 if iso3 in e["iso3"] else None
        if iso3 == "USA" and not where:
            where = next((t for t in US_TERRITORIES if t in e["iso3"]), None)
        if not where:
            continue
        kind = GDACS_KIND.get(e["type"], "storm")
        row = {"id": e["id"], "kind": kind, "name": _plain_name(e, iso3), "from": e["from"], "to": e["to"] or e["from"],
               "alert": e["alert"], "alert_text": ALERT_WORDS.get(e["alert"], ""), "detail": _severity_plain(e),
               "lat": e["lat"], "lon": e["lon"], "source": "GDACS", "cost": None, "deaths": None,
               "shared": len(e["iso3"]) > 1, "where": where}
        n = _match_noaa(noaa_tc, e) if noaa_tc else None
        if n:
            used.add(n["name"])
            row.update(name=re.sub(r"\s*\(.*\)$", "", n["name"]), cost=n["cost"], deaths=n["deaths"],
                       source="GDACS + NOAA")
        row["measurable"] = kind in MEASURABLE and row["from"] >= LIGHTS_START.isoformat() and row["lat"] is not None
        if row["measurable"]:
            got = _cached(e["id"], where)
            if got:
                row["recovery"] = {k: got.get(k) for k in ("status", "days_back", "worst", "watched_days", "why", "rough", "final")}
        events.append(row)
    for i, n in enumerate(noaa):
        if n["name"] in used:
            continue
        events.append({"id": f"NOAA{i}", "kind": n["kind"], "name": re.sub(r"\s*\(.*\)$", "", n["name"]),
                       "from": n["from"], "to": n["to"], "alert": "", "alert_text": "", "detail": "",
                       "lat": None, "lon": None, "source": "NOAA", "cost": n["cost"], "deaths": n["deaths"],
                       "shared": False, "measurable": False, "where": iso3})
    events.sort(key=lambda r: r["from"])

    years = []
    for y, cell in sorted(L["countries"].get(iso3, {}).items(), key=lambda kv: int(kv[0])):
        years.append({"year": int(y), "damages": cell.get("damages", {}), "deaths": cell.get("deaths", {})})
    return {"iso3": iso3, "name": L["names"][iso3], "events": events, "years": years,
            "sources": {
                "events": "GDACS orange and red alerts since 2000" + (
                    "; NOAA billion-dollar disasters 1980-2024" if iso3 == "USA" else ""),
                "losses": L["source"], "losses_unit": "US dollars of 2025 (adjusted for inflation)",
                "recovery": "NASA Black Marble night lights (VIIRS, since 2012), via NASA GIBS",
                "built": _gdacs_built().get("built"),
            }}


# ---------------------------------------------------------------- night lights
@lru_cache(maxsize=1)
def _lut() -> np.ndarray:
    """GIBS colors the radiance in 180 grey steps; turn grey back into radiance (step middle)."""
    try:
        x = requests.get("https://gibs.earthdata.nasa.gov/colormaps/v1.3/VIIRS_DayNightBand_At_Sensor_Radiance.xml",
                         headers=UA, timeout=30).text
        steps = re.findall(r'rgb="(\d+),\d+,\d+"[^>]*value="\[([-\d.]+),([-\d.]+)\)', x)
    except requests.RequestException:
        steps = []
    lut = np.full(256, np.nan)
    for g, lo, hi in steps:
        lo, hi = float(lo), float(hi)
        if lo < 0:
            continue
        lut[int(g)] = lo if hi > 1000 else (lo + hi) / 2
    if np.isnan(lut).all():
        raise RuntimeError("could not read the night-lights color scale from NASA")
    return lut


_gibs_gate = threading.Semaphore(int(os.environ.get("LANDFALL_GIBS_PARALLEL", "6")))


def _lights(day: dt.date, bbox: tuple[float, float, float, float], size: tuple[int, int]) -> np.ndarray | None:
    from PIL import Image

    s, w, n, e = bbox
    params = {"SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": LIGHTS_LAYER, "CRS": "EPSG:4326",
              "BBOX": f"{s},{w},{n},{e}", "WIDTH": size[0], "HEIGHT": size[1], "FORMAT": "image/png",
              "TIME": day.isoformat()}
    for attempt in range(3):
        try:
            with _gibs_gate:
                r = requests.get(GIBS, params=params, headers=UA, timeout=60)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                break
        except requests.RequestException:
            pass
        time.sleep(1 + attempt)
    else:
        return None
    a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"))
    v = _lut()[a[..., 0]]
    v[a[..., 3] == 0] = np.nan
    if np.isnan(v).mean() > 0.5:  # a day with no pass
        return None
    return v


def _median(days: list[dt.date], bbox, size) -> np.ndarray | None:
    with ThreadPoolExecutor(3) as ex:
        got = [g for g in ex.map(lambda d: _lights(d, bbox, size), days) if g is not None]
    if not got:
        return None
    return np.nanmedian(np.stack(got), axis=0) if len(got) > 1 else got[0]


def _region(ev: dict) -> tuple[list[list[list[float]]], str]:
    """Outlines (lon, lat rings) of where the event hit hardest, and how we picked them."""
    t = ev["type"]
    try:
        r = requests.get(GDACS_GEO, params={"eventtype": t, "eventid": ev["eventid"], "episodeid": ev["episode"]},
                         headers=UA, timeout=60)
        feats = r.json().get("features") or [] if r.status_code == 200 else []
    except (requests.RequestException, ValueError):
        feats = []

    def rings(classes) -> list:
        out = []
        for f in feats:
            if f["properties"].get("Class") in classes:
                g = f["geometry"]
                polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []
                out += [p[0] for p in polys if p]
        return out

    if t == "TC":
        for cls, why in (("Poly_Red", "where GDACS put the strongest winds (red zone)"),
                         ("Poly_Orange", "where GDACS put strong winds (orange zone)")):
            got = rings({cls})
            if got:
                return got, why
    if t == "EQ":
        for lvl, why in ((8, "where shaking was severe (USGS intensity VIII or more)"),
                         (7, "where shaking was very strong (USGS intensity VII or more)"),
                         (6, "where shaking was strong (USGS intensity VI or more)")):
            got = []
            for f in feats:
                p = f["properties"]
                if p.get("Class", "").startswith("Poly_SMPInt") and (p.get("intensity") or 0) >= lvl:
                    g = f["geometry"]
                    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
                    got += [pp[0] for pp in polys if pp]
            if got:
                return got, why
    # a circle around the reported spot
    km = 40
    lat, lon = ev["lat"], ev["lon"]
    k = math.cos(math.radians(lat))
    ring = [[lon + km / 111.32 / k * math.cos(a), lat + km / 111.32 * math.sin(a)]
            for a in np.linspace(0, 2 * math.pi, 48)]
    return [ring], f"within {km} km of where GDACS placed it"


def _mask(rings, bbox, size) -> np.ndarray:
    from PIL import Image, ImageDraw

    s, w, n, e = bbox
    W, H = size
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    for ring in rings:
        pts = [((x - w) / (e - w) * W, (n - y) / (n - s) * H) for x, y in ring]
        if len(pts) >= 3:
            d.polygon(pts, fill=1)
    return np.asarray(img).astype(bool)


@lru_cache(maxsize=1)
def _countries() -> dict:
    with gzip.open(HERE / "countries.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def _extent(rings) -> tuple[float, float, float, float]:
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    return min(ys), min(xs), max(ys), max(xs)


def countries_hit(ev: dict) -> list[str]:
    """Countries whose land the event's hardest-hit zone covers (for GDACS alerts that list none)."""
    zone, _ = _region(ev)
    s, w, n, e = _extent(zone)
    bbox, size = (s, w, n, e), (200, 200)
    inside = _mask(zone, bbox, size)
    out = []
    for iso, rings in _countries().items():
        near = [r for r in rings if (lambda b: b[0] <= n and b[2] >= s and b[1] <= e and b[3] >= w)(_extent([r]))]
        if near and (inside & _mask(near, bbox, size)).any():
            out.append(iso)
    return sorted(out)


def _frame(zone, iso3: str):
    """The box to fetch, its size in pixels, and the country rings that touch the zone."""
    s, w, n, e = _extent(zone)
    land = []
    for ring in _countries().get(iso3, []):
        rs, rw, rn, re_ = _extent([ring])
        if rs <= n and rn >= s and rw <= e and re_ >= w:
            land.append(ring)
    if not land:
        return None
    ls, lw, ln, le = _extent(land)
    s, w, n, e = max(s, ls), max(w, lw), min(n, ln), min(e, le)
    if s >= n or w >= e:
        return None
    # keep a request sane for continent-sized zones: at most 15 degrees, around the middle
    cy, cx = (s + n) / 2, (w + e) / 2
    hh, hw = min((n - s) / 2, 7.5) + 0.02, min((e - w) / 2, 7.5) + 0.02
    s, n, w, e = cy - hh, cy + hh, cx - hw, cx + hw
    res = max(0.0042, max(n - s, e - w) / 700)  # 500 m pixels, coarser for big zones
    return (s, w, n, e), (max(8, round((e - w) / res)), max(8, round((n - s) / res))), land


def _safe(event_id: str, iso3: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", event_id)[:24] + "_" + re.sub(r"[^A-Z]", "", (iso3 or "").upper())[:3]


def _cached(event_id: str, iso3: str) -> dict | None:
    """A measurement made ahead of time (shipped) or earlier (cache), if still good."""
    for d in (HERE / "recovery", CACHE):
        p = d / f"{_safe(event_id, iso3)}.json"
        if p.exists():
            try:
                got = json.loads(p.read_text())
            except ValueError:
                continue
            if got.get("v") != METRIC_V:
                continue
            if got.get("final") or time.time() - p.stat().st_mtime < 7 * 86400:
                got["rough"] = got.get("lit_places") is not None and got["lit_places"] < ROUGH_LIT
                return got
    return None


def recovery(event_id: str, iso3: str) -> dict:
    iso3 = re.sub(r"[^A-Z]", "", (iso3 or "").upper())[:3]
    got = _cached(event_id, iso3)
    if got:
        return got
    CACHE.mkdir(parents=True, exist_ok=True)
    safe = _safe(event_id, iso3)
    ev = _gdacs_all().get(event_id)
    if not ev or iso3 not in ev["iso3"]:
        raise KeyError(event_id)
    out = _measure(ev, iso3)
    (CACHE / f"{safe}.json").write_text(json.dumps(out, separators=(",", ":")))
    return out


def first_back(series: list[dict], goal: float, stay: float, last_night: int) -> int | None:
    """First day after the worst night when the dark share is under the goal and still under
    the stay line at the next look. The next look must be a three-night one (after the
    single nights around the disaster): right after a storm, a cloudy night is filled in
    with an older clear one and can look normal when it isn't."""
    after = [p for p in series if p["day"] > 0]
    for a, b in zip(after, after[1:]):
        if b["day"] > last_night and a["dark"] <= goal and b["dark"] <= stay:
            return a["day"]
    return None


def _measure(ev: dict, iso3: str) -> dict:
    start = dt.date.fromisoformat(ev["from"])
    end = dt.date.fromisoformat(ev["to"] or ev["from"])
    today = dt.date.today() - dt.timedelta(days=5)
    base = {"v": METRIC_V, "id": ev["id"], "iso3": iso3, "from": ev["from"]}
    if GDACS_KIND.get(ev["type"]) not in MEASURABLE:
        return {**base, "status": "not_measured", "why": "Night lights don't show recovery from this kind of disaster.",
                "final": True}
    if start < LIGHTS_START:
        return {**base, "status": "not_measured", "why": "Before 2012, when the night-lights satellite started.",
                "final": True}
    rings, how = _region(ev)
    framed = _frame(rings, iso3)
    if not framed:
        return {**base, "status": "too_dark", "why": "The hardest-hit area GDACS mapped is outside this country's land.",
                "area": how, "final": True}
    bbox, size, land = framed
    inside = _mask(rings, bbox, size) & _mask(land, bbox, size)

    before_days = [start - dt.timedelta(days=d) for d in (40, 35, 30, 25, 20, 15, 10, 7)]
    with ThreadPoolExecutor(4) as ex:
        singles = [g for g in ex.map(lambda d: _lights(d, bbox, size), before_days) if g is not None]
    if len(singles) < 3:
        return {**base, "status": "no_data", "why": "NASA had no night-lights pictures from before this disaster."}
    before = np.nanmedian(np.stack(singles), axis=0)
    lit = inside & (before >= LIT)
    if lit.sum() < MIN_LIT:
        return {**base, "status": "too_dark", "why": "Too few lights here at night to measure (few people, or mostly sea).",
                "area": how, "final": True}
    ref = before[lit]

    def dark(img):
        if img is None:
            return None
        v = img[lit]
        ok = ~np.isnan(v)
        return round(float((v[ok] < HALF * ref[ok]).mean()), 3) if ok.sum() >= MIN_LIT else None

    normal = float(np.median([dark(g) for g in singles]))  # share dark on an ordinary night

    # the darkest night during and just after the event (single nights)
    window = [start + dt.timedelta(days=i) for i in range(0, min((end - start).days, 12) + 8)]
    window = [d for d in window if d <= today]
    with ThreadPoolExecutor(4) as ex:
        nights = list(zip(window, ex.map(lambda d: dark(_lights(d, bbox, size)), window)))
    nights = [(d, r) for d, r in nights if r is not None]
    if not nights:
        return {**base, "status": "no_data", "why": "NASA had no night-lights pictures from right after this disaster."}
    dark_day, worst = max(nights, key=lambda t: t[1])
    series = [{"day": (d - dark_day).days, "date": d.isoformat(), "dark": r} for d, r in nights]

    outage = worst - normal
    goal, stay = normal + BACK_SHARE * outage, normal + STAY_SHARE * outage
    if outage <= DIP_MARGIN:
        status, days_back = "barely", 0
    else:
        status, days_back = "not_back", None
        last_night = series[-1]["day"]
        days_back = None
        for k in AFTER_DAYS:
            if days_back is not None and k >= days_back + 60:
                break  # enough to show it stayed back
            if k <= last_night:
                continue
            d = dark_day + dt.timedelta(days=k)
            if d > today:
                break
            r = dark(_median([d, d + dt.timedelta(days=1), d + dt.timedelta(days=2)], bbox, size))
            if r is None:
                continue
            series.append({"day": k, "date": d.isoformat(), "dark": r})
            if days_back is None:
                days_back = first_back(series, goal, stay, last_night)
        if days_back is not None:
            status = "back"
    final = status in ("back", "barely") or (dark_day + dt.timedelta(days=730)) <= today
    s, w, n, e = bbox
    return {**base, "status": status, "days_back": days_back, "worst": worst, "normal": round(normal, 3),
            "goal": round(goal, 3),
            "darkest_date": dark_day.isoformat(), "watched_days": series[-1]["day"], "series": series, "area": how,
            "lit_places": int(lit.sum()), "rough": bool(lit.sum() < ROUGH_LIT), "box": [round(s, 3), round(w, 3), round(n, 3), round(e, 3)], "final": final}
