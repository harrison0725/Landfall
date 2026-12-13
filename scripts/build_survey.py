"""Build a street-survey area's parcel records (landfall/data/survey_<name>.json),
ahead of the photos, so they can be used the day the photos arrive.

Sources (all free, public, downloaded whole rather than page by page):
  - Alachua County Property Appraiser bulk CAMA data and public parcel outlines,
    the two files linked from https://www.acpafl.org ("Download CAMA Data", GIS).
    The appraiser's robots.txt allows everything; we fetch each file once.
    Owner names and mailing addresses are dropped on reading.
  - City of Gainesville building permits on dataGNV (Socrata, p798-x3nx,
    2011 to Feb 2023): re-roofs inside city limits, as a cross-check.
  - FEMA National Flood Hazard Layer (flood zone at each parcel).
  - National structure inventory points (where each parcel's buildings stand).

Run: python scripts/build_survey.py gainesville <cache folder>
Needs the research extras (pandas, pyogrio) for the shapefile.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import survey  # noqa: E402

CAMA = "https://s3.amazonaws.com/acpa.cama/ACPA_CAMAData.zip"
PARCELS = "https://s3.amazonaws.com/maps.acpafl.org/GIS/publicparcels.zip"
GNV_PERMITS = "https://data.cityofgainesville.org/resource/p798-x3nx.json"
UA = {"User-Agent": "Landfall research (building damage study; bulk files fetched once)"}
ROOF_TYPES = {"RR", "RRC"}  # the appraiser's re-roof permit types (RRC: commercial)


def download(url: str, dest: Path) -> Path:
    import requests

    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers=UA, stream=True, timeout=300) as r:
        r.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    return dest


def table(z: zipfile.ZipFile, name: str, keep: set[str] | None = None) -> list[dict]:
    """One tab-separated table from the CAMA zip. A comment with a tab in it
    spills into extra columns: glue them back onto the last column."""
    with z.open(name) as fh:
        rows = csv.reader(io.TextIOWrapper(fh, encoding="latin-1", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)
        head = next(rows)
        out = []
        for r in rows:
            if len(r) > len(head):
                r = r[: len(head) - 1] + [" ".join(r[len(head) - 1:])]
            rec = dict(zip(head, (v.strip() for v in r)))
            if keep is None or rec.get("Parcel") in keep:
                out.append(rec)
        return out


def parcels_in(shp_zip: Path, box) -> list[dict]:
    with zipfile.ZipFile(shp_zip) as z:
        folder = shp_zip.with_suffix("")
        if not (folder / "PublicParcels.shp").exists():
            z.extractall(folder)
    import geopandas as gpd

    g = gpd.read_file(folder / "PublicParcels.shp", columns=["Name", "FULLADDR", "INC_MUNI"], engine="pyogrio").to_crs(4326)
    g = g[g.geometry.notna() & ~g.geometry.is_empty]
    pt = g.geometry.representative_point()
    w, s, e, n = box
    g = g[(pt.x >= w) & (pt.x <= e) & (pt.y >= s) & (pt.y <= n)]
    out = []
    for name, addr, muni, geom in zip(g["Name"], g["FULLADDR"], g["INC_MUNI"], g.geometry):
        geom = geom.simplify(0.00001)
        poly = max(getattr(geom, "geoms", [geom]), key=lambda p: p.area)
        ring = [[round(x, 6), round(y, 6)] for x, y, *_ in poly.exterior.coords][:-1]
        p = geom.representative_point()
        txt = lambda v: v.strip() if isinstance(v, str) and v.strip() else None  # noqa: E731
        out.append({"id": name, "addr": txt(addr), "city": (txt(muni) or "").title() or None,
                    "pt": [round(p.x, 6), round(p.y, 6)], "ring": ring})
    return out


def num(v: str | None):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else f


def cama(cama_zip: Path, ids: set[str]) -> tuple[dict, dict]:
    """Per parcel: land use and the main building's record (the improvement
    with the most heated area), and every permit the appraiser keeps."""
    z = zipfile.ZipFile(cama_zip)
    prop = {r["Parcel"]: r for r in table(z, "Property.txt", ids)}
    imps = defaultdict(list)
    for r in table(z, "Improvements.txt", ids):
        if r["Imprv_Type"] in ("SOHM", "NSOHM"):
            continue  # "save our homes" bookkeeping lines, not buildings
        imps[r["Parcel"]].append(r)
    attrs = defaultdict(dict)
    for r in table(z, "ImprvAttributes.txt", ids):
        attrs[r["Imprv_ID"]].setdefault(r["Imprv_Attribute"], r["Imprv_Attr_Desc"])
    permits = defaultdict(list)
    for r in table(z, "Permits.txt", ids):
        permits[r["Parcel"]].append(r)
    out = {}
    for pid in ids:
        p = prop.get(pid) or {}
        bl = sorted(imps.get(pid, []), key=lambda r: -(num(r["Heated_SquareFeet"]) or 0))
        main = bl[0] if bl else {}
        a = attrs.get(main.get("Imprv_ID"), {})
        yb, eyb = num(main.get("Actual_YrBlt")), num(main.get("Effective_YrBlt"))
        out[pid] = {
            "use": (p.get("Prop_Use_Desc") or "").title() or None, "use_code": p.get("Prop_Use_Code") or None,
            "yb": yb if yb and 1800 < yb <= date.today().year + 1 else None,
            "eyb": eyb if eyb and 1800 < eyb <= date.today().year + 1 else None,
            "sqft": num(main.get("Heated_SquareFeet")) or None, "stories": num(main.get("Stories")) or None,
            "buildings": sum(1 for r in bl if (num(r["Heated_SquareFeet"]) or 0) > 0) or None,
            "walls": a.get("Exterior Wall"), "frame": a.get("Frame"), "roof_type": a.get("Roof Type"), "roofing": a.get("Roofing"),
            "units": num(a.get("Num Res Units")) or None,
        }
    return out, permits


def roof_permits(rows: list[dict]) -> list[list]:
    """[issue date, source, what it says], re-roofs only, oldest first."""
    out = []
    for r in rows:
        text = f"{r.get('Permit_Desc', '')} {r.get('Permit_Comment', '')}".upper()
        if r["Permit_Type"] in ROOF_TYPES or "ROOF" in text and "REPAIR" not in text or "REROOF" in text.replace("-", ""):
            out.append([r["Permit_Issue_Date"][:10], "county", (r.get("Permit_Comment") or r.get("Permit_Desc") or "")[:60]])
    return sorted(out)


def city_reroofs(ids: list[str]) -> dict[str, list[list]]:
    import requests

    out = defaultdict(list)
    for k in range(0, len(ids), 150):
        chunk = ids[k:k + 150]
        where = "subtype in('Re-Roof','Roof Over') AND parcel in(" + ",".join(f"'{i}'" for i in chunk) + ")"
        r = requests.get(GNV_PERMITS, params={"$where": where, "$limit": 50000, "$select": "parcel,permit,issue,subtype"}, headers=UA, timeout=120)
        r.raise_for_status()
        for row in r.json():
            if row.get("issue"):
                out[row["parcel"]].append([row["issue"][:10], "city", f"{row['subtype']} {row['permit']}"])
        time.sleep(0.5)
    return out


def merge(county: list[list], city: list[list]) -> list[list]:
    """The city's re-roofs the county list doesn't already have (same job within 60 days)."""
    def day(s):
        return date.fromisoformat(s)

    out = list(county)
    for c in city:
        if not any(abs((day(c[0]) - day(k[0])).days) <= 60 for k in county):
            out.append(c)
    return sorted(out)


def flood_zones(parcels: list[dict], box) -> None:
    from shapely.geometry import Point

    from landfall import parcels as pc

    w, s, e, n = box
    rows = []
    for i in range(3):
        for j in range(3):
            sub = (w + (e - w) * i / 3, s + (n - s) * j / 3, w + (e - w) * (i + 1) / 3, s + (n - s) * (j + 1) / 3)
            got = pc._box_query(pc.NFHL, sub, "FLD_ZONE,ZONE_SUBTY,STATIC_BFE")
            if got is None:
                raise SystemExit(f"flood map didn't answer for {sub}")
            rows += got
    for p in parcels:
        pt = Point(*p["pt"])
        z = next((a for g, a in rows if g.intersects(pt)), None)
        if z:
            sub = (z.get("ZONE_SUBTY") or "").strip()
            p["zone"] = z["FLD_ZONE"] + (" (0.2% annual chance)" if "0.2" in sub else "")
            bfe = z.get("STATIC_BFE")
            if bfe is not None and bfe > -9000:
                p["bfe"] = bfe


def nsi_points(parcels: list[dict], box) -> None:
    from landfall.structures import _inside, _query

    near = _query(box, timeout=120)
    for p in parcels:
        p["nsi"] = [[round(q["x"], 6), round(q["y"], 6)] for q in near if p["ring"] and _inside(q["x"], q["y"], p["ring"])]
        if not p["nsi"]:
            del p["nsi"]


def main(name: str, cache: Path) -> None:
    s = survey.SURVEYS[name]
    cama_zip = download(CAMA, cache / "ACPA_CAMAData.zip")
    parcel_zip = download(PARCELS, cache / "publicparcels.zip")
    parcels = parcels_in(parcel_zip, s["box"])
    ids = {p["id"] for p in parcels}
    recs, permits = cama(cama_zip, ids)
    city = city_reroofs(sorted(i for i in ids if i))
    for p in parcels:
        p.update({k: v for k, v in recs.get(p["id"], {}).items() if v is not None})
        rp = merge(roof_permits(permits.get(p["id"], [])), city.get(p["id"], []))
        if rp:
            p["roof_permits"] = rp
    flood_zones(parcels, s["box"])
    nsi_points(parcels, s["box"])
    with zipfile.ZipFile(cama_zip) as z:
        stamp = max(i.date_time for i in z.infolist() if i.filename.endswith(".txt"))
        all_dates = [r["Permit_Issue_Date"][:10] for r in table(z, "Permits.txt") if r["Permit_Issue_Date"][:4].isdigit()]
    built = [p for p in parcels if p.get("yb")]
    meta = {
        "name": name, "label": s["label"], "box": s["box"], "built_on": date.today().isoformat(),
        "cama_date": "%04d-%02d-%02d" % stamp[:3], "permits_since": min(all_dates),
        "sources": {"county": "Alachua County Property Appraiser, bulk CAMA data + public parcels", "city_permits": "City of Gainesville dataGNV p798-x3nx (2011 to Feb 2023)",
                    "flood": "FEMA National Flood Hazard Layer", "points": "USACE National Structure Inventory"},
        "counts": {"parcels": len(parcels), "with_building": len(built), "with_roof_permit": sum(1 for p in built if p.get("roof_permits")),
                   "city_only_permits": sum(1 for p in parcels for r in p.get("roof_permits", []) if r[1] == "city"),
                   "in_flood_zone_a": sum(1 for p in built if (p.get("zone") or "").startswith("A")),
                   "with_nsi_point": sum(1 for p in built if p.get("nsi"))},
    }
    out = ROOT / "landfall" / "data" / s["file"]
    out.write_text(json.dumps({"meta": meta, "parcels": parcels}, separators=(",", ":")))
    print(json.dumps(meta, indent=1))
    print("wrote", out, round(out.stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
