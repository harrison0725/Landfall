from landfall import hazards

WOOD = {"material": "wood frame", "year_built": 1985, "stories": 1}


def test_more_trees_more_damage_at_low_winds():
    light = hazards.wind(65, {**WOOD, "tree_cover": 5}, "FL")[0]
    heavy = hazards.wind(65, {**WOOD, "tree_cover": 70}, "FL")[0]
    assert heavy > 2 * light
    assert hazards.wind(65, {**WOOD, "tree_cover": None}, "FL")[0] > light  # unknown: the typical cover


def test_trees_fade_out_by_100_mph_and_start_at_45():
    assert hazards.tree_chance(40, {**WOOD, "tree_cover": 90}) == 0
    assert hazards.tree_chance(105, {**WOOD, "tree_cover": 90}) == 0
    assert hazards.tree_chance(65, {**WOOD, "tree_cover": 90}) > hazards.tree_chance(90, {**WOOD, "tree_cover": 90}) > 0


def test_mobile_homes_higher_and_switch_off():
    mh = {"material": "manufactured (mobile) home", "tree_cover": 40}
    assert hazards.tree_chance(65, mh) > hazards.tree_chance(65, {**WOOD, "tree_cover": 40})
    hazards.USE_TREES = False
    try:
        assert hazards.tree_chance(65, mh) == 0
    finally:
        hazards.USE_TREES = True
