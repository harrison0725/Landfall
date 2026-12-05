"""Build the data behind the country disaster timeline (landfall/timeline.py).

Writes landfall/history/timeline/:

* gdacs_events.json.gz - every orange or red alert in GDACS (the UN/EU Global
  Disaster Alert and Coordination System) since 2000: cyclones, earthquakes,
  floods, volcanoes, droughts and wildfires, with the countries each touched.
  The app adds alerts newer than this file live.
* yearly_losses.json - per country and year, damages (constant 2025 US$) and
  deaths by disaster type, from EM-DAT (CRED / UCLouvain) as processed by Our
  World in Data. EM-DAT's event table needs an account, so the yearly totals
  are what can be shown openly.
* countries.json.gz - Natural Earth 1:50m country outlines (public domain), so
  night lights are only counted inside the chosen country.
* us_billion.csv - NOAA NCEI's U.S. billion-dollar disasters, 1980-2024 (cost
  per event, CPI-adjusted). NOAA stopped the list in May 2025; Climate Central
  carries it on, but its 2025+ numbers are not in this file.

Run: python scripts/build_timeline.py
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
import time
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "landfall" / "history" / "timeline"
GDACS = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
OWID = "https://api.ourworldindata.org/v1/indicators/{}.{}.json"
NOAA = "https://www.ncei.noaa.gov/access/billions/events-US-1980-2024.csv"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson"
UA = {"User-Agent": "landfall-research (timeline build)"}

# Our World in Data indicator ids (EM-DAT, 2026 release)
DAMAGES = {"all": 1353285, "drought": 1353288, "earthquake": 1353289, "extreme_temperature": 1353290,
           "storm": 1353291, "flood": 1353292, "landslide": 1353293, "volcano": 1353294, "wildfire": 1353295}
DEATHS = {"all": 1353318, "drought": 1353321, "earthquake": 1353322, "extreme_temperature": 1353323,
          "storm": 1353324, "flood": 1353325, "landslide": 1353326, "volcano": 1353327, "wildfire": 1353328}


def gdacs_year(year: int) -> list[dict]:
    out, page = [], 1
    end = min(dt.date(year, 12, 31), dt.date.today())
    while True:
        for attempt in range(4):
            try:
                r = requests.get(GDACS, params={"eventlist": "EQ;TC;FL;VO;DR;WF", "alertlevel": "orange;red",
                                                "fromdate": f"{year}-01-01", "todate": end.isoformat(),
                                                "pagenumber": page}, headers=UA, timeout=90)
                break
            except requests.RequestException:
                time.sleep(3 * (attempt + 1))
        else:
            raise RuntimeError(f"GDACS {year} page {page} failed")
        if r.status_code != 200 or not r.text.strip():
            break
        feats = r.json().get("features") or []
        for f in feats:
            p = f["properties"]
            lon, lat = (f.get("geometry") or {}).get("coordinates") or [None, None]
            out.append({
                "id": f"{p['eventtype']}{p['eventid']}", "type": p["eventtype"], "eventid": p["eventid"],
                "episode": p.get("episodeid"), "name": (p.get("name") or "").strip(),
                "eventname": (p.get("eventname") or "").strip(), "from": (p.get("fromdate") or "")[:10],
                "to": (p.get("todate") or "")[:10], "alert": (p.get("alertlevel") or "").lower(),
                "severity": ((p.get("severitydata") or {}).get("severitytext") or "").strip(),
                "lon": lon, "lat": lat, "glide": p.get("glide") or "",
                "iso3": sorted({c.get("iso3") for c in (p.get("affectedcountries") or []) if c.get("iso3")}
                               | ({p["iso3"]} if p.get("iso3") else set())),
            })
        if len(feats) < 100:
            break
        page += 1
    return out


def build_gdacs() -> None:
    seen: dict[str, dict] = {}
    for year in range(2000, dt.date.today().year + 1):
        got = gdacs_year(year)
        for e in got:
            seen.setdefault(e["id"], e)  # an event spanning New Year shows up twice
        print(year, len(got), file=sys.stderr)
    sys.path.insert(0, str(OUT.parents[2]))
    from landfall import timeline  # noqa: PLC0415

    for e in seen.values():
        if not e["iso3"] and e["lat"] is not None:
            e["iso3"] = timeline.countries_hit(e)  # GDACS listed no country: use the land under its zone
            e["iso3_from_zone"] = True
            print("no country listed:", e["name"], e["from"], "->", e["iso3"], file=sys.stderr)
    events = sorted(seen.values(), key=lambda e: e["from"])
    with gzip.open(OUT / "gdacs_events.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"built": dt.date.today().isoformat(), "events": events}, f, separators=(",", ":"))
    print("gdacs events", len(events), file=sys.stderr)


def owid(var: int) -> tuple[dict, dict]:
    meta = requests.get(OWID.format(var, "metadata"), headers=UA, timeout=60).json()
    data = requests.get(OWID.format(var, "data"), headers=UA, timeout=60).json()
    if meta.get("nonRedistributable"):
        raise RuntimeError(f"OWID {var} is marked non-redistributable")
    return meta, data


def build_losses() -> None:
    out: dict[str, dict] = {}
    names: dict[str, str] = {}
    for field, table in (("damages", DAMAGES), ("deaths", DEATHS)):
        for kind, var in table.items():
            meta, data = owid(var)
            ents = {e["id"]: e for e in meta["dimensions"]["entities"]["values"]}
            for v, y, eid in zip(data["values"], data["years"], data["entities"]):
                e = ents.get(eid)
                if not e or not e.get("code") or e["code"].startswith("OWID_"):
                    continue
                names[e["code"]] = e["name"]
                cell = out.setdefault(e["code"], {}).setdefault(str(y), {})
                cell.setdefault(field, {})[kind] = round(v) if v else 0
            print(field, kind, len(data["values"]), file=sys.stderr)
    (OUT / "yearly_losses.json").write_text(json.dumps(
        {"source": "EM-DAT, CRED / UCLouvain (2026), via Our World in Data", "updated": dt.date.today().isoformat(),
         "units": {"damages": "constant 2025 US$", "deaths": "people"}, "names": names, "countries": out},
        separators=(",", ":")))


def build_noaa() -> None:
    r = requests.get(NOAA, headers=UA, timeout=60)
    r.raise_for_status()
    (OUT / "us_billion.csv").write_text(r.text)


def build_countries() -> None:
    d = requests.get(NE, headers=UA, timeout=120).json()
    out: dict[str, list] = {}
    for f in d["features"]:
        p = f["properties"]
        iso = p["ADM0_A3"] if p["ISO_A3"] == "-99" else p["ISO_A3"]
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        out.setdefault(iso, []).extend([[[round(x, 3), round(y, 3)] for x, y in pl[0]] for pl in polys])
    with gzip.open(OUT / "countries.json.gz", "wt", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    which = set(sys.argv[1:]) or {"gdacs", "losses", "noaa", "countries"}
    if "countries" in which:
        build_countries()
    if "noaa" in which:
        build_noaa()
    if "losses" in which:
        build_losses()
    if "gdacs" in which:
        build_gdacs()
