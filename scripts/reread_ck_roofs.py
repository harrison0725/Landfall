"""Read roof shape and covering for Cedar Key's shipped upkeep reads (goal 5, Dec 14-20 2026).

Cedar Key's upkeep reads (landfall/history/upkeep_cedar_key.json) come from the Aug 29, 2023
study, before the upkeep read also read the roof (Dec 12, step 7). So Cedar Key cards showed
no Roof row, and its roofs didn't feed the hurricane odds. This goes back to the same photo
each read used and asks only the roof part of the upkeep prompt (word for word), then adds
roof_shape and roof_cover to the read. The upkeep scores themselves are left as they are: they
are the study's.

Run: python scripts/reread_ck_roofs.py
"""

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import street, upkeep  # noqa: E402
from landfall.agent import muse_chat  # noqa: E402

ROOF = re.search(r'(Also read its roof\..*?"other", or null\.)', upkeep.PROMPT, re.S).group(1)
PROMPT = ("You look at a street photo of one building. Judge only the building closest to the middle of the photo. " + ROOF +
          '\n\nAnswer only with JSON: {"roof_shape": "hip" | "gable" | "hip and gable" | "complex" | "flat" | null, '
          '"roof_cover": "asphalt shingles" | "metal" | "tile" | "other" | null}')


def photo(key: str, image_id: str, tok: str) -> dict | None:
    """The photo as upkeep._photos would describe it, looking from where it was taken toward the building."""
    row = street._get(image_id, {"fields": "id,computed_geometry,geometry,computed_compass_angle,compass_angle,captured_at,is_pano,"
                                           "thumb_1024_url,thumb_2048_url"}, tok)
    sh = street._shot(row)
    if not sh:
        return None
    lon, lat = map(float, key.split(","))
    dist, bearing = street._offset(sh.lon, sh.lat, lon, lat)
    return {"image_id": sh.image_id, "captured": sh.captured, "distance_m": round(dist, 1), "bearing": round(bearing),
            "heading": round(sh.heading), "is_pano": sh.is_pano, "url": sh.url}


def main() -> None:
    tok = street.token()
    seed = json.loads(upkeep.SEED.read_text())
    todo = [(k, v) for k, v in seed.items() if v.get("photo_id") and v.get("visible") and "roof_shape" not in v]
    print("to read", len(todo), "of", len(seed), flush=True)

    def one(item):
        key, v = item
        try:
            p = photo(key, v["photo_id"], tok)
            url = p and upkeep._image(p)
            if not url:
                return key, None
            parts = [{"type": "text", "text": PROMPT}, {"type": "text", "text": f"Photo: taken {p['captured']}, {p['distance_m']:.0f} m away."},
                     {"type": "image_url", "image_url": {"url": url}}]
            for _ in range(3):
                try:
                    text, _model = muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=1500)
                    out = json.loads(text[text.find("{"): text.rfind("}") + 1])
                    return key, {"roof_shape": out.get("roof_shape"), "roof_cover": out.get("roof_cover")}
                except Exception:  # noqa: BLE001
                    continue
        except Exception as e:  # noqa: BLE001
            print("failed", key, str(e)[:100], flush=True)
        return key, None

    with ThreadPoolExecutor(10) as ex:
        got = dict(ex.map(one, todo))
    n = 0
    for k, r in got.items():
        if r:
            seed[k].update(r)
            n += 1
    upkeep.SEED.write_text(json.dumps(seed))
    shapes = [v.get("roof_shape") for v in seed.values() if "roof_shape" in v]
    covers = [v.get("roof_cover") for v in seed.values() if "roof_cover" in v]
    print("read", n, "shapes", {s: shapes.count(s) for s in set(shapes)}, "covers", {c: covers.count(c) for c in set(covers)})


if __name__ == "__main__":
    main()
