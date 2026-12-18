"""Storm debris to clear (landfall/debris.py): the Corps hurricane debris model per square."""
from __future__ import annotations

import pytest

from landfall import debris


def test_category_from_gust():
    # 1-minute wind = gust / 1.22, in kt; Saffir-Simpson floors 64, 83, 96, 113, 137 kt
    assert debris.category(60) == 0
    assert debris.category(64 * 1.15078 * 1.22 + 0.1) == 1
    assert debris.category(113 * 1.15078 * 1.22 + 0.1) == 4
    assert debris.category(250) == 5


def test_households():
    assert debris.households({"occtype": "RES1-1SNB"}) == 1
    assert debris.households({"occtype": "RES3C"}) == 7
    assert debris.households({"occtype": "RES3C", "res_units": 12}) == 12
    assert debris.households({"occtype": "COM1"}) == 0
    assert debris.households({}) == 0


def test_square_matches_the_corps_formula():
    homes = [{"occtype": "RES1-1SNB", "tree_cover": 50}] * 10  # medium trees
    shop = [{"occtype": "COM1"}]  # 1 of 11 not homes: medium business
    gust3 = 100 * 1.15078 * 1.22  # Category 3
    d = debris.square(homes + shop, {"cat3": gust3, "cat1": 50})
    c = d["by_category"]["cat3"]
    assert d["vegetation"] == "medium" and d["business"] == "light"  # 1 of 11 = 9% < 10%
    want = 10 * 26 * 1.3 * debris.COMMERCIAL[d["business"]]
    assert c["category_here"] == 3
    assert c["cubic_yards"] == round(want)
    assert c["wet_cubic_yards"] == round(want * 1.3)
    assert c["low"] == round(want * debris.CHECKED[0]) and c["high"] == round(want * debris.CHECKED[1])
    # under hurricane strength the Corps model gives no number
    assert d["by_category"]["cat1"]["cubic_yards"] is None


def test_no_homes_no_number():
    assert debris.square([{"occtype": "COM1"}], {"cat3": 150}) is None
    assert debris.square([], {"cat3": 150}) is None


def test_checked_range_matches_the_check():
    import json
    from pathlib import Path
    got = json.loads((Path(__file__).resolve().parents[1] / "eval" / "debris_check.json").read_text())
    assert list(debris.CHECKED) == pytest.approx(got["reported_to_landfall"])
