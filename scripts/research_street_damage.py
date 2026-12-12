"""Can the AI see damage below the roof in street photos?

Step 3 of the December 2026 plan. From the air, the AI found only 4 of 16
damaged buildings in the Cedar Key sample, because 58% of the town's damaged
buildings still had a whole roof: their damage was to walls, floors,
foundations, windows and doors. Street photos show those parts.

This asks the AI about each surveyed building in Cedar Key and Horseshoe
Beach (Helene, DesignSafe PRJ-6245) from Mapillary photos taken in the 120
days AFTER landfall, two ways, on the same photos:

* plain:     "grade the damage you see" (what the agent's street note asks
             for today, without the aerial photos);
* checklist: first answer item by item (siding or walls torn off or punched
             in, windows or doors broken or missing, the house shifted or
             off its foundation or pilings, stairs, porch or deck torn away,
             debris against the house, a waterline), each with where in
             the photo, and only then give a grade.

Each is scored against the survey's component ratings: damaged = DS2 or
worse on walls/floors, foundation or openings ("below the roof") or on any
component ("damaged", as in the rest of eval/research). Writes
eval/research/street_damage.csv and street_damage.json.

Run: python scripts/research_street_damage.py <scratch folder> [photos|read|score|all]
"""

from __future__ import annotations

import base64
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "eval" / "research"
LANDFALL = date(2024, 9, 26)
DAYS_AFTER = 120
RADIUS_M = 35
TILE = 0.004
FIELD = ROOT / "eval" / "field"

INTRO = ("You see street photos of one building, taken in the weeks after a hurricane (storm surge and wind). Judge only the building in the middle "
         "of the photos, at the distance given. If you can't see it clearly, say so. Water inside a building (a waterline, soaked furniture or "
         "drywall piled at the curb) is flooding, not damage: note it but don't count it as damage. Photos taken weeks later may show cleanup "
         "or repairs.\n\n")
GRADES = ('"none" (no damage), "affected" (cosmetic only: a few shingles, a screen, a gutter), "minor" (repairable damage: some siding or a window '
          'broken, part of a porch or deck, part of the roof covering), "major" (damage to the structure: walls broken open, the house shifted '
          'on or off its foundation, floors or pilings broken, large parts of the roof gone), "destroyed" (a total loss: collapsed, washed away, '
          'or only a slab or pilings left)')

PLAIN = INTRO + f"""Grade the damage to this building. Grades: {GRADES}.

Answer only with JSON: {{"visible": true or false, "grade": one of the grades, "sure": 0 to 1, "evidence": "one sentence"}}"""

CHECKLIST = INTRO + f"""First go through this checklist. For each item answer "yes", "no" or "can't see", and for "yes" say where in which photo.
1. "walls": siding, sheathing or wall panels torn off, missing or punched in; a wall broken open, leaning or gone
2. "openings": windows or doors broken, missing, blown in or newly boarded; garage door caved in
3. "foundation": the house shifted, tilted or off its foundation, pilings or piers; pilings leaning or broken; ground washed out under it
4. "attached": stairs, porch, deck, carport or ramp torn away or collapsed
5. "debris": wreckage from this building (lumber, siding, insulation) against it or around it
6. "roof": roof covering, edge or overhang missing or torn, as seen from the street
7. "water": a waterline or mud line on the walls, or soaked contents piled outside (flooding, not damage)
Then grade the damage to the building itself. Grades: {GRADES}. Any "yes" on 1 to 4 means at least "minor"; a wall broken open, the house off its foundation, or broken pilings means "major".

Answer only with JSON:
{{"visible": true or false,
 "walls": {{"answer": "yes" | "no" | "can't see", "where": "..."}},
 "openings": {{...}}, "foundation": {{...}}, "attached": {{...}}, "debris": {{...}}, "roof": {{...}}, "water": {{...}},
 "grade": one of the grades, "sure": 0 to 1, "evidence": "one sentence"}}"""

DAMAGED = {"minor", "major", "destroyed"}


def _survey() -> pd.DataFrame:
    """Every Helene survey building with its component ratings."""
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    t = t[t["event"].eq("Helene 2024")].copy()
    return t


def photos(S: Path) -> None:
    import requests
    from PIL import Image

    from landfall import street

    tok = street.token()
    t = _survey()
    (S / "post").mkdir(parents=True, exist_ok=True)
    start, end = LANDFALL + timedelta(days=1), LANDFALL + timedelta(days=DAYS_AFTER)
    pad = 0.0005
    tiles = {(int((x + dx) // TILE), int((y + dy) // TILE)) for x, y in zip(t["lon"], t["lat"]) for dx in (-pad, pad) for dy in (-pad, pad)}
    with ThreadPoolExecutor(8) as ex:
        shots = [s for l in ex.map(lambda tt: street.search((tt[0] * TILE, tt[1] * TILE, (tt[0] + 1) * TILE, (tt[1] + 1) * TILE), start, end, tok), tiles) for s in l]
    print("tiles", len(tiles), "photos", len(shots), flush=True)

    def one(r):
        picks = street.pick(shots, r.lon, r.lat, radius_m=RADIUS_M, per_building=2)
        kept = []
        for k, p in enumerate(picks):
            f = S / "post" / f"{r.id}_{k}.jpg"
            try:
                url = p["url"]
                if p["is_pano"]:
                    url = street._get(p["image_id"], {"fields": "thumb_original_url"}, tok).get("thumb_original_url") or url
                img = Image.open(io.BytesIO(requests.get(url, timeout=90).content)).convert("RGB")
                img = street.view_toward(img, p["heading"], p["bearing"], p["is_pano"], fov=70)
                img.thumbnail((1280, 1280))
                img.save(f, "JPEG", quality=85)
                kept.append({k2: v for k2, v in p.items() if k2 != "url"} | {"file": f.name})
            except Exception as e:  # noqa: BLE001
                print("photo failed", r.id, str(e)[:100], flush=True)
        return r.id, kept

    with ThreadPoolExecutor(10) as ex:
        out = dict(ex.map(one, t.itertuples()))
    (S / "post.json").write_text(json.dumps(out))
    for town, g in t.groupby("town"):
        print(town, "with photos", sum(bool(out.get(i)) for i in g["id"]), "of", len(g), flush=True)


def read(S: Path) -> None:
    from landfall import agent

    ph = json.loads((S / "post.json").read_text())
    out_p = S / "damage_reads.json"
    out = json.loads(out_p.read_text()) if out_p.exists() else {}
    todo = [(i, v, name) for i, v in ph.items() if v for name in ("plain", "checklist") if "error" in out.get(f"{name}|{i}", {"error": 1})]
    print("to read", len(todo), flush=True)

    def one(item):
        bid, pics, name = item
        parts = [{"type": "text", "text": PLAIN if name == "plain" else CHECKLIST}]
        for k, p in enumerate(pics, 1):
            parts.append({"type": "text", "text": f"Photo {k}: taken {p['captured'][:10]}, {p['distance_m']:.0f} m from the building."})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode((S / "post" / p["file"]).read_bytes()).decode()}})
        err = ""
        for _ in range(3):
            try:
                txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=4000)
                return f"{name}|{bid}", json.loads(txt[txt.find("{"): txt.rfind("}") + 1]) | {"model": model}
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return f"{name}|{bid}", {"error": err}

    with ThreadPoolExecutor(12) as ex:
        for n, (k, r) in enumerate(ex.map(one, todo), 1):
            out[k] = r
            if n % 100 == 0:
                out_p.write_text(json.dumps(out))
                print("read", n, flush=True)
    out_p.write_text(json.dumps(out))
    print("reads", sum("error" not in v for v in out.values()), "errors", sum("error" in v for v in out.values()))


def _wilson(k: int, n: int) -> list[float]:
    if not n:
        return [float("nan")] * 2
    p, z = k / n, 1.96
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / (1 + z * z / n)
    return [round(c - h, 3), round(c + h, 3)]


def score(S: Path) -> None:
    t = _survey()
    reads = json.loads((S / "damage_reads.json").read_text())
    ph = json.loads((S / "post.json").read_text())
    demo = set()
    try:  # the 122 Cedar Key buildings of the aerial agent's sample (eval/research/ai_accuracy.json)
        sys.path.insert(0, str(ROOT / "scripts"))
        import score_field as sf

        matched = sf.match(sf.load_survey(FIELD), ROOT / "demo" / "cedar_key" / "buildings.geojson")
        demo = {f"H{int(float(fid))}" for s in matched.values() for fid in s["fids"]}
    except Exception as e:  # noqa: BLE001
        print("no demo sample:", e)
    rows = []
    for r in t.itertuples():
        row = {"id": r.id, "town": r.town, "photos": len(ph.get(r.id) or []), "in_aerial_sample": r.id in demo,
               "ds_roof": r.obs_roof, "ds_walls": r.obs_walls, "ds_foundation": r.obs_foundation}
        for name in ("plain", "checklist"):
            a = reads.get(f"{name}|{r.id}") or {}
            ok = "error" not in a and a.get("visible")
            row[f"{name}_grade"] = a.get("grade") if ok else None
            if name == "checklist" and ok:
                for item in ("walls", "openings", "foundation", "attached", "debris", "roof", "water"):
                    row[f"saw_{item}"] = (a.get(item) or {}).get("answer") if isinstance(a.get(item), dict) else a.get(item)
                row["checklist_evidence"] = a.get("evidence")
        rows.append(row)
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "street_damage.csv", index=False)
    raw = pd.read_csv(FIELD / "HxHelene_VDA_CedarKey.csv", encoding="utf-8-sig")
    openings = {f"H{int(f)}": v for f, v in zip(raw["FID"], pd.to_numeric(raw["DS_openings"], errors="coerce"))}
    d["ds_openings"] = d["id"].map(openings)
    below = d[["ds_walls", "ds_foundation"]].max(axis=1)
    d["below_roof_damaged"] = (np.fmax(below, d["ds_openings"].fillna(-1)) >= 2)
    d["damaged"] = d[["ds_roof", "ds_walls", "ds_foundation"]].max(axis=1) >= 2
    d["roof_intact_but_damaged"] = d["damaged"] & (d["ds_roof"] < 2)
    res = {}
    for town in ("Cedar Key", "Horseshoe Beach", "Cedar Key aerial sample (122)"):
        g = d[d["in_aerial_sample"]] if town.endswith("(122)") else d[d["town"].eq(town)]
        g = g[g["plain_grade"].notna() & g["checklist_grade"].notna()]
        r = {"buildings_read": int(len(g))}
        for name in ("plain", "checklist"):
            said = g[f"{name}_grade"].isin(DAMAGED)
            for target in ("damaged", "roof_intact_but_damaged"):
                y = g[target]
                k, n = int((said & y).sum()), int(y.sum())
                r.setdefault(name, {})[target] = {"found": k, "of": n, "share": round(k / max(n, 1), 3), "ci95": _wilson(k, n)}
            fa = int((said & ~g["damaged"]).sum())
            r[name]["false_alarms"] = {"said_damaged": fa, "of_undamaged": int((~g["damaged"]).sum())}
            r[name]["precision"] = round(int((said & g["damaged"]).sum()) / max(int(said.sum()), 1), 3)
        res[town] = r
    (OUT / "street_damage.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    S = Path(sys.argv[1])
    stage = sys.argv[2] if len(sys.argv) > 2 else "all"
    for name, fn in (("photos", photos), ("read", read), ("score", score)):
        if stage in (name, "all"):
            fn(S)
