"""AI reads of how each surveyed building was built, from street photos taken
BEFORE the storm. Writes eval/research/street_facts.csv.

Goal 1 of the December 2026 plan: the AI read walls 86% right in Cedar Key
where the national building database read 16%. Does feeding the predictions
the AI's reads instead of the database make them better? This script makes
the reads; scripts/research_eval.py (section "facts") scores the predictions
with and without them.

Only photos from before landfall are used, so that a destroyed house can
still be read and nothing about the damage leaks into the facts.

Stages (each saves to the scratch folder, so a rerun picks up where it stopped):
  photos  find Mapillary photos within 35 m of each building, taken in the
          five years before landfall, looking toward it; save the view
  read    ask the AI (Muse Spark) for walls, foundation, stories, first-floor
          height, roof shape and roof covering
  write   eval/research/street_facts.csv

Run: python scripts/research_street_facts.py <scratch folder> [photos|read|write|all]
Needs MAPILLARY_ACCESS_TOKEN and META_API_KEY (or BASETEN_API_KEY).
"""

from __future__ import annotations

import base64
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "eval" / "research"

LANDFALL = {"Helene 2024": date(2024, 9, 26), "Ian 2022": date(2022, 9, 28), "Michael 2018": date(2018, 10, 10),
            "Laura 2020": date(2020, 8, 27), "Irma 2017": date(2017, 9, 10), "Harvey 2017": date(2017, 8, 25)}
YEARS_BEFORE = 5
RADIUS_M = 35
TILE = 0.004

PROMPT = """You see street photos of one building, taken before a hurricane. Read how the building is built. Judge only the building closest to the middle of the photos. If no building is clearly visible, say so and leave the rest null.

Answer only with JSON:
{"visible": true or false,
 "material": "wood frame" | "masonry" | "concrete" | "steel" | "manufactured (mobile) home" | null,
 "foundation": "slab" | "crawlspace" | "piers" | "piles" | "solid wall" | "fill" | null,
 "stories": 1 | 2 | 3 | 4 | null,
 "first_floor_ft": number (height of the first living floor above the ground, in feet) or null,
 "roof_shape": "hip" | "gable" | "flat" | "complex" | null,
 "roof_cover": "shingle" | "metal" | "tile" | "other" | null,
 "sure": 0 to 1,
 "evidence": "one sentence"}

Notes:
- material is the walls' structure, not the siding: vinyl or wood siding on studs is "wood frame"; block or brick walls are "masonry"; poured walls or a concrete high-rise are "concrete". A house on wheels or a trailer is "manufactured (mobile) home".
- foundation: "slab" if the floor is at the ground; "crawlspace" if raised a little on a closed short wall; "piers" if on short open posts or blocks; "piles" if raised high on tall posts or pilings, often with parking under; "solid wall" if raised high on closed walls; "fill" if it sits on a built-up mound.
- stories counts living floors above the parking or open space under a raised house."""

FOUNDATIONS = {"slab", "crawlspace", "piers", "piles", "solid wall", "fill"}
MATERIALS = {"wood frame", "masonry", "concrete", "steel", "manufactured (mobile) home"}


def photos(S: Path) -> None:
    import requests
    from PIL import Image

    from landfall import street

    tok = street.token()
    assert tok, "MAPILLARY_ACCESS_TOKEN is not set"
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    (S / "pre").mkdir(parents=True, exist_ok=True)
    done_p = S / "photos.json"
    done = json.loads(done_p.read_text()) if done_p.exists() else {}
    for event, g in t.groupby("event"):
        if all(i in done for i in g["id"]):
            continue
        lf = LANDFALL[event]
        start, end = lf - timedelta(days=365 * YEARS_BEFORE), lf - timedelta(days=1)
        pad = 0.0005
        tiles = {(int((x + dx) // TILE), int((y + dy) // TILE)) for x, y in zip(g["lon"], g["lat"]) for dx in (-pad, pad) for dy in (-pad, pad)}

        def srch(tt):
            try:
                return street.search((tt[0] * TILE, tt[1] * TILE, (tt[0] + 1) * TILE, (tt[1] + 1) * TILE), start, end, tok)
            except Exception as e:  # noqa: BLE001
                print("search failed", tt, str(e)[:100], flush=True)
                return []

        with ThreadPoolExecutor(8) as ex:
            shots = [s for l in ex.map(srch, tiles) for s in l]
        print(event, "tiles", len(tiles), "photos", len(shots), flush=True)

        def one(r):
            picks = street.pick(shots, r.lon, r.lat, radius_m=RADIUS_M, per_building=2)
            kept = []
            for k, p in enumerate(picks):
                f = S / "pre" / f"{r.id}_{k}.jpg"
                try:
                    url = p["url"]
                    if p["is_pano"]:  # full-size panorama, so the cut-out toward the building is sharp
                        url = street._get(p["image_id"], {"fields": "thumb_original_url"}, tok).get("thumb_original_url") or url
                    img = Image.open(io.BytesIO(requests.get(url, timeout=90).content)).convert("RGB")
                    img = street.view_toward(img, p["heading"], p["bearing"], p["is_pano"], fov=70)
                    img.thumbnail((1280, 1280))
                    img.save(f, "JPEG", quality=85)
                    kept.append({k2: v for k2, v in p.items() if k2 != "url"} | {"file": f.name})
                except Exception as e:  # noqa: BLE001
                    print("photo failed", r.id, str(e)[:100], flush=True)
            return r.id, kept

        with ThreadPoolExecutor(8) as ex:
            done.update(dict(ex.map(one, g.itertuples())))
        done_p.write_text(json.dumps(done))
        print(event, "with photos", sum(bool(done.get(i)) for i in g["id"]), "of", len(g), flush=True)


def read(S: Path) -> None:
    from landfall import agent

    ph = json.loads((S / "photos.json").read_text())
    out_p = S / "reads.json"
    out = json.loads(out_p.read_text()) if out_p.exists() else {}
    todo = [(i, v) for i, v in ph.items() if v and (i not in out or "error" in out[i])]
    print("to read", len(todo), flush=True)

    def one(item):
        bid, pics = item
        parts = [{"type": "text", "text": PROMPT}]
        for k, p in enumerate(pics, 1):
            parts.append({"type": "text", "text": f"Photo {k}: taken {p['captured'][:10]}, {p['distance_m']:.0f} m from the building."})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode((S / "pre" / p["file"]).read_bytes()).decode()}})
        err = ""
        for _ in range(3):
            try:
                txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=3000)
                return bid, json.loads(txt[txt.find("{"): txt.rfind("}") + 1]) | {"model": model}
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return bid, {"error": err}

    with ThreadPoolExecutor(12) as ex:
        for n, (bid, r) in enumerate(ex.map(one, todo), 1):
            out[bid] = r
            if n % 100 == 0:
                out_p.write_text(json.dumps(out))
                print("read", n, flush=True)
    out_p.write_text(json.dumps(out))
    print("reads", sum("error" not in v for v in out.values()), "errors", sum("error" in v for v in out.values()))


def write(S: Path) -> None:
    ph = json.loads((S / "photos.json").read_text())
    reads = json.loads((S / "reads.json").read_text())
    rows = []
    for bid, pics in ph.items():
        if not pics:
            continue
        r = reads.get(bid) or {}
        ok = "error" not in r and r.get("visible")
        st = r.get("stories") if ok else None
        ff = r.get("first_floor_ft") if ok else None
        rows.append({"id": bid, "photos": len(pics), "photo_date": max(p["captured"] for p in pics), "image_ids": " ".join(p["image_id"] for p in pics),
                     "visible": bool(ok),
                     "ai_material": r.get("material") if ok and r.get("material") in MATERIALS else None,
                     "ai_foundation": r.get("foundation") if ok and r.get("foundation") in FOUNDATIONS else None,
                     "ai_stories": int(st) if isinstance(st, (int, float)) and 1 <= st <= 6 else None,
                     "ai_first_floor_ft": float(ff) if isinstance(ff, (int, float)) and -1 <= ff <= 30 else None,
                     "ai_roof_shape": r.get("roof_shape") if ok else None, "ai_roof_cover": r.get("roof_cover") if ok else None,
                     "ai_sure": r.get("sure") if ok else None, "evidence": r.get("evidence"), "model": r.get("model")})
    pd.DataFrame(rows).to_csv(OUT / "street_facts.csv", index=False)
    print("wrote", OUT / "street_facts.csv", len(rows), "buildings with photos,", sum(r["visible"] for r in rows), "read")


if __name__ == "__main__":
    S = Path(sys.argv[1])
    stage = sys.argv[2] if len(sys.argv) > 2 else "all"
    for name, fn in (("photos", photos), ("read", read), ("write", write)):
        if stage in (name, "all"):
            fn(S)
