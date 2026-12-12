from landfall import odds


def test_lookup_drops_factors_until_enough_look_alikes():
    past = [{"year_built": 1960, "material": "wood frame", "foundation": "slab", "green": "mostly trees", "damaged": 1, "severe": 0}] * 5
    past += [{"year_built": 1965, "material": "wood frame", "foundation": "piers", "green": "mostly trees", "damaged": 0, "severe": 0}] * 20
    member = {"year_built": 1950, "material": "wood frame", "foundation": "slab", "green": "mostly trees"}
    got = odds.lookup(member, past, "FL", "hurricane")
    # only 5 match on everything, so foundation and green drop off: age + material match all 25
    assert got["look_alikes"] == 25 and got["matched_on"] == ["age", "material"]
    assert got["chance_damaged"] == 0.2
    lo, hi = got["chance_damaged_90pct"]
    assert lo < 0.2 < hi


def test_wilson_bounds():
    assert odds.wilson(0, 0) == (0.0, 1.0)
    lo, hi = odds.wilson(10, 100)
    assert 0.05 < lo < 0.1 < hi < 0.17


def test_green_label():
    assert odds.green_label(0.5, 0.0) == "mostly trees"
    assert odds.green_label(0.05, 0.05).startswith("little green")
    assert odds.green_label(0.2, 0.1) == "some trees or lawn"


def test_history_files_load():
    assert len(odds.history("hurricane")) == 771
    assert len(odds.history("wildfire")) > 30000
    assert odds.history("earthquake") == []


def test_spacing_labels_and_wildfire_lookup_match_on_spacing():
    from landfall import odds

    # three houses 10 m apart in a row and one 60 m off: the last stands alone
    m = 1 / 111320
    pts = [(0.0, 0.0), (10 * m, 0.0), (20 * m, 0.0), (80 * m, 0.0)]
    assert odds.spacing_labels(pts) == [odds.SPACING[0]] * 3 + [odds.SPACING[1]]
    past = ([{"year_built": 1950, "spacing": odds.SPACING[0], "damaged": 1, "severe": 1}] * 20
            + [{"year_built": 1950, "spacing": odds.SPACING[1], "damaged": 0, "severe": 0}] * 20)
    close = odds.lookup({"year_built": 1950, "spacing": odds.SPACING[0]}, past, "CA", "wildfire")
    apart = odds.lookup({"year_built": 1950, "spacing": odds.SPACING[1]}, past, "CA", "wildfire")
    assert close["chance_damaged"] == 1.0 and apart["chance_damaged"] == 0.0
    assert "spacing" in close["matched_on"]
