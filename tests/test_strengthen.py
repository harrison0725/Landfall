import json
from pathlib import Path

import pytest

from landfall import hazards, strengthen

RING = [[-83.04, 29.13], [-83.02, 29.13], [-83.02, 29.15], [-83.04, 29.15], [-83.04, 29.13]]
PLACE = {"gusts": {"cat1": 90, "cat2": 105, "cat3": 120, "cat4": 140, "cat5": 160}}


def house(lon, lat, **kw):
    return {"lon": lon, "lat": lat, "material": "wood frame", "foundation": "slab", "stories": 1, "year_built": 1985,
            "v_ult": 130, "flood_zone": "X", "value": 200_000, **kw}


def opt(rid, per, changed=10.0, ranked=True, dollars=None):
    return {"id": rid, "ranked": ranked, "buildings_changed": changed, "damaged_avoided": 1.0,
            "dollars_avoided": dollars if dollars is not None else per * changed, "dollars_avoided_per_building": per}


def test_rank_orders_by_best_survey_backed_dollars_per_building():
    a = {"i": 0, "j": 0, "dollars": 1, "retrofits": [opt("hip", 5_000), opt("code", 9_000)]}
    b = {"i": 1, "j": 0, "dollars": 1, "retrofits": [opt("hip", 12_000), opt("shutters", 90_000, ranked=False)]}
    c = {"i": 2, "j": 0, "dollars": 1, "retrofits": [opt("shutters", 50_000, ranked=False)]}  # model only: never ranked
    d = {"i": 3, "j": 0, "dollars": 1, "retrofits": [opt("raised", 20_000, changed=0.2)]}  # too few changed to count
    got = strengthen.rank([a, b, c, d])
    assert [(x["i"], x["best"], x["score"]) for x in got] == [(1, "hip", 12_000), (0, "code", 9_000)]


def test_rank_ties_go_to_the_costlier_block():
    a = {"i": 0, "j": 0, "dollars": 10, "retrofits": [opt("hip", 1_000)]}
    b = {"i": 1, "j": 0, "dollars": 99, "retrofits": [opt("hip", 1_000)]}
    assert [x["i"] for x in strengthen.rank([a, b])] == [1, 0]


def test_blocks_and_where_match_the_map():
    bbox = (0.0, 0.0, 4.0, 4.0)
    assert strengthen.block_of(0.1, 0.1, bbox) == (0, 0)
    assert strengthen.block_of(3.99, 0.5, bbox) == (3, 0)
    assert strengthen.block_of(4.0, 4.0, bbox) == (3, 3)  # the far edge belongs to the last block, as in app.js
    assert strengthen.where(0, 3) == "north-west corner"
    assert strengthen.where(1, 0) == "south edge, west half"
    assert strengthen.where(3, 2) == "east edge, north half"
    assert strengthen.where(1, 2) == "middle, north-west of the center"


def test_share_changed():
    s = strengthen.share_changed
    assert s("hip", house(0, 0, roof_shape="gable"), "FL", 0) == 1.0
    assert s("hip", house(0, 0, roof_shape="hip"), "FL", 0) == 0.0
    assert s("hip", house(0, 0), "FL", 0) == hazards.roof_gable_share(1985)  # unknown roof: the era's gable share
    assert s("hip", house(0, 0, material="concrete"), "FL", 0) == 0.0  # roof surveys were of wood and masonry houses
    assert s("code", house(0, 0, year_built=2010), "FL", 0) == 0.0
    assert s("code", house(0, 0, year_built=1990), "FL", 0) == 1.0
    assert 0 < s("code", house(0, 0, year_built=None), "FL", 0) < 1
    assert s("raised", house(0, 0), "FL", 0) == 0.0
    assert s("raised", house(0, 0), "FL", 4) == 1.0


def test_block_sums_and_per_building_math():
    bs = [house(-83.039, 29.131, roof_shape="gable"), house(-83.038, 29.132, roof_shape="gable", year_built=2010),
          house(-83.021, 29.149, surge=(0, 2, 5, 8, 10))]
    out = strengthen.blocks(bs, "FL", PLACE, RING)
    assert set(out["categories"]) == {"cat1", "cat2", "cat3", "cat4", "cat5"}
    cat = {(b["i"], b["j"]): b for b in out["categories"]["cat3"]}
    sw = cat[(0, 0)]
    assert sw["buildings"] == 2
    d = [hazards.hurricane(120, 0, b, "FL") for b in bs[:2]]
    assert sw["damaged"] == pytest.approx(d[0][0] + d[1][0], abs=0.01)
    assert sw["dollars"] == pytest.approx(200_000 * (d[0][2] + d[1][2]), abs=2)
    r = {x["id"]: x for x in sw["retrofits"]}
    assert "raised" not in r  # no surge in that block
    assert r["hip"]["buildings_changed"] == 2 and r["code"]["buildings_changed"] == 1
    hip = [hazards.hurricane(120, 0, {**b, "roof_shape": "hip"}, "FL") for b in bs[:2]]
    assert r["hip"]["damaged_avoided"] == pytest.approx(sum(x[0] - h[0] for x, h in zip(d, hip)), abs=0.01)
    assert r["hip"]["dollars_avoided"] == pytest.approx(200_000 * sum(x[2] - h[2] for x, h in zip(d, hip)), abs=2)
    for x in r.values():
        assert x["dollars_avoided_per_building"] == pytest.approx(x["dollars_avoided"] / x["buildings_changed"], abs=1)
    ne = {x["id"]: x for x in cat[(3, 3)]["retrofits"]}
    assert ne["raised"]["buildings_changed"] == 1 and ne["raised"]["dollars_avoided"] > 0
    # ranked best first, and shutters never decide it
    scores = [b["score"] for b in out["categories"]["cat3"]]
    assert scores == sorted(scores, reverse=True)
    assert all(b["best"] != "shutters" for b in out["categories"]["cat3"])


def test_ranked_retrofits_agree_with_the_survey_check():
    """A retrofit ranks only if scripts/strengthen_check.py found the surveys agree with the model."""
    check = json.loads((Path(__file__).resolve().parents[1] / "eval" / "research" / "strengthen_check.json").read_text())
    ranked = {r["id"]: r["ranked"] for r in strengthen.RETROFITS}
    assert ranked["hip"] == check["hip_roof"]["agrees"]
    assert ranked["code"] == check["built_to_code"]["agrees"]
    assert ranked["shutters"] is False
    assert check["hip_roof"]["model_odds_ratio"] == hazards.HIP_ODDS



def test_block_sums_match_the_what_if_switch_totals():
    # the same change in one block is what the "What if" switch takes off the square's totals, net: a
    # building the model says gets worse (shutters on this mobile home) counts against the block instead
    # of being dropped. Today's code differs on purpose: the switch also rebuilds the 2010 house.
    bs = [house(-83.039 + 0.0003 * k, 29.131 + 0.0003 * k, roof_shape=("gable", None, "hip")[k % 3], upkeep_points=k % 5,
                year_built=(1935, 1975, 1999)[k % 3], surge=(6, 9, 12, 14, 16) if k % 2 else None) for k in range(12)]
    bs += [house(-83.0385, 29.1315, material="manufactured (mobile) home", year_built=1970, upkeep_points=3, surge=(6, 9, 12, 14, 16)),
           house(-83.0386, 29.1316, year_built=2010)]
    out = strengthen.blocks(bs, "FL", PLACE, RING)
    wi = hazards.what_if(bs, "FL", PLACE)
    bit = {w["id"]: 1 << k for k, w in enumerate(wi["switches"])}
    for cid in ("cat1", "cat3", "cat5"):
        (blk,) = out["categories"][cid]
        r = {x["id"]: x for x in blk["retrofits"]}
        a = wi["totals"]["0"][f"hurricane:{cid}"]
        assert blk["dollars"] == pytest.approx(a[2], abs=2) and blk["damaged"] == pytest.approx(a[0], abs=0.06)
        for rid in ("hip", "raised", "shutters"):
            b = wi["totals"][str(bit[rid])][f"hurricane:{cid}"]
            assert r[rid]["dollars_avoided"] == pytest.approx(a[2] - b[2], abs=2)
        b = wi["totals"][str(bit["code"])][f"hurricane:{cid}"]
        g = PLACE["gusts"][cid]
        newer = bs[-1]["value"] * (hazards.hurricane(g, 0, bs[-1], "FL")[2] - hazards.hurricane(g, 0, {**bs[-1], "year_built": hazards.NOW_YEAR}, "FL")[2])
        assert r["code"]["dollars_avoided"] == pytest.approx(a[2] - b[2] - newer, abs=3)
