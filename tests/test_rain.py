import numpy as np

from landfall import rain


def test_rclipper_matches_the_published_profile():
    # NHC operational R-CLIPER (Tuleya et al. 2007): a 100-kt storm, U = 1 + 65/33
    u = 1 + (100 - 35) / 33
    tm, rm = -1.60 + 4.80 * u, 64.5 - 13.0 * u
    assert rain.rate_in_per_day(np.array([rm]), np.array([100.0]))[0] == np.float64(tm).round(6) or abs(rain.rate_in_per_day(np.array([rm]), np.array([100.0]))[0] - tm) < 1e-6
    r = rain.rate_in_per_day(np.array([0.0, rm, 200.0, 600.0]), np.array([100.0] * 4))
    assert r[1] > r[0] and r[1] > r[2] > 0 and r[3] == 0
    # like NHC's, it keeps raining as a storm weakens inland: less than a tropical storm, not nothing
    assert 0 < rain.rate_in_per_day(np.array([50.0]), np.array([30.0]))[0] < rain.rate_in_per_day(np.array([50.0]), np.array([45.0]))[0]


def test_runoff_tr55():
    # TR-55 worked numbers: CN 80, 5 in of rain -> about 2.89 in of runoff
    assert abs(rain.runoff_in(5.0, 80) - 2.89) < 0.02
    assert rain.runoff_in(0.3, 80) == 0


def test_standing_water_fills_lowest_first():
    zs = np.sort(np.array([0.0] * 10 + [10.0] * 90))
    # 1 inch over 100 cells = 100/12 ft-cells, all in the 10 low cells: 0.83 ft deep there
    assert rain.standing_ft((0.0, zs), 1.0) == 0.8
    assert rain.standing_ft((10.0, zs), 1.0) == 0.0
    assert rain.standing_ft((0.0, zs), 0.0) == 0.0


def test_atlas14_cache_round_trip(tmp_path, monkeypatch):
    """Saved rain tables read back with return periods as numbers (JSON keeps keys as text)."""
    import json

    path = tmp_path / "atlas14.json"
    path.write_text(json.dumps({"29.64,-82.34": {"24-hr": {"2": 4.16, "5": 5.02, "10": 5.86, "100": 9.74}}}))
    monkeypatch.setattr(rain, "CACHE", path)
    monkeypatch.setattr(rain, "_mem", {})
    assert rain.design_rain(-82.3431, 29.6414) == 5.02
    assert rain.return_years(-82.3431, 29.6414, 6.0) == 10


def test_soil_changes_runoff():
    """Sand (group A) soaks up far more than clay or a high water table (D); TR-55 Table 2-2a."""
    b = {"green": "some trees or lawn"}
    sand = rain.runoff_mix(8.0, rain.curve_numbers(b, {"A": 1.0}))
    wet = rain.runoff_mix(8.0, rain.curve_numbers(b, {"D": 1.0}))
    half = rain.runoff_mix(8.0, rain.curve_numbers(b, {"A": 0.5, "D": 0.5}))
    assert sand < wet and abs(half - (sand + wet) / 2) < 1e-9
    assert rain.curve_numbers({"green": "little green (pavement)"}, None) == [(1.0, 94.0)]  # no soil data: group C
