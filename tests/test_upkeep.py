from landfall import hazards, upkeep


def test_points_and_adjust():
    read = {"visible": True, "overgrowth": 2, "openings": 3, "roof": 2, "walls": 1, "structure": 0, "debris": 0}
    assert upkeep.points(read) == 4  # boarded windows don't count; capped at 4
    assert upkeep.points({**read, "storm_damage": True}) is None
    assert upkeep.points({"visible": False}) is None
    assert upkeep.adjust(0.3, None) == 0.3
    assert upkeep.adjust(0.3, 1) == 0.3  # the study's average changes nothing
    assert upkeep.adjust(0.3, 4) > 0.3 > upkeep.adjust(0.3, 0)


def test_hurricane_odds_follow_upkeep():
    b = {"material": "wood", "year_built": 1960, "stories": 1, "v_ult": 140, "flood_zone": "AE", "green": "some trees or lawn"}
    base = hazards.hurricane(120, 0, b, "FL")
    worn = hazards.hurricane(120, 0, {**b, "upkeep_points": 4}, "FL")
    kept = hazards.hurricane(120, 0, {**b, "upkeep_points": 0}, "FL")
    assert kept[0] < base[0] < worn[0]
    assert worn[1] <= worn[0]
    assert hazards.class_key({**b, "upkeep_points": 4}, "FL") != hazards.class_key(b, "FL")


def test_seed_reads_attach_near_cedar_key():
    rows = [{"lon": -83.03151, "lat": 29.13664}, {"lon": -80.0, "lat": 25.0}]
    upkeep.attach(rows)
    assert "upkeep" in rows[0] and "upkeep" not in rows[1]


def test_roof_read_feeds_hurricane_odds():
    from landfall import hazards, upkeep

    read = {"visible": True, "roof_shape": "hip", "roof_cover": "asphalt shingles"}
    assert upkeep.roof(read) == ("hip", None)  # shingles stay unknown: 3-tab and laminated look alike
    assert upkeep.roof({"visible": True, "roof_shape": "complex", "roof_cover": "metal"}) == (None, "metal")
    assert upkeep.roof({"visible": False, "roof_shape": "hip"}) == (None, None)
    b = {"material": "wood frame", "stories": 1, "year_built": 1985, "v_ult": 140}
    hip, gable = {**b, "roof_shape": "hip"}, {**b, "roof_shape": "gable"}
    assert hazards.class_key(hip, "FL") != hazards.class_key(gable, "FL")
    assert hazards.hurricane(120, 0, hip, "FL")[0] < hazards.hurricane(120, 0, gable, "FL")[0]


def test_retrofit_never_raises_a_run_down_houses_repair_cost():
    # a 1935 house with 4 points of neglect and 6 ft of surge: rebuilding to today's code lowers its
    # chance of damage, so it must not raise its repair cost (it did when cost was scaled by d2 / d)
    b = {"material": "masonry", "year_built": 1935, "foundation": "slab", "stories": 1, "flood_zone": "AE", "v_ult": 131,
         "roof_shape": "gable", "upkeep_points": 4}
    for gust, depth in ((94, 6), (131, 20), (181, 9), (120, 0)):
        old = hazards.hurricane(gust, depth, b, "FL")
        new = hazards.hurricane(gust, depth, {**b, "year_built": hazards.NOW_YEAR}, "FL")
        assert new[0] < old[0] and new[2] <= old[2] + 1e-9


def test_upkeep_never_puts_repairs_below_the_water_repairs():
    b = {"material": "masonry", "year_built": 1999, "foundation": "slab", "stories": 1, "flood_zone": "AE", "v_ult": 131}
    for pts in (0, 1, 4):
        for depth in (3, 6, 11):
            loss = hazards.hurricane(94, depth, {**b, "upkeep_points": pts}, "FL")[2]
            assert hazards.water_repair_share([depth], b) <= loss + 1e-9
    worn, kept = ({**b, "upkeep_points": p} for p in (4, 0))
    assert hazards.hurricane(120, 0, kept, "FL")[2] < hazards.hurricane(120, 0, b, "FL")[2] < hazards.hurricane(120, 0, worn, "FL")[2]
