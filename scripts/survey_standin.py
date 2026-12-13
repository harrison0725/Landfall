"""Make a stand-in for a street survey's delivery out of Mapillary photos: a
folder of photos and a per-photo table (file, time, lat, lon, heading,
is_pano) like the one the survey firm will send, so scripts/ingest_panos.py
can be tried end to end before the real photos come.

  python scripts/survey_standin.py <survey or csv:file> <out folder> [--start YYYY-MM-DD] [--end ...] [--panos-only] [--limit N]

Only the photos that would be picked for some building are downloaded
(the closest one or two per building), full size for panoramas.
Needs MAPILLARY_ACCESS_TOKEN. Mapillary imagery is CC BY-SA 4.0.
"""

from __future__ import annotations

import argparse
import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from ingest_panos import targets  # noqa: E402
from landfall import street  # noqa: E402


def main() -> None:
    import requests

    ap = argparse.ArgumentParser()
    ap.add_argument("survey"), ap.add_argument("out")
    ap.add_argument("--start", default="2014-01-01"), ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--panos-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--radius", type=float, default=30, help="m from the building")
    ap.add_argument("--offset", type=float, default=35, help="deg a plain photo may point away from the building")
    a = ap.parse_args()
    tok = street.token()
    assert tok, "MAPILLARY_ACCESS_TOKEN is not set"
    tg, _ = targets(a.survey)
    if a.limit:
        tg = tg[: a.limit]
    pad = 0.0005
    box = (min(t["lon"] for t in tg) - pad, min(t["lat"] for t in tg) - pad, max(t["lon"] for t in tg) + pad, max(t["lat"] for t in tg) + pad)
    shots = street.search(box, date.fromisoformat(a.start), date.fromisoformat(a.end), tok)
    if a.panos_only:
        shots = [s for s in shots if s.is_pano]
    print("photos in the box", len(shots), "panoramas", sum(s.is_pano for s in shots), flush=True)
    want = {}
    for t in tg:
        for p in street.pick(shots, t["lon"], t["lat"], radius_m=a.radius, max_offset_deg=a.offset, per_building=2):
            want[p["image_id"]] = p
    byid = {s.image_id: s for s in shots}
    out = Path(a.out)
    (out / "photos").mkdir(parents=True, exist_ok=True)

    def one(iid):
        s = byid[iid]
        f = out / "photos" / f"{iid}.jpg"
        if not f.exists():
            # ask for the address now: the search's signed links expire within the hour
            field = "thumb_original_url" if s.is_pano else "thumb_2048_url"
            try:
                url = street._get(iid, {"fields": field}, tok).get(field) or s.url
                r = requests.get(url, timeout=120)
                r.raise_for_status()
            except Exception as e:  # noqa: BLE001 - one photo missing doesn't stop the rest
                print("photo failed", iid, str(e)[:80], flush=True)
                return None
            f.write_bytes(r.content)
        return {"file": f.name, "time": s.captured, "lat": s.lat, "lon": s.lon, "heading": round(s.heading, 1), "is_pano": int(s.is_pano), "credit": f"Mapillary / {s.creator}"}

    with ThreadPoolExecutor(8) as ex:
        rows = [r for r in ex.map(one, want) if r]
    with (out / "photos.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("downloaded", len(rows), "photos for", len(tg), "buildings; table", out / "photos.csv")


if __name__ == "__main__":
    main()
