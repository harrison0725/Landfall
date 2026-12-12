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
