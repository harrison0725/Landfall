"""Can the AI read roof shape and covering from street photos?

Step 7 of the December 2026 plan. The odds already move with roof shape (hip
roofs 0.66x the odds of roof damage of gable roofs) and covering (tile 0.28x,
metal 0.68x, 3-tab shingles 1.49x laminated) when they are known
(landfall/hazards.py), but no building on the website has them: the national
structure inventory doesn't record roofs. Field engineers did record them for
the WiSPD houses (DesignSafe PRJ-4186: Harvey, Irma, Michael, Laura), so this
reads the same houses from Mapillary street photos and compares.

Roof shape doesn't change after a storm, so photos from five years before to
three years after landfall are used, pre-storm photos first. Covering can be
replaced after a storm, so it is scored on pre-storm photos separately too.

Run:
    python scripts/research_roof_reads.py photos <scratch>
    python scripts/research_roof_reads.py read <scratch>
    python scripts/research_roof_reads.py score <scratch>   (writes eval/research/roof_reads.csv, roof_reads.json)
    python scripts/research_roof_reads.py effect <scratch>  (adds prediction_effect to roof_reads.json)
"""

from __future__ import annotations

import base64
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from research_street_facts import LANDFALL, RADIUS_M, TILE  # noqa: E402

OUT = ROOT / "eval" / "research"
EVENTS = ("Harvey 2017", "Irma 2017", "Michael 2018", "Laura 2020")
YEARS_BEFORE, YEARS_AFTER = 5, 3

PROMPT = """You see street photos of one building. Read its roof. Judge only the building closest to the middle of the photos. If no building or roof is clearly visible, say so and leave the rest null.

Answer only with JSON:
{"visible": true or false,
 "roof_shape": "hip" | "gable" | "hip and gable" | "flat" | "complex" | null,
 "roof_cover": "asphalt shingles" | "metal" | "tile" | "other" | null,
 "roof_damaged": true or false,
 "sure": 0 to 1,
 "evidence": "one sentence"}

Notes:
- hip: the roof slopes down on all four sides, with no flat triangular wall at the ends. gable: two sloped sides meeting at a ridge, with a flat triangular wall (the gable end) at each end. A main roof of one kind with a smaller wing or porch roof of the other is "hip and gable". Many separate ridges and valleys: "complex". Nearly flat: "flat".
- roof_cover: shingles are small overlapping flat tabs (asphalt); metal is long panels with raised seams or corrugations; tile is curved or thick flat clay or concrete pieces.
- roof_damaged: true if the roof has a blue tarp, missing pieces or is gone."""


def wispd() -> pd.DataFrame:
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    return t[t["event"].isin(EVENTS) & t["roof_shape"].notna()]


def photos(S: Path) -> None:
    import requests
    from PIL import Image

    from landfall import street

    tok = street.token()
    assert tok, "MAPILLARY_ACCESS_TOKEN is not set"
    t = wispd()
    (S / "img").mkdir(parents=True, exist_ok=True)
    done_p = S / "photos.json"
    done = json.loads(done_p.read_text()) if done_p.exists() else {}
    for event, g in t.groupby("event"):
        if all(i in done for i in g["id"]):
            continue
        lf = LANDFALL[event]
        start, end = lf - timedelta(days=365 * YEARS_BEFORE), lf + timedelta(days=365 * YEARS_AFTER)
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
        pre_s = [s for s in shots if str(s.captured)[:10] < lf.isoformat()]
        post_s = [s for s in shots if str(s.captured)[:10] >= lf.isoformat()]

        def one(r):
            picks = street.pick(pre_s, r.lon, r.lat, radius_m=RADIUS_M, per_building=2) or street.pick(post_s, r.lon, r.lat, radius_m=RADIUS_M, per_building=2)
            kept = []
            for k, p in enumerate(picks):
                f = S / "img" / f"{r.id}_{k}.jpg"
                try:
                    url = p["url"]
                    if p["is_pano"]:
                        url = street._get(p["image_id"], {"fields": "thumb_original_url"}, tok).get("thumb_original_url") or url
                    img = Image.open(io.BytesIO(requests.get(url, timeout=90).content)).convert("RGB")
                    img = street.view_toward(img, p["heading"], p["bearing"], p["is_pano"], fov=70)
                    img.thumbnail((1280, 1280))
                    img.save(f, "JPEG", quality=85)
                    kept.append({k2: v for k2, v in p.items() if k2 != "url"} | {"file": f.name, "pre": str(p["captured"])[:10] < lf.isoformat()})
                except Exception as e:  # noqa: BLE001
                    print("photo failed", r.id, str(e)[:100], flush=True)
            return r.id, kept

        with ThreadPoolExecutor(8) as ex:
            done.update(dict(ex.map(one, g.itertuples())))
        done_p.write_text(json.dumps(done, default=str))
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
            parts.append({"type": "text", "text": f"Photo {k}: taken {str(p['captured'])[:10]}, {p['distance_m']:.0f} m from the building."})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode((S / "img" / p["file"]).read_bytes()).decode()}})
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


def survey_shape(s: str) -> str | None:
    s = str(s).lower()
    if s in ("hip",):
        return "hip"
    if s in ("gable",):
        return "gable"
    if "hip" in s and "gable" in s:
        return "hip and gable"
    if "flat" in s:
        return "flat"
    if "complex" in s:
        return "complex"
    return None


def survey_cover(s: str) -> str | None:
    s = str(s).lower()
    if "shingle" in s and "metal" not in s:
        return "asphalt shingles"
    if "metal" in s:
        return "metal"
    if "tile" in s:
        return "tile"
    return None


def score(S: Path) -> None:
    ph = json.loads((S / "photos.json").read_text())
    reads = json.loads((S / "reads.json").read_text())
    t = wispd()
    rows = []
    for r in t.itertuples():
        a, p = reads.get(r.id) or {}, ph.get(r.id) or []
        rows.append({"id": r.id, "event": r.event, "photos": len(p), "pre_storm_photo": bool(p and p[0].get("pre")),
                     "photo_date": str(p[0]["captured"])[:10] if p else None,
                     "survey_shape": survey_shape(r.roof_shape), "survey_cover": survey_cover(r.roof_cover),
                     "ai_visible": a.get("visible"), "ai_shape": a.get("roof_shape"), "ai_cover": a.get("roof_cover"),
                     "ai_roof_damaged": a.get("roof_damaged"), "ai_sure": a.get("sure"), "evidence": a.get("evidence")})
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "roof_reads.csv", index=False)
    res: dict = {"houses_with_survey_roof": int(len(d)), "with_photos": int((d["photos"] > 0).sum()),
                 "with_pre_storm_photos": int(d["pre_storm_photo"].sum()),
                 "read_visible": int((d["ai_visible"] == True).sum())}  # noqa: E712
    v = d[d["ai_visible"] == True]  # noqa: E712

    def agree(x: pd.DataFrame, a: str, b: str, keep: tuple) -> dict:
        x = x[x[a].isin(keep) & x[b].isin(keep)]
        tab = pd.crosstab(x[b], x[a]).to_dict()
        return {"buildings": int(len(x)), "agree": round(float((x[a] == x[b]).mean()), 3) if len(x) else None,
                "survey_rows_ai_cols": {k: {kk: int(vv) for kk, vv in col.items()} for k, col in tab.items()}}

    # shape: hip or gable where both say hip or gable; and all five classes
    res["shape_hip_or_gable"] = agree(v, "ai_shape", "survey_shape", ("hip", "gable"))
    res["shape_all"] = agree(v, "ai_shape", "survey_shape", ("hip", "gable", "hip and gable", "flat", "complex"))
    # AI's sure calls of hip or gable: how often the survey agrees (what the website would use)
    sure = v[v["ai_shape"].isin(["hip", "gable"]) & v["survey_shape"].notna()]
    res["ai_says_hip_or_gable"] = {s: {"buildings": int((sure["ai_shape"] == s).sum()),
                                       "survey_same": round(float((sure.loc[sure["ai_shape"] == s, "survey_shape"] == s).mean()), 3) if (sure["ai_shape"] == s).any() else None}
                                   for s in ("hip", "gable")}
    for name, x in (("cover", v), ("cover_pre_storm_photos", v[v["pre_storm_photo"]])):
        res[name] = agree(x, "ai_cover", "survey_cover", ("asphalt shingles", "metal", "tile"))
        res[name]["ai_says"] = {c: {"buildings": int((x["ai_cover"] == c).sum()),
                                    "survey_same": round(float((x.loc[(x["ai_cover"] == c) & x["survey_cover"].notna(), "survey_cover"] == c).mean()), 3)
                                    if ((x["ai_cover"] == c) & x["survey_cover"].notna()).any() else None}
                                for c in ("asphalt shingles", "metal", "tile")}
    (OUT / "roof_reads.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))




def effect(S: Path) -> None:
    """Do the AI's roof reads move the predictions the way the engineers'
    roof records do? The v2 wind odds (each place held out, as in
    research_eval.py), then hazards' roof adjustments with no roof known, with
    the engineers' roof, and with the AI's read (hip or gable; metal or tile,
    as on the website: shingles stay unknown, since 3-tab and laminated can't
    be told apart in a photo). Scored on roof damage of the houses the AI
    read. The roof odds ratios were fit on these same surveys, so this
    checks the reads, not the ratios."""
    import research_eval as re_

    from landfall import hazards

    t = re_.load()
    hz = re_.hazus_wind(t)
    fits = {p: re_.Fits(t, p, hz) for p in t["place"].unique()}
    pr = re_.run(t, "v2", fits, hz=hz)
    d = pd.read_csv(OUT / "roof_reads.csv")
    d = d[d["ai_visible"] == True].merge(t[["id", "year_built", "state", "obs_roof_damaged"]], on="id")  # noqa: E712
    d = d[d["obs_roof_damaged"].notna()]
    p0 = pr.set_index(t["id"]).loc[d["id"], "p_wind_d"].to_numpy()

    def adj(shape, cover) -> np.ndarray:
        out = []
        for p, s, c, y, st in zip(p0, shape, cover, d["year_built"], d["state"]):
            b = {"roof_shape": s if s in ("hip", "gable") else None,
                 "roof_cover": {"metal": "metal", "tile": "tile"}.get(c), "year_built": None if pd.isna(y) else int(y)}
            out.append(hazards._roof_shape_adjust(hazards._roof_cover_adjust(float(p), b), b, st))
        return np.array(out)

    y = d["obs_roof_damaged"].to_numpy(float)
    res = {"houses": int(len(d))}
    for name, p in (("no roof known (as on the website today)", p0), ("engineers' roof", adj(d["survey_shape"], d["survey_cover"])),
                    ("AI's roof read", adj(d["ai_shape"], d["ai_cover"]))):
        res[name] = {"auc": round(re_.auc(y, p), 4), "logloss": round(re_.logloss(y, p), 4), "predicted": round(float(p.sum()), 1), "found": int(y.sum())}
    prev = json.loads((OUT / "roof_reads.json").read_text())
    prev["prediction_effect"] = res
    (OUT / "roof_reads.json").write_text(json.dumps(prev, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    {"photos": photos, "read": read, "score": score, "effect": effect}[sys.argv[1]](Path(sys.argv[2]))
