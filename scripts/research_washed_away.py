"""Spot washed-away houses in street photos (goal 4, Dec 14-20 2026).

Step 3 (scripts/research_street_damage.py) asked the AI to grade "the building in the middle
of the photos" from Mapillary photos taken after Helene. In Horseshoe Beach, 31 houses the
inspectors rated destroyed (DS6) were called "none". Their evidence shows why: the house was
gone, so the AI graded the intact house behind the empty lot ("foreground debris belongs to a
vacant lot in front, not this building").

This asks a different question, with the before photo beside the after photos:

  The BEFORE photo shows the building that stood here. The spot is about N m from the camera
  in the AFTER photos (anything clearly farther is a different building). Is that building
  still standing there?  standing | gone (empty lot, bare slab, bare pilings or only rubble)
  | can't tell

Scored on every Horseshoe Beach survey building with both a before and an after photo:
found = destroyed (DS6) houses called "gone"; false alarms = buildings not destroyed (worst
component below DS5) called "gone". Success (from the plan): most of the 31 found, no new
false alarms.

Stages (saved to the scratch folder, so a rerun picks up where it stopped):
  photos  before (5 years before Helene) and after (120 days after) views of each building
  read    the AI's answer (Muse Spark)
  second  a second look at each "gone": is the building in the BEFORE photo a house at all?
  aerial  (Dec 14) straight-down photos: NAIP before, NOAA's Helene flight after, ~85 m
          around each building with the spot circled; the AI says standing, gone or
          can't tell. A building counts as gone when the street AND the aerial look agree.
  score   eval/research/washed_away.csv and washed_away.json

Run: python scripts/research_washed_away.py <scratch folder> [photos|read|second|aerial|score|all]
"""

from __future__ import annotations

import base64
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "eval" / "research"
TOWN = "Horseshoe Beach"

PROMPT = """You see street photos of one spot in a coastal town. The BEFORE photo, taken before a hurricane, shows the building that stood at this spot, in its middle. The AFTER photos were taken in the weeks after the hurricane (storm surge and wind), looking toward the same spot, from {dist}.

Is the building from the BEFORE photo still standing at that spot?
- "standing": the same building is still there (even if damaged: walls torn open, porch gone, leaning, but the house itself is there)
- "gone": the spot is an empty lot, a bare slab, bare pilings or posts, or only a pile of rubble where it stood
- "can't tell": the spot isn't visible in the AFTER photos (blocked, too far, too dark), or you can't match it to the BEFORE photo

Careful: when the building is gone, the AFTER photos often show other buildings behind or beside the empty spot. Those are different buildings. Use the distance and the BEFORE photo (its shape, color, roof, stairs, pilings) to judge the right spot. Trees, fences, poles, the road and neighboring houses in the BEFORE photo help you line the photos up.

Answer only with JSON:
{{"answer": "standing" | "gone" | "can't tell", "sure": 0 to 1, "evidence": "one sentence: what is at the spot now, and how you matched it"}}"""


def _hb() -> pd.DataFrame:
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    return t[t["event"].eq("Helene 2024") & t["town"].eq(TOWN)].copy()


def photos(S: Path) -> None:
    import research_street_damage as sd
    import research_street_facts as sf

    S.mkdir(parents=True, exist_ok=True)
    t = _hb()
    # before: the street-facts photo step on Horseshoe Beach only
    (S / "buildings.csv").write_text(t.to_csv(index=False))
    sf.OUT = S
    sf.photos(S)
    # after: the street-damage photo step on Horseshoe Beach only
    sd._survey = lambda: t
    sd.photos(S)


def read(S: Path) -> None:
    from landfall import agent

    pre = json.loads((S / "photos.json").read_text())
    post = json.loads((S / "post.json").read_text())
    out_p = S / "gone_reads.json"
    out = json.loads(out_p.read_text()) if out_p.exists() else {}
    todo = [i for i in post if post[i] and pre.get(i) and "error" in out.get(i, {"error": 1})]
    print("to read", len(todo), flush=True)

    def img(path: Path) -> dict:
        return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()}}

    def one(bid):
        after = post[bid]
        dist = ", ".join(f"{p['distance_m']:.0f} m away (photo {k})" for k, p in enumerate(after, 1))
        b = pre[bid][0]
        parts = [{"type": "text", "text": PROMPT.format(dist=f"about {dist}")},
                 {"type": "text", "text": f"BEFORE photo: taken {b['captured'][:10]}, {b['distance_m']:.0f} m from the spot."}, img(S / "pre" / b["file"])]
        for k, p in enumerate(after, 1):
            parts += [{"type": "text", "text": f"AFTER photo {k}: taken {p['captured'][:10]}, the spot is {p['distance_m']:.0f} m from the camera, in the middle."},
                      img(S / "post" / p["file"])]
        err = ""
        for _ in range(3):
            try:
                txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=2000)
                return bid, json.loads(txt[txt.find("{"): txt.rfind("}") + 1]) | {"model": model}
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return bid, {"error": err}

    with ThreadPoolExecutor(10) as ex:
        for n, (k, r) in enumerate(ex.map(one, todo), 1):
            out[k] = r
            if n % 50 == 0:
                out_p.write_text(json.dumps(out))
                print("read", n, flush=True)
    out_p.write_text(json.dumps(out))
    print("reads", sum("error" not in v for v in out.values()), "errors", sum("error" in v for v in out.values()))


KIND = """This street photo was taken before a hurricane. What is the building in the middle of the photo?
Answer only with JSON: {"kind": "house" | "small structure" | "business" | "none", "evidence": "one sentence"}
- "house": a home people live in (a mobile home, a cottage or a raised house on pilings counts)
- "small structure": a shed, garage, carport, boat shelter, pavilion or similar
- "business": a shop, marina, restaurant or other business building
- "none": no building in the middle"""


def second_look(S: Path) -> None:
    """For each "gone": was the building in the middle of the BEFORE photo a house at all?
    The survey rates houses; a shed or carport in the middle of the before photo means the
    photos were looking at a different structure."""
    from landfall import agent

    pre = json.loads((S / "photos.json").read_text())
    reads = json.loads((S / "gone_reads.json").read_text())
    out_p = S / "kind_reads.json"
    out = json.loads(out_p.read_text()) if out_p.exists() else {}
    todo = [i for i, a in reads.items() if a.get("answer") == "gone" and "error" in out.get(i, {"error": 1})]

    def one(bid):
        b = pre[bid][0]
        parts = [{"type": "text", "text": KIND}, {"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode((S / "pre" / b["file"]).read_bytes()).decode()}}]
        err = ""
        for _ in range(3):
            try:
                txt, _m = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=800)
                return bid, json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return bid, {"error": err}

    with ThreadPoolExecutor(10) as ex:
        out.update(dict(ex.map(one, todo)))
    out_p.write_text(json.dumps(out))
    print("kind reads", len(out))


AERIAL = """Two aerial photos of the same spot in a coastal town, looking straight down, north up, about 85 m across. BEFORE was taken years before a hurricane; AFTER days after it (storm surge and wind). The magenta circle marks the same spot in both.

Is the building at the circle in BEFORE still standing in AFTER?
- "standing": a roof is still there at the circle in AFTER (even if damaged, missing some covering, or shifted a little)
- "gone": in AFTER the circle shows a bare slab, bare ground, sand, water, or only scattered rubble where the roof was
- "can't tell": trees, shadow or blur hide the spot in either photo, or there was no building at the circle in BEFORE

Answer only with JSON: {"answer": "standing" | "gone" | "can't tell", "sure": 0 to 1, "evidence": "one sentence"}"""


def aerial(S: Path) -> None:
    """Before (NAIP) and after (NOAA, Helene) aerial crops around each building read in the
    street step, and the AI's answer on each pair."""
    import numpy as np
    from PIL import Image, ImageDraw

    from landfall import agent, sources, storms
    from landfall.geo import lonlat_to_pixel

    t = _hb().set_index("id")
    reads = json.loads((S / "gone_reads.json").read_text())
    ids = [i for i, a in reads.items() if "error" not in a and i in t.index]
    pts = t.loc[ids, ["lon", "lat"]]
    bbox = (pts.lon.min() - .002, pts.lat.min() - .002, pts.lon.max() + .002, pts.lat.max() + .002)
    z = 20
    win = sources.bbox_window(bbox, z)
    flight = storms.find_flight("helene", bbox)
    after, _ = sources.noaa_mosaic(flight.name, win, z, S / "noaa")
    before = np.zeros_like(after)
    have = np.zeros(after.shape[:2], bool)
    scenes = sources.naip_scenes((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, "2024-09-01", bbox)
    for sc in [x for x in scenes if x.date[:4] == scenes[0].date[:4]]:  # the newest NAIP year (2021 here)
        img, ok = sources.naip_mosaic(sc, win, z)
        m = ok & ~have
        before[m], have = img[m], have | ok
    d = S / "aerial"
    d.mkdir(exist_ok=True)
    half = 160  # px at zoom 20: about 85 m across at this latitude
    for i in ids:
        x, y = lonlat_to_pixel(t.loc[i, "lon"], t.loc[i, "lat"], z)
        x, y = int(x - win.x0), int(y - win.y0)
        for name, arr in (("before", before), ("after", after)):
            im = Image.fromarray(arr[max(0, y - half): y + half, max(0, x - half): x + half]).resize((480, 480))
            ImageDraw.Draw(im).ellipse((180, 180, 300, 300), outline=(255, 0, 255), width=3)
            im.save(d / f"{i}_{name}.jpg", quality=88)

    def img(path: Path) -> dict:
        return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()}}

    def one(i):
        parts = [{"type": "text", "text": AERIAL}, {"type": "text", "text": "BEFORE:"}, img(d / f"{i}_before.jpg"),
                 {"type": "text", "text": "AFTER:"}, img(d / f"{i}_after.jpg")]
        err = ""
        for _ in range(3):
            try:
                txt, _m = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=800)
                return i, json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return i, {"error": err}

    with ThreadPoolExecutor(10) as ex:
        out = dict(ex.map(one, ids))
    (S / "aerial_reads.json").write_text(json.dumps(out))
    print("aerial reads", len(out), "flight", flight.name, "naip", scenes[0].date)


def score(S: Path) -> None:
    t = _hb()
    reads = json.loads((S / "gone_reads.json").read_text())
    kinds = json.loads((S / "kind_reads.json").read_text()) if (S / "kind_reads.json").exists() else {}
    aer = json.loads((S / "aerial_reads.json").read_text()) if (S / "aerial_reads.json").exists() else {}
    step3 = pd.read_csv(OUT / "street_damage.csv").set_index("id")
    rows = []
    for r in t.itertuples():
        a = reads.get(r.id) or {}
        worst = max(x for x in (r.obs_roof, r.obs_walls, r.obs_foundation) if x == x) if any(x == x for x in (r.obs_roof, r.obs_walls, r.obs_foundation)) else None
        s3 = step3.loc[r.id] if r.id in step3.index else None
        rows.append({"id": r.id, "worst_ds": worst, "answer": a.get("answer") if "error" not in a else None, "sure": a.get("sure"),
                     "evidence": a.get("evidence"), "before_kind": (kinds.get(r.id) or {}).get("kind"),
                     "aerial": (aer.get(r.id) or {}).get("answer"), "aerial_evidence": (aer.get(r.id) or {}).get("evidence"),
                     "step3_plain": None if s3 is None else s3["plain_grade"], "step3_checklist": None if s3 is None else s3["checklist_grade"]})
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "washed_away.csv", index=False)
    read_ = d[d["answer"].notna()]
    destroyed = read_["worst_ds"].ge(6)
    standing = read_["worst_ds"].lt(5)
    missed = destroyed & (read_["step3_plain"].eq("none") | read_["step3_checklist"].eq("none"))
    gone = read_["answer"].eq("gone")
    if kinds:  # the second look: a "gone" counts only when the before photo shows a house there
        gone = gone & read_["before_kind"].isin(["house", "business"])
    res = {"buildings": int(len(d)), "read": int(len(read_)),
           "answers": read_["answer"].value_counts().to_dict(),
           "destroyed (DS6)": {"of": int(destroyed.sum()), "called_gone": int((gone & destroyed).sum()),
                               "called_standing": int((read_["answer"].eq("standing") & destroyed).sum())},
           "step 3's misses (DS6 called none)": {"of": int(missed.sum()), "called_gone": int((gone & missed).sum()),
                                                  "called_standing": int((read_["answer"].eq("standing") & missed).sum()),
                                                  "cant_tell": int((read_["answer"].eq("can't tell") & missed).sum())},
           "false alarms (worst below DS5 called gone)": {"of": int(standing.sum()), "called_gone": int((gone & standing).sum())},
           "DS5 called gone": {"of": int(read_["worst_ds"].eq(5).sum()), "called_gone": int((gone & read_["worst_ds"].eq(5)).sum())},
           "step 3 false alarms for comparison (below DS5 called destroyed)": int((standing & (read_["step3_plain"].eq("destroyed") | read_["step3_checklist"].eq("destroyed"))).sum())}
    rules = {"street photos alone": read_["answer"].eq("gone"),
             "street, second look (house in BEFORE)": read_["answer"].eq("gone") & read_["before_kind"].isin(["house", "business"]),
             "aerial photos alone": read_["aerial"].eq("gone"),
             "street and aerial both gone": read_["answer"].eq("gone") & read_["aerial"].eq("gone"),
             "street or aerial gone": read_["answer"].eq("gone") | read_["aerial"].eq("gone")}
    if aer:
        res["rules"] = {k: {"step3_misses_found": int((g & missed).sum()), "of_misses": int(missed.sum()),
                            "destroyed_called_gone": int((g & destroyed).sum()), "of_destroyed": int(destroyed.sum()),
                            "false_alarms": int((g & standing).sum()), "of_standing": int(standing.sum())} for k, g in rules.items()}
    (OUT / "washed_away.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    S = Path(sys.argv[1])
    stage = sys.argv[2] if len(sys.argv) > 2 else "all"
    for name, fn in (("photos", photos), ("read", read), ("second", second_look), ("aerial", aerial), ("score", score)):
        if stage in (name, "all"):
            fn(S)
