"""Bring a street survey's photos in: match buildings to photos, crop, read.

  python scripts/ingest_panos.py <survey> <photo table> <photo folder> <work folder> [stage] [options]

<survey> is a survey area in landfall/survey.py (gainesville), whose parcels
are the buildings to match; or "csv:<file>" for any list of buildings with
columns id, lon, lat (and addr if known).

Stages (each saves to the work folder, so a rerun picks up where it stopped):
  match  for each building, its best one or two photos within 30 m (match.json)
  crop   cut the view toward the building out of each panorama (crops/<id>_<n>.jpg)
  check  a contact sheet of 12 crops with their addresses (check.jpg): look at it
         once on delivery day to see the heading convention is right
  read   the AI's read of each building (reads.json; needs META_API_KEY or BASETEN_API_KEY)
  write  landfall/data/survey_<name>_street.json (only for a survey area), and
         reads.csv in the work folder with the county record beside each read
  all    match, crop, check, read, write

Options: --heading-offset DEG (added to every heading), --radius M (default 30), --offset DEG (plain photos, default 35),
--limit N (first N buildings, for a trial), --workers N (default 8).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import panos, survey  # noqa: E402


def targets(spec: str) -> tuple[list[dict], str | None]:
    if spec.startswith("csv:"):
        with open(spec[4:], newline="") as fh:
            rows = list(csv.DictReader(fh))
        return [{"id": r["id"], "lon": float(r["lon"]), "lat": float(r["lat"]), "addr": r.get("addr")} for r in rows], None
    return survey.targets(spec), spec


def stage_match(a, W: Path, tg: list[dict]) -> None:
    photos = panos.read_table(Path(a.table), a.heading_offset)
    m = panos.match(photos, tg, radius_m=a.radius, max_offset_deg=a.offset)
    (W / "match.json").write_text(json.dumps(m, indent=0))
    print(f"photos {len(photos)}; buildings {len(tg)}; matched {len(m)} ({len(m) / max(len(tg), 1):.0%})")


def stage_crop(a, W: Path, tg: list[dict]) -> None:
    from PIL import Image

    m = json.loads((W / "match.json").read_text())
    (W / "crops").mkdir(exist_ok=True)

    def one(item):
        bid, picks = item
        done = 0
        for k, p in enumerate(picks):
            f = W / "crops" / f"{bid}_{k}.jpg"
            if f.exists():
                done += 1
                continue
            src = Path(a.folder) / p["file"]
            try:
                with Image.open(src) as img:
                    panos.crop(img, p["heading"], p["bearing"], p["is_pano"]).save(f, "JPEG", quality=88)
                done += 1
            except (OSError, ValueError) as e:
                print("crop failed", bid, p["file"], str(e)[:100], flush=True)
        return done

    with ThreadPoolExecutor(a.workers) as ex:
        n = sum(ex.map(one, m.items()))
    print("crops", n)


def stage_check(a, W: Path, tg: list[dict]) -> None:
    from PIL import Image, ImageDraw

    m = json.loads((W / "match.json").read_text())
    addr = {t["id"]: t.get("addr") or t["id"] for t in tg}
    ids = [b for b in list(m)[:: max(1, len(m) // 12)] if (W / "crops" / f"{b}_0.jpg").exists()][:12]
    tile_w, tile_h = 420, 300
    sheet = Image.new("RGB", (tile_w * 4, (tile_h + 24) * 3), "white")
    d = ImageDraw.Draw(sheet)
    for k, bid in enumerate(ids):
        with Image.open(W / "crops" / f"{bid}_0.jpg") as im:
            im.thumbnail((tile_w, tile_h))
            x, y = (k % 4) * tile_w, (k // 4) * (tile_h + 24)
            sheet.paste(im, (x, y + 24))
        p = m[bid][0]
        d.text((x + 4, y + 4), f"{addr[bid]} | {p['distance_m']:.0f} m, bearing {p['bearing']}", fill="black")
    sheet.save(W / "check.jpg", quality=85)
    print("check sheet", W / "check.jpg", "with", len(ids), "crops: each should show the house at that address in the middle")


def stage_read(a, W: Path, tg: list[dict]) -> None:
    m = json.loads((W / "match.json").read_text())
    out_p = W / "reads.json"
    out = json.loads(out_p.read_text()) if out_p.exists() else {}
    todo = [(b, p) for b, p in m.items() if b not in out or "error" in out[b]]
    print("to read", len(todo), flush=True)

    def one(item):
        bid, picks = item
        files = [W / "crops" / f"{bid}_{k}.jpg" for k in range(len(picks))]
        have = [(f, p) for f, p in zip(files, picks) if f.exists()]
        if not have:
            return bid, {"error": "no crops"}
        return bid, panos.ask([f for f, _ in have], [p for _, p in have])

    with ThreadPoolExecutor(a.workers) as ex:
        for n, (bid, r) in enumerate(ex.map(one, todo), 1):
            out[bid] = r
            if n % 50 == 0:
                out_p.write_text(json.dumps(out))
                print("read", n, flush=True)
    out_p.write_text(json.dumps(out))
    print("reads", sum("error" not in v for v in out.values()), "errors", sum("error" in v for v in out.values()))


def stage_write(a, W: Path, tg: list[dict], name: str | None) -> None:
    m = json.loads((W / "match.json").read_text())
    reads = json.loads((W / "reads.json").read_text())
    tmap = {t["id"]: t for t in tg}
    parcels = {p["id"]: p for p in (survey.load(name) or {}).get("parcels", [])} if name else {}
    clean = {b: panos.clean(r, m[b]) for b, r in reads.items() if b in m}
    rows = []
    for b, c in clean.items():
        p = parcels.get(b, {})
        rows.append({"id": b, "addr": tmap.get(b, {}).get("addr"), **{k: v for k, v in c.items() if k != "photos"},
                     "number_matches": panos.number_matches(c, tmap.get(b, {}).get("addr")),
                     "county_walls": survey._desc(p.get("walls")), "county_structure": survey.structure(p.get("walls"), p.get("frame")),
                     "county_stories": p.get("stories"), "county_roofing": survey._desc(p.get("roofing")), "county_year": p.get("yb"),
                     "distance_m": m[b][0]["distance_m"]})
    if rows:
        with (W / "reads.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    seen = [r for r in rows if r["visible"]]
    print(f"reads {len(rows)}, building seen {len(seen)}")
    both = [r for r in seen if r["material"] and r["county_structure"]]
    if both:
        print(f"structure agrees with county: {sum(r['material'] == r['county_structure'] for r in both)}/{len(both)}")
    both = [r for r in seen if r["stories"] and r["county_stories"]]
    if both:
        print(f"stories agree with county: {sum(r['stories'] == r['county_stories'] for r in both)}/{len(both)}")
    nm = [r["number_matches"] for r in rows if r["number_matches"] is not None]
    if nm:
        print(f"house number read matches the parcel's address: {sum(nm)}/{len(nm)}")
    if name:
        out = ROOT / "landfall" / "data" / f"survey_{name}_street.json"
        out.write_text(json.dumps({"source": a.source, "buildings": clean}, separators=(",", ":")))
        print("wrote", out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("survey"), ap.add_argument("table"), ap.add_argument("folder"), ap.add_argument("work")
    ap.add_argument("stage", nargs="?", default="all")
    ap.add_argument("--heading-offset", type=float, default=0.0)
    ap.add_argument("--radius", type=float, default=30.0)
    ap.add_argument("--offset", type=float, default=35.0, help="deg a plain (not 360) photo may point away from the building")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--source", default="street survey photos", help="what the photos are, shown on the map")
    a = ap.parse_args()
    W = Path(a.work)
    W.mkdir(parents=True, exist_ok=True)
    tg, name = targets(a.survey)
    if a.limit:
        tg = tg[: a.limit]
    for st in ("match", "crop", "check", "read", "write"):
        if a.stage in (st, "all"):
            if st == "write":
                stage_write(a, W, tg, name)
            else:
                globals()[f"stage_{st}"](a, W, tg)


if __name__ == "__main__":
    main()
