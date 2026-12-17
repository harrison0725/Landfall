"""Strengthen first: which quarter-mile blocks of a square gain the most from a retrofit.

For every hurricane category, each of the square's 16 blocks (4 x 4, as the map draws them) gets
its expected damaged buildings and repair dollars, and for each retrofit the damaged buildings and
dollars it would spare, and how many buildings it changes. Blocks are ranked by the repair dollars
spared per building changed, by the best ranked retrofit (RETROFITS[...]["ranked"]): hip roofs and
today's code, whose effect surveys support, and floors 3 ft higher, from FEMA's flood depth-damage
curves. Storm shutters are worked out too but never ranked: their effect is the Hazus model's
alone, with no survey or measured curve to check it.

The surveys back two of the retrofits directly (scripts/strengthen_check.py,
eval/research/strengthen_check.json): at the same storm and gust, hip-roof houses had odds of roof
damage 0.71 (0.59-0.85) times gable-roof ones, against the model's 0.66; houses built 2002 or later
0.44 (0.38-0.50) times older ones, against the model's 0.41.
"""

from __future__ import annotations

from . import hazards

BLOCKS = 4  # blocks per side, as app/app.js draws them
NEW_CODE_FROM = 2002  # the Florida Building Code; the calibration's newest build era

# what each retrofit changes in a building (as hazards.WHAT_IF), who it applies to, and its evidence
RETROFITS = [
    {"id": "hip", "label": "Hip roofs", "set": {"roof_shape": "hip"}, "ranked": True, "evidence_kind": "surveyed",
     "evidence": "Measured: in 2,551 houses surveyed after Hurricanes Harvey, Irma, Michael and Laura (WiSPD, DesignSafe PRJ-4186), "
                 "hip roofs had 0.66 times the odds of roof damage of gable roofs at the same wind (0.54 to 0.81). Checked again by storm "
                 "and gust band on 1,675 wind-only houses: 0.71 (0.59 to 0.85); it held in Harvey, Irma and Laura but not in Michael."},
    {"id": "code", "label": "Built to today's code", "set": {"year_built": hazards.NOW_YEAR}, "ranked": True, "evidence_kind": "surveyed",
     "evidence": "Measured: at the same wind, houses built 2002 or later had about 0.58 times the odds of roof damage of older ones "
                 "in six surveyed hurricanes, and less water damage at the same water. Checked by storm and gust band on 3,756 wind-only "
                 "houses: 0.44 (0.38 to 0.50), against the model's 0.41. Newer houses differ in other ways too, so part of this may not "
                 "come from the code."},
    {"id": "raised", "label": "Floors 3 ft higher", "set": {"raise_ft": 3}, "ranked": True, "evidence_kind": "curves",
     "evidence": "From FEMA's flood depth-damage curves (Hazus, FIA) and the wall and foundation damage measured after Helene, "
                 "with every surveyed first floor 3 ft higher. No survey has checked a raised house against an unraised one, and it "
                 "only helps where storm surge reaches."},
    {"id": "shutters", "label": "Storm shutters", "set": {"shutters": True}, "ranked": False, "evidence_kind": "model",
     "evidence": "Model only: FEMA Hazus Hurricane curves for the same house with shutters. No survey recorded shutters, so this is not "
                 "field-checked and doesn't decide the ranking."},
]
ROOF_MATERIALS = ("wood", "masonry")  # the roof surveys were of houses (hazards.wind)


def block_of(lon: float, lat: float, bbox: tuple[float, float, float, float]) -> tuple[int, int]:
    """(i, j): column from the west, row from the south, as app/app.js showSquare."""
    w, s, e, n = bbox
    i = min(BLOCKS - 1, max(0, int((lon - w) / (e - w) * BLOCKS))) if e > w else 0
    j = min(BLOCKS - 1, max(0, int((lat - s) / (n - s) * BLOCKS))) if n > s else 0
    return i, j


def where(i: int, j: int) -> str:
    """Where a block sits in its square, in words: a corner, a half of an edge, or a quarter of the middle."""
    last = BLOCKS - 1
    ns = "north" if j >= BLOCKS / 2 else "south"
    ew = "east" if i >= BLOCKS / 2 else "west"
    if i in (0, last) and j in (0, last):
        return f"{ns}-{ew} corner"
    if i in (0, last):
        return f"{ew} edge, {ns} half"
    if j in (0, last):
        return f"{ns} edge, {ew} half"
    return f"middle, {ns}-{ew} of the center"


def share_changed(rid: str, b: dict, state: str | None, depth: float) -> float:
    """How much of building b the retrofit changes: 1 if it surely applies, 0 if not, and for an
    unknown roof shape or year built the share expected to apply (gable share by era, WiSPD; homes
    built before 2002 in the state, Census ACS)."""
    mat = hazards.WIND_MATERIAL.get(b.get("material") or "", "wood")
    y = b.get("year_built")
    if rid == "hip":
        if mat not in ROOF_MATERIALS or b.get("roof_shape") not in (None, "gable"):
            return 0.0
        if b.get("roof_shape") == "gable":
            return 1.0
        if y:
            return hazards.roof_gable_share(y)
        ws = hazards.year_weights(state)
        return sum(w * hazards.roof_gable_share(yy) for yy, w in ws) / (sum(w for _, w in ws) or 1)
    if rid == "code":
        if y:
            return 1.0 if y < NEW_CODE_FROM else 0.0
        ws = hazards.era_weights(state)
        return sum(w for yy, w in ws if yy < NEW_CODE_FROM) / (sum(w for _, w in ws) or 1)
    if rid == "raised":
        return 1.0 if depth > 0 else 0.0
    if rid == "shutters":
        return 0.0 if b.get("shutters") or mat in ("concrete", "steel") else 1.0
    raise ValueError(rid)


def rank(blocks: list[dict]) -> list[dict]:
    """Blocks by the best ranked retrofit's repair dollars spared per building changed, highest
    first; blocks where no ranked retrofit spares anything are left out."""
    def best(b: dict) -> dict | None:
        opts = [r for r in b["retrofits"] if r["ranked"] and r["buildings_changed"] >= 0.5 and r["dollars_avoided"] > 0]
        return max(opts, key=lambda r: r["dollars_avoided_per_building"], default=None)

    out = []
    for b in blocks:
        top = best(b)
        if top:
            out.append({**b, "best": top["id"], "score": top["dollars_avoided_per_building"]})
    return sorted(out, key=lambda b: (-b["score"], -b["dollars"]))


def blocks(buildings: list[dict], state: str | None, place: dict | None, ring: list[list[float]]) -> dict:
    """{"categories": {cid: [ranked blocks]}, "retrofits": [...]} for a square's buildings. Each
    block: i, j, where, buildings, damaged, dollars, and per retrofit the buildings it changes,
    damaged and dollars avoided, and dollars avoided per building changed."""
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    bbox = (min(xs), min(ys), max(xs), max(ys))
    cats = hazards.SCENARIOS["hurricane"]["categories"]
    layers = list(hazards.SURGE_LAYERS)
    gust = {cid: (place or {}).get("gusts", {}).get(cid, x) for cid, _l, x in cats}
    memo: dict[tuple, tuple] = {}

    def odds(b: dict, rid: str | None, cid: str, depth: float) -> tuple[float, float]:
        b2 = {**b, **(next(r["set"] for r in RETROFITS if r["id"] == rid) if rid else {})}
        k = (hazards.class_key(b2, state), rid, cid, depth)  # class_key doesn't hold raise_ft
        if k not in memo:
            d, _s, loss, _wet = hazards.hurricane(gust[cid], depth, b2, state)
            memo[k] = (d, loss or 0.0)
        return memo[k]

    out: dict[str, list] = {}
    for cid, _l, _x in cats:
        acc: dict[tuple, dict] = {}
        for b in buildings:
            i, j = block_of(b["lon"], b["lat"], bbox)
            blk = acc.setdefault((i, j), {"i": i, "j": j, "where": where(i, j), "buildings": 0, "damaged": 0.0, "dollars": 0.0,
                                          "_r": {r["id"]: [0.0, 0.0, 0.0, False] for r in RETROFITS}})
            surge = b.get("surge") or ()
            depth = surge[layers.index(cid)] if surge else 0
            value = b.get("value") or 0
            d0, l0 = odds(b, None, cid, depth)
            blk["buildings"] += 1
            blk["damaged"] += d0
            blk["dollars"] += l0 * value
            for r in RETROFITS:
                share = share_changed(r["id"], b, state, depth)
                if share <= 0:
                    continue
                d1, l1 = odds(b, r["id"], cid, depth)
                t = blk["_r"][r["id"]]
                t[0] += share
                t[3] = t[3] or share < 1  # some buildings counted by the share expected (roof shape or age unknown)
                # net, not clipped building by building: where the model says a change makes one building
                # worse, that counts against the block, so the block's sums match the square's what-if totals
                t[1] += d0 - d1
                t[2] += (l0 - l1) * value
        rows = []
        for blk in acc.values():
            rs = blk.pop("_r")
            blk["retrofits"] = [{"id": r["id"], "ranked": r["ranked"], "buildings_changed": round(rs[r["id"]][0], 1), "estimated": rs[r["id"]][3],
                                 "damaged_avoided": round(rs[r["id"]][1], 2), "dollars_avoided": round(rs[r["id"]][2]),
                                 "dollars_avoided_per_building": round(rs[r["id"]][2] / rs[r["id"]][0]) if rs[r["id"]][0] >= 0.5 else 0}
                                for r in RETROFITS if rs[r["id"]][0] > 0]
            blk["damaged"], blk["dollars"] = round(blk["damaged"], 2), round(blk["dollars"])
            rows.append(blk)
        out[cid] = rank(rows)
    return {"categories": out, "blocks_per_side": BLOCKS,
            "retrofits": [{k: r[k] for k in ("id", "label", "ranked", "evidence_kind", "evidence")} for r in RETROFITS],
            "means": "Each retrofit is applied alone, to the buildings in the block it fits: hip roofs to houses whose roof isn't known to "
                     "be hip (for an unknown roof, the share of houses of that age with gable roofs), today's code to buildings from before "
                     f"{NEW_CODE_FROM} (or of unknown age), floors 3 ft higher to buildings storm surge reaches. Damaged and repair dollars "
                     "add up each building's chance and expected repair share times its rebuild cost (national structure inventory); the dollars a "
                     "change saves follow from its change in chance through FEMA's Hazus repair-cost curves."}
