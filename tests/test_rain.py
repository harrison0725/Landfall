import numpy as np

from landfall import rain


def test_rclipper_matches_the_published_profile():
    # NHC operational R-CLIPER (Tuleya et al. 2007): a 100-kt storm, U = 1 + 65/33
    u = 1 + (100 - 35) / 33
    tm, rm = -1.60 + 4.80 * u, 64.5 - 13.0 * u
    assert rain.rate_in_per_day(np.array([rm]), np.array([100.0]))[0] == np.float64(tm).round(6) or abs(rain.rate_in_per_day(np.array([rm]), np.array([100.0]))[0] - tm) < 1e-6
    r = rain.rate_in_per_day(np.array([0.0, rm, 200.0, 600.0]), np.array([100.0] * 4))
    assert r[1] > r[0] and r[1] > r[2] > 0 and r[3] == 0
    assert rain.rate_in_per_day(np.array([50.0]), np.array([30.0]))[0] == 0  # weaker than a tropical storm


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
