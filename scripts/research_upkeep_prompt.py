"""A sharper upkeep question, checked against a person's ratings and Helene damage (Dec 14 2026).

The person's 50 Cedar Key ratings (eval/research/upkeep_hand_ratings.csv) showed the AI never
flagging worn walls and scoring a little high in the middle. landfall/upkeep.PROMPT now spells
out wall wear (faded paint, stains, gray weathered bare wood, patched panels) and what 1, 2 and
3 mean. This script:

  rated  IMG_DIR   reads the 40 rated photos twice with the old and the new question and
                   compares each with the person (IMG_DIR holds b01.jpg..b50.jpg, the same
                   crops the person rated);
  reread           reads every visible building of the Cedar Key study again with the new
                   question (same two photos each) and writes
                   eval/field/cedar_key_condition_2023_v2.csv, for
                   research_upkeep_shore.py to refit the Helene damage effect.

Run: python scripts/research_upkeep_prompt.py rated /path/to/img
     python scripts/research_upkeep_prompt.py reread
"""

from __future__ import annotations

import base64
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from landfall import street, upkeep  # noqa: E402
from landfall.agent import muse_chat  # noqa: E402

OLD = """You look at street photos of one building. Judge how well it is kept up and whether anyone seems to live in or use it. Judge only the building closest to the middle of the photos; if the photos don't show a building clearly, set "visible" to false.

Rate each sign 0 (none) to 3 (severe):
- "overgrowth": weeds, vines on the walls, uncut lawn, trees or brush grown over the house or driveway
- "openings": boarded, broken or missing windows or doors
- "roof": tarp, missing or curling shingles, rust, holes, sagging roofline, moss
- "walls": peeling paint, rotted or missing siding, cracks, stains
- "structure": sagging porch or deck, leaning walls or stairs, damaged pilings
- "debris": junk, trash, abandoned cars or furniture in the yard
""" + upkeep.PROMPT[upkeep.PROMPT.index("\nSigns someone lives in"):]
SIGNS = ["overgrowth", "roof", "walls", "structure", "debris"]


def ask(parts: list) -> dict | None:
    for _ in range(3):
        try:
            text, _m = muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=1500)
            return json.loads(text[text.find("{"): text.rfind("}") + 1])
        except Exception:  # noqa: BLE001
            continue
    return None


def qwk(a: np.ndarray, b: np.ndarray) -> float:
    o = np.zeros((5, 5))
    for x, y in zip(a, b):
        o[x, y] += 1
    w = np.array([[(i - j) ** 2 for j in range(5)] for i in range(5)]) / 16
    e = np.outer(o.sum(1), o.sum(0)) / o.sum()
    return float(1 - (w * o).sum() / (w * e).sum())


def rated(img: Path) -> None:
    h = pd.read_csv(ROOT / "eval" / "research" / "upkeep_hand_ratings.csv")
    h = h[h["cant_see"] == 0].set_index("n")
    person = h[SIGNS].sum(axis=1).clip(upper=4).astype(int)

    def one(job):
        n, name, prompt, rep = job
        url = "data:image/jpeg;base64," + base64.b64encode((img / f"b{n:02d}.jpg").read_bytes()).decode()
        return n, name, rep, ask([{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}])

    jobs = [(n, name, p, rep) for n in person.index for name, p in (("old", OLD), ("new", upkeep.PROMPT)) for rep in range(2)]
    with ThreadPoolExecutor(10) as ex:
        out = list(ex.map(one, jobs))
    res = {}
    for name in ("old", "new"):
        for rep in range(2):
            d = {n: r for n, nm, rp, r in out if nm == name and rp == rep}
            ai = pd.Series({n: upkeep.points(d.get(n)) for n in person.index}).dropna().astype(int)
            p = person[ai.index].to_numpy()
            a = ai.to_numpy()
            walls = np.array([int((d.get(n) or {}).get("walls") or 0) >= 2 for n in ai.index])
            res[f"{name} read {rep + 1}"] = {"buildings": int(len(a)), "exact": round(float(np.mean(a == p)), 2),
                                            "within_1": round(float(np.mean(abs(a - p) <= 1)), 2),
                                            "same_run_down_call": round(float(np.mean((a >= 2) == (p >= 2))), 2),
                                            "weighted_kappa": round(qwk(a, p), 2), "mean_points": round(float(a.mean()), 2),
                                            "person_mean_points": round(float(p.mean()), 2), "walls_flagged": int(walls.sum()),
                                            "person_walls_flagged": int((h.loc[ai.index, "walls"] >= 2).sum())}
    (ROOT / "eval" / "research" / "upkeep_prompt.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


def reread() -> None:
    from reread_ck_roofs import photo

    c = pd.read_csv(ROOT / "eval" / "field" / "cedar_key_condition_2023.csv", dtype={"photo_ids": str})
    t = pd.read_csv(ROOT / "eval" / "research" / "buildings.csv", low_memory=False)
    xy = t[t["town"] == "Cedar Key"].set_index("id")[["lon", "lat"]]
    tok = street.token()

    def one(row):
        fid = int(row.FID)
        key = f"{xy.loc['H' + str(fid), 'lon']},{xy.loc['H' + str(fid), 'lat']}"
        parts = [{"type": "text", "text": upkeep.PROMPT}]
        for i, pid in enumerate(str(row.photo_ids).split()[:2], 1):
            try:
                p = photo(key, pid, tok)
                url = p and upkeep._image(p)
            except Exception:  # noqa: BLE001
                url = None
            if url:
                parts += [{"type": "text", "text": f"Photo {i}: taken {p['captured']}, {p['distance_m']:.0f} m away."},
                          {"type": "image_url", "image_url": {"url": url}}]
        return fid, ask(parts) if len(parts) > 1 else None

    todo = [r for r in c.itertuples() if str(r.visible) == "True"]
    with ThreadPoolExecutor(10) as ex:
        got = dict(ex.map(one, todo))
    for i, r in c.iterrows():
        g = got.get(int(r.FID))
        if not g:
            continue
        c.loc[i, "visible"] = bool(g.get("visible"))
        for k in ["overgrowth", "openings", "roof", "walls", "structure", "debris"]:
            c.loc[i, k] = int(g.get(k) or 0)
        for k in ("condition", "looks_vacant", "evidence"):
            c.loc[i, k] = g.get(k)
        c.loc[i, "lived_in_signs"] = "; ".join(g.get("lived_in_signs") or [])
    c.to_csv(ROOT / "eval" / "field" / "cedar_key_condition_2023_v2.csv", index=False)
    print("read", sum(v is not None for v in got.values()), "of", len(todo))


if __name__ == "__main__":
    if sys.argv[1] == "rated":
        rated(Path(sys.argv[2]))
    else:
        reread()
