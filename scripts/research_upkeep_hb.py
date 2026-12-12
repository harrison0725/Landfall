"""Upkeep from pre-storm street photos in a second town: Horseshoe Beach.

The Cedar Key upkeep check (eval/vacancy_check.md, scripts/vacancy/) used
Mapillary panoramas from Aug 29, 2023. The same camera team drove Horseshoe
Beach that evening (Aug 29, 2023, 8 PM Eastern, hours before Hurricane Idalia
made landfall nearby), and scripts/research_street_facts.py already cut a view
toward each building from them. This asks the AI the same upkeep questions as
in Cedar Key (the prompt from scripts/vacancy/4_ai_condition.py, unchanged)
and writes eval/field/horseshoe_beach_condition_2023.csv, in the same columns
as cedar_key_condition_2023.csv.

Run: python scripts/research_upkeep_hb.py <scratch folder of research_street_facts.py>
"""

from __future__ import annotations

import base64
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import agent  # noqa: E402

SRC = (ROOT / "scripts" / "vacancy" / "4_ai_condition.py").read_text()
PROMPT = re.search(r'PROMPT="""(.*?)"""', SRC, re.S).group(1)
OUT = ROOT / "eval" / "field" / "horseshoe_beach_condition_2023.csv"


def main() -> None:
    S = Path(sys.argv[1])
    t = pd.read_csv(ROOT / "eval" / "research" / "buildings.csv", low_memory=False)
    hb = set(t[t["town"] == "Horseshoe Beach"]["id"])
    photos = {k: v for k, v in json.loads((S / "photos.json").read_text()).items() if k in hb and v}
    cache_p = S / "upkeep_hb.json"
    done = json.loads(cache_p.read_text()) if cache_p.exists() else {}

    def one(item):
        bid, ps = item
        parts = [{"type": "text", "text": PROMPT}]
        for i, p in enumerate(ps, 1):
            parts.append({"type": "text", "text": f"Photo {i}: taken {p['captured'][:10]}, {p['distance_m']:.0f} m away."})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode((S / "pre" / p["file"]).read_bytes()).decode()}})
        err = ""
        for _ in range(3):
            try:
                txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=3000)
                return bid, json.loads(txt[txt.find("{"):txt.rfind("}") + 1]) | {"model": model, "photo_ids": " ".join(p["image_id"] for p in ps),
                                                                                    "photo_date": ps[0]["captured"][:10]}
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return bid, {"error": err}

    todo = [(k, v) for k, v in photos.items() if k not in done or "error" in done[k]]
    print("buildings with photos", len(photos), "to read", len(todo), flush=True)
    with ThreadPoolExecutor(6) as ex:
        for n, (bid, r) in enumerate(ex.map(one, todo), 1):
            done[bid] = r
            if n % 25 == 0:
                cache_p.write_text(json.dumps(done))
                print(n, flush=True)
    cache_p.write_text(json.dumps(done))
    rows = []
    for bid, r in done.items():
        if "error" in r:
            continue
        rows.append({"FID": int(bid[1:]), "photo_ids": r.get("photo_ids"), "photo_date": r.get("photo_date"), "visible": bool(r.get("visible")),
                     **{k: int(r.get(k) or 0) for k in ("overgrowth", "openings", "roof", "walls", "structure", "debris")},
                     "condition": r.get("condition"), "looks_vacant": r.get("looks_vacant"),
                     "lived_in_signs": "; ".join(r.get("lived_in_signs") or []), "evidence": r.get("evidence")})
    pd.DataFrame(rows).sort_values("FID").to_csv(OUT, index=False)
    print("wrote", OUT, len(rows))


if __name__ == "__main__":
    main()
