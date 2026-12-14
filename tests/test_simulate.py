import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from landfall import hazards, simulate
from landfall.app import app

RING = [[-83.04, 29.13], [-83.03, 29.13], [-83.03, 29.14], [-83.04, 29.14], [-83.04, 29.13]]


def _house(lon, lat, **kw):
    b = {"lon": lon, "lat": lat, "year_built": 1985, "material": "wood frame", "foundation": "slab", "stories": 1, "flood_zone": "AE",
         "value": 200000, "v_ult": 150.0, "seismic": None, "green": "lawn or grass", "surge": [2, 4, 7, 10, 13], "code_era": "x"}
    b.update(kw)
    return b


@pytest.fixture
def town(monkeypatch):
    """A row of houses running east from the square's corner, a quarter mile apart, instead of the national inventory."""
    rows = [_house(-83.04 + k * 0.004, 29.135) for k in range(3)]
    monkeypatch.setattr(simulate.odds, "buildings_in", lambda ring, kind="hurricane": {"state": "FL", "buildings": [dict(r) for r in rows],
                                                                                      "site": {"surge_checked": True}})
    simulate._CACHE.clear()
    monkeypatch.setattr(simulate.rain, "atlas14", lambda lon, lat: None)  # no rain flooding unless a test sets it up
    monkeypatch.setattr(simulate.rain, "soil_groups", lambda rings: None)
    monkeypatch.setattr(simulate, "basin_dem", lambda bbox: None)
    return rows


def _sq(**kw):
    return [{"label": "Sec 1", "polygon": RING, **kw}]


def test_stronger_hurricane_does_more_damage(town):
    path = lambda mph: [{"lon": -83.3, "lat": 28.7, "mph": mph}, {"lon": -83.035, "lat": 29.135, "mph": mph}, {"lon": -82.9, "lat": 29.5, "mph": mph}]
    weak = simulate.run({"kind": "hurricane", "path": path(80), "squares": _sq()})
    strong = simulate.run({"kind": "hurricane", "path": path(180), "squares": _sq()})
    assert strong["expected_damaged"] > weak["expected_damaged"]
    assert strong["strongest"]["gust_mph"] > weak["strongest"]["gust_mph"]
    assert weak["buildings"] == 3 and len(weak["points"]) == 3


def test_hurricane_weakening_on_the_way_in_matters(town):
    # same track; the one that drops from 190 to 90 mph before it reaches the houses does less
    track = lambda a, b: [{"lon": -83.4, "lat": 28.6, "mph": a}, {"lon": -83.035, "lat": 29.135, "mph": b}]
    held = simulate.run({"kind": "hurricane", "path": track(190, 190), "squares": _sq()})
    faded = simulate.run({"kind": "hurricane", "path": track(190, 90), "squares": _sq()})
    assert faded["strongest"]["gust_mph"] < held["strongest"]["gust_mph"]


def test_tornado_only_hits_inside_its_path(town):
    # a narrow north-south path through the first house only
    r = simulate.run({"kind": "tornado", "path": [{"lon": -83.04, "lat": 29.12, "mph": 190, "width_yd": 200},
                                                  {"lon": -83.04, "lat": 29.15, "mph": 190, "width_yd": 200}], "squares": _sq()})
    hit = [p for p in r["points"] if not p["hit"].get("outside")]
    assert len(hit) == 1 and hit[0]["chance_damaged"] > 0.5
    assert all(p["chance_damaged"] == 0 for p in r["points"] if p["hit"].get("outside"))


def test_tornado_wind_falls_from_center_to_edge():
    g = [simulate.tornado_gust(190, u) for u in (0, 0.1, 0.4, 0.9, 1.0)]
    assert g[0] == 190 and g == sorted(g, reverse=True) and g[-1] < 65
    assert simulate.tornado_gust(190, 1.2) == 0


def test_earthquake_shaking_fades_with_distance(town):
    near = simulate.run({"kind": "earthquake", "path": [{"lon": -83.04, "lat": 29.135}], "magnitude": 7.0, "squares": _sq()})
    pga = [p["hit"]["pga_g"] for p in near["points"]]
    assert pga == sorted(pga, reverse=True)
    bigger = simulate.run({"kind": "earthquake", "path": [{"lon": -83.04, "lat": 29.135}], "magnitude": 7.8, "squares": _sq()})
    assert bigger["expected_damaged"] > near["expected_damaged"]


def test_bssa14_pga_is_sensible():
    # M7 at 10 km on firm soil: a few tenths of a g; rock shakes less than soft soil
    import numpy as np

    p = float(simulate.bssa14_pga(7.0, np.array([10.0]), 400)[0])
    assert 0.2 < p < 0.45
    assert simulate.bssa14_pga(7.0, np.array([10.0]), 760)[0] < simulate.bssa14_pga(7.0, np.array([10.0]), 250)[0]
    assert math.isclose(simulate.mmi_of(hazards._pga_for_mmi(8)), 8, abs_tol=0.1)


def test_flood_fills_low_ground_only(town, monkeypatch):
    # water 4 ft deep at a spot 5 ft up: the house at 3 ft gets 6 ft, the one at 12 ft stays dry
    heights = {(-83.04, 29.135): 3.0, (-83.036, 29.135): 7.0, (-83.032, 29.135): 12.0, (-83.035, 29.134): 5.0}
    monkeypatch.setattr(simulate, "ground_ft", lambda pts: [heights[(round(x, 3), round(y, 3))] for x, y in pts])
    r = simulate.run({"kind": "flood", "path": [{"lon": -83.035, "lat": 29.134, "depth_ft": 4}], "reach_mi": 2, "squares": _sq()})
    water = [p["hit"]["water_ft"] for p in r["points"]]
    assert water == [6.0, 2.0, 0.0]
    assert r["points"][2]["chance_damaged"] == 0 and r["points"][0]["chance_damaged"] > 0


def test_buildings_left_out_are_not_tested(town):
    r = simulate.run({"kind": "earthquake", "path": [{"lon": -83.04, "lat": 29.135}], "squares": _sq(skip=[[-83.04, 29.135]])})
    assert r["buildings"] == 2


def test_bad_requests_say_what_is_missing():
    with pytest.raises(ValueError, match="two spots"):
        simulate.clean({"kind": "hurricane", "path": [{"lon": -83, "lat": 29}], "squares": _sq()})
    with pytest.raises(ValueError, match="square"):
        simulate.clean({"kind": "earthquake", "path": [{"lon": -83, "lat": 29}], "squares": []})
    with pytest.raises(ValueError):
        simulate.clean({"kind": "wildfire", "path": [], "squares": _sq()})


def test_api_runs_and_reports_errors_plainly(town):
    c = TestClient(app)
    r = c.post("/api/sim/run", json={"kind": "tornado", "path": [{"lon": -83.04, "lat": 29.12}], "squares": _sq()})
    assert r.status_code == 400 and "two spots" in r.json()["detail"]
    r = c.post("/api/sim/buildings", json={"label": "Sec 1", "polygons": [RING]})
    assert r.status_code == 200 and r.json()["buildings"] == 3
    r = c.post("/api/sim/run", json={"kind": "earthquake", "path": [{"lon": -83.04, "lat": 29.135}], "squares": _sq()})
    assert r.status_code == 200 and "buildings you picked" in r.json()["summary"]
    assert not any(k.startswith("_") for p in r.json()["points"] for k in p)


def test_helene_replay_matches_gauge_and_survey():
    from landfall import simulate

    d = simulate.helene_replay()
    # NOAA gauge 8727520 peak, the night of Sep 26-27, 2024
    assert d["peak"]["ft"] == pytest.approx(10.84, abs=0.01)
    assert d["peak"]["at"].startswith("2024-09-27 04:42")
    assert len(d["buildings"]) == 771
    assert sum(b["damage"] >= 2 for b in d["buildings"]) == 209
    # landfall (NHC best track) falls inside the replay window, and before the peak water
    assert 0 < d["landfall"]["h"] < d["hours"]
    b = next(b for b in d["buildings"] if b["inside_h"] is not None)
    assert b["inside_h"] >= b["wet_h"]
    # edge-of-water ground never counts as wet below the normal high tide
    assert all(b["wet_ft"] is None or b["wet_ft"] >= d["high_tide_ft"] for b in d["buildings"])


def test_picking_a_year_built_reruns_on_those_years(town):
    path = [{"lon": -83.3, "lat": 28.7, "mph": 150}, {"lon": -83.035, "lat": 29.135, "mph": 150}, {"lon": -82.9, "lat": 29.5, "mph": 150}]
    real = simulate.run({"kind": "hurricane", "path": path, "squares": _sq()})
    old = simulate.run({"kind": "hurricane", "path": path, "squares": _sq(), "built_year": 1960})
    new = simulate.run({"kind": "hurricane", "path": path, "squares": _sq(), "built_year": 2020})
    assert all(p["year_built"] == 2020 and p["year_source"] == "your pick" for p in new["points"])
    assert new["as_built"]["expected_damaged"] == real["expected_damaged"] == old["as_built"]["expected_damaged"]
    assert new["expected_badly"] < old["expected_badly"]  # today's code holds up better than pre-1976 buildings
    assert "built_year" not in real
    assert simulate.clean({"kind": "hurricane", "path": path, "squares": _sq(), "built_year": 1500})["built_year"] == 1900


def test_seaward_points_to_open_water():
    # Miami Beach faces east, Cedar Key and Fort Myers Beach face the Gulf (south to southwest)
    s = simulate.seaward(np.array([-80.13, -83.035, -81.95]), np.array([25.79, 29.137, 26.45]))
    assert s[0][0] > 0.9
    assert s[1][1] < -0.8 and s[2][1] < -0.8


def test_surge_needs_wind_blowing_in_off_the_water():
    assert simulate.onshore_share(np.array([1.0]))[0] == 1.0
    assert simulate.onshore_share(np.array([-0.5]))[0] == 0.0
    assert 0 < simulate.onshore_share(np.array([0.0]))[0] < 0.5


def test_predicted_hurricane_holds_over_water_and_fades_over_land():
    path = [{"lon": -85, "lat": 27.5}, {"lon": -83.6, "lat": 29.2}, {"lon": -83.3, "lat": 30.0}, {"lon": -83.0, "lat": 31.0}, {"lon": -82.5, "lat": 32.5}]
    d = simulate.predict({"kind": "hurricane", "start_mph": 150, "path": path})
    assert d["mph"][:2] == [150, 150]  # still over the Gulf
    assert d["mph"][2] < 150 and d["mph"][4] < d["mph"][3] < d["mph"][2]  # weaker the farther inland
    assert d["land"][:2] == [False, False] and all(d["land"][2:])
    slow = simulate.predict({"kind": "hurricane", "start_mph": 150, "path": path, "forward_mph": 6})
    assert slow["mph"][3] < d["mph"][3]  # a slow storm spends longer over land


def test_on_land():
    assert simulate.on_land(-82.32, 29.65) and simulate.on_land(-80.3, 25.8)  # Gainesville, Miami
    assert not simulate.on_land(-84.0, 28.5) and not simulate.on_land(-79.5, 25.8)  # Gulf, Atlantic


def test_hurricane_track_has_its_size():
    path = [{"lon": -85, "lat": 27.5, "mph": 150}, {"lon": -83.0, "lat": 31.0, "mph": 80}]
    track = simulate.hurricane_field(path, 14, "average", np.array([-83.03]), np.array([29.14]))[3]
    first, last = track[0], track[-1]
    assert 0 < first["eye_mi"] < first["r74_mi"] < first["r39_mi"]
    assert last["r74_mi"] < first["r74_mi"]  # weaker storm, smaller hurricane-force area
    big = simulate.hurricane_field(path, 14, "large", np.array([-83.03]), np.array([29.14]))[3][0]
    assert big["r74_mi"] > first["r74_mi"]


def test_range_squares_cover_the_storms_reach_not_just_its_line():
    path = [{"lon": -84.8, "lat": 27.6, "mph": 150}, {"lon": -83.03, "lat": 29.14, "mph": 140}, {"lon": -82.6, "lat": 30.3, "mph": 95}]
    d = simulate.range_squares({"kind": "hurricane", "path": path, "forward_mph": 14, "size": "average"})
    reach = max(d["reach_mi"])
    assert 40 < reach < 80
    miles = [q["miles"] for q in d["squares"]]
    assert all(m <= reach + 1 for m in miles)
    first = miles[:24]
    assert min(first) < 5 and max(first) > reach / 2  # the first squares tried span the range
    weak = simulate.range_squares({"kind": "hurricane", "path": [{**p, "mph": 60} for p in path]})
    assert weak["squares"] == [] and max(weak["reach_mi"]) == 0  # never hurricane force
    t = simulate.range_squares({"kind": "tornado", "path": [{"lon": -83.055, "lat": 29.128, "mph": 150, "width_yd": 400}, {"lon": -83.02, "lat": 29.146, "mph": 150, "width_yd": 400}]})
    assert t["squares"] and all(q["miles"] <= 1 for q in t["squares"])


def test_range_pick_counts_buildings_per_cell(monkeypatch):
    # one structure-inventory call per 0.1-degree cell, squares in order, stops at the number wanted
    calls = []

    def fake_query(box, timeout=60):
        calls.append(box)
        w, s, e, n = box
        # a building in the middle of every cell's south-west square mile only
        return [{"x": w + 0.02 + 0.008, "y": s + 0.02 + 0.007}]

    monkeypatch.setattr("landfall.structures._query", fake_query)
    simulate._cell_points.cache_clear()
    path = [{"lon": -84.8, "lat": 27.6, "mph": 150}, {"lon": -83.03, "lat": 29.14, "mph": 140}, {"lon": -82.6, "lat": 30.3, "mph": 95}]
    d = simulate.range_squares({"kind": "hurricane", "path": path, "forward_mph": 14, "pick": 5})
    assert 0 < len(d["squares"]) <= 5 and all(q["count"] == 1 for q in d["squares"])
    assert len(calls) <= d["checked"]  # far fewer calls than squares checked
    assert "box" not in d["squares"][0]
    simulate._cell_points.cache_clear()


def test_what_if_and_2050_in_the_simulation(monkeypatch):
    rows = [{"lon": -83.035, "lat": 29.138, "year_built": 1970, "code_era": "x", "material": "wood", "foundation": "slab", "stories": 1,
             "flood_zone": "AE", "value": 200000, "v_ult": 150.0, "seismic": None, "green": "lawn or grass", "surge": [6, 9, 12, 15, 18]}] * 5
    monkeypatch.setattr(simulate, "square_all", lambda rings: {"state": "FL", "buildings": [dict(r) for r in rows], "site": {"surge_checked": True}})
    monkeypatch.setattr(simulate.rain, "atlas14", lambda lon, lat: None)  # wind and surge only
    x, y = -83.0353, 29.1379
    ring = [[x - 0.008, y - 0.007], [x + 0.008, y - 0.007], [x + 0.008, y + 0.007], [x - 0.008, y + 0.007], [x - 0.008, y - 0.007]]
    body = {"kind": "hurricane", "path": [{"lon": -84.0, "lat": 28.4, "mph": 130}, {"lon": -82.6, "lat": 30.3, "mph": 90}], "squares": [{"label": "a", "polygons": [ring]}]}
    base = simulate.run(body)
    strong = simulate.run({**body, "what_if": ["hip", "metal", "shutters", "code"]})
    assert strong["expected_damaged"] < base["expected_damaged"] and strong["as_built"]["expected_damaged"] == base["expected_damaged"]
    hot = simulate.run({**body, "climate_2050": True})
    assert hot["expected_damaged"] >= base["expected_damaged"] and hot["rise_ft"] > 0
    q = simulate.run({**body, "kind": "earthquake", "what_if": ["hip"], "climate_2050": True})
    assert "as_built" not in q  # neither applies to an earthquake


def test_one_building_moment_by_moment_ends_where_the_run_does(town):
    path = [{"lon": -83.3, "lat": 28.7, "mph": 150}, {"lon": -83.035, "lat": 29.135, "mph": 140}, {"lon": -82.9, "lat": 29.5, "mph": 100}]
    body = {"kind": "hurricane", "path": path, "squares": _sq()}
    r = simulate.run(body)
    for p in r["points"]:
        st = simulate.building_story({**body, "building": {"square": 0, "lon": p["lon"], "lat": p["lat"]}})
        s = st["steps"]
        assert st["unit"] == "hours" and 10 < len(s) <= simulate.STORY_STEPS + 3
        assert [x["t"] for x in s] == sorted(x["t"] for x in s)
        assert all(a["damaged"] <= b["damaged"] for a, b in zip(s, s[1:]))  # damage done stays done
        assert max(x["gust_mph"] for x in s) == pytest.approx(p["hit"]["gust_mph"], abs=2)
        assert s[-1]["damaged"] == pytest.approx(p["chance_damaged"], abs=0.02)
        assert s[0]["damaged"] < s[-1]["damaged"]
    # started right over the town (Cedar Key), the town isn't left in the calm eye, and its story
    # still begins before any damage
    near = [{"lon": -83.035, "lat": 29.135, "mph": 150}, {"lon": -83.0, "lat": 29.05, "mph": 140}]
    b0 = {"kind": "hurricane", "path": near, "squares": _sq()}
    p = simulate.run(b0)["points"][0]
    assert p["hit"]["gust_mph"] > 120
    s = simulate.building_story({**b0, "building": {"square": 0, "lon": p["lon"], "lat": p["lat"]}})["steps"]
    assert s[0]["damaged"] == 0 and s[0]["gust_mph"] == 0 and s[-1]["damaged"] > 0.2


def test_one_building_in_a_tornado(town):
    path = [{"lon": -83.04, "lat": 29.12, "mph": 190, "width_yd": 200}, {"lon": -83.04, "lat": 29.15, "mph": 190, "width_yd": 200}]
    body = {"kind": "tornado", "path": path, "squares": _sq()}
    r = simulate.run(body)
    p = next(q for q in r["points"] if not q["hit"].get("outside"))
    st = simulate.building_story({**body, "building": {"square": 0, "lon": p["lon"], "lat": p["lat"]}})
    assert st["steps"][0]["damaged"] == 0 and st["steps"][-1]["damaged"] == pytest.approx(p["chance_damaged"], abs=0.02)
    # drawn starting right on the building: hit, and its story still begins before any damage
    on = {**body, "path": [{**path[0], "lon": p["lon"], "lat": p["lat"]}, {**path[1], "lon": p["lon"] + 0.03}]}
    s = simulate.building_story({**on, "building": {"square": 0, "lon": p["lon"], "lat": p["lat"]}})["steps"]
    assert s[0]["damaged"] == 0 and s[0]["gust_mph"] == 0 and s[-1]["damaged"] > 0.5
    with pytest.raises(ValueError):
        simulate.building_story({**body, "building": {"square": 0, "lon": -80.0, "lat": 29.0}})


def test_one_building_before_after_and_built_differently(town, monkeypatch):
    monkeypatch.setattr(simulate, "square_all", lambda rings: {"state": "FL", "buildings": [dict(r) for r in town], "site": {"surge_checked": True}})
    path = [{"lon": -83.3, "lat": 28.7, "mph": 150}, {"lon": -83.035, "lat": 29.135, "mph": 140}, {"lon": -82.9, "lat": 29.5, "mph": 100}]
    b = town[1]
    one = simulate.one_building({"kind": "hurricane", "path": path, "at": {"lon": b["lon"] + 0.0002, "lat": b["lat"]}})
    assert one["before"]["lon"] == b["lon"] and one["changed"] is None
    after = one["after"]["point"]
    assert 0 < after["chance_damaged"] <= 1 and one["after"]["story"]["steps"][-1]["damaged"] == pytest.approx(after["chance_damaged"], abs=0.02)
    # the same building with shutters and a hip roof does better, and only it is tested
    alt = simulate.one_building({"kind": "hurricane", "path": path, "at": {"lon": b["lon"], "lat": b["lat"]}, "what_if": ["hip", "shutters"]})
    assert alt["changed"]["point"]["chance_damaged"] < alt["after"]["point"]["chance_damaged"]
    assert alt["after"]["point"]["chance_damaged"] == pytest.approx(after["chance_damaged"])
    with pytest.raises(LookupError):
        simulate.one_building({"kind": "hurricane", "path": path, "at": {"lon": b["lon"] + 0.01, "lat": b["lat"] + 0.01}})


def test_storm_started_over_a_building_still_hits_it():
    # a 150 mph hurricane drawn starting right over a town: the town isn't left in the calm eye
    path = [{"lon": -82.3427, "lat": 29.648, "mph": 150}, {"lon": -82.33, "lat": 29.55, "mph": 130}]
    gust = simulate.hurricane_field(path, 13.6, "average", np.array([-82.3427]), np.array([29.648]))[0]
    assert gust[0] > 120



def test_rain_flooding_fills_the_low_spots(town, monkeypatch):
    # a slow hurricane parked over the town drops a lot of rain; drains carry a 7-inch day. The
    # middle house sits in a closed dip 6 ft deep on top of a low rise: the runoff the drains can't
    # carry fills the dip (never past where it spills); the houses on the rise stay dry
    from landfall import drainage, rain

    monkeypatch.setattr(rain, "atlas14", lambda lon, lat: {"24-hr": {5: 7.0}})
    monkeypatch.setattr(drainage, "_cache", drainage.OrderedDict())

    def dem(bbox):
        w, s_, e, n = bbox
        gw = gh = 160
        xs = np.linspace(w, e, gw)[None, :].repeat(gh, 0)
        ys = np.linspace(n, s_, gh)[:, None].repeat(gw, 1)
        r_m = np.hypot((xs - (-83.036)) * 96000, (ys - 29.135) * 111000)
        z = 60 - 0.005 * r_m - 6 * np.exp(-(((xs - (-83.036)) * 96000) ** 2 + ((ys - 29.135) * 111000) ** 2) / (2 * 60.0 ** 2))
        return {"z": z, "bbox": bbox, "cell_m": (e - w) * 96000 / gw}

    monkeypatch.setattr(simulate, "basin_dem", dem)
    path = [{"lon": -83.6, "lat": 28.6, "mph": 110}, {"lon": -82.9, "lat": 29.3, "mph": 100}, {"lon": -82.3, "lat": 29.9, "mph": 70}]
    r = simulate.run({"kind": "hurricane", "path": path, "forward_mph": 4, "squares": _sq()})
    by = sorted(r["points"], key=lambda p: p["lon"])
    assert all(p["hit"]["rain_in"] > 10 for p in by)  # slow and close: well over the 7-inch design day
    assert by[1]["hit"]["water_ft"] > 1 and by[1]["hit"].get("water_from") == "rain" and by[1]["hit"]["rain_water"] == "dip"
    assert by[1]["hit"]["water_ft"] <= 6.1  # a dip holds water only up to where it spills
    # the houses on the rise get no rain water (a little sea water at most: the fake town sits by the coast)
    assert all(p["hit"].get("water_from") != "rain" and not p["hit"].get("rain_water") for p in (by[0], by[2]))
    # its story: the water comes up as the rain adds up
    st = simulate.building_story({"kind": "hurricane", "path": path, "forward_mph": 4, "squares": _sq(), "building": {"square": 0, "lon": by[1]["lon"], "lat": by[1]["lat"]}})
    w = [q["water_ft"] for q in st["steps"]]
    assert w[0] == 0 and max(w) == pytest.approx(by[1]["hit"]["water_ft"], abs=0.3) and w == sorted(w)


def test_surge_share_grows_with_onshore_wind_and_needs_storm_wind():
    from landfall import climate

    assert climate.surge_share(5000, 30) == 0  # below tropical-storm wind at the place: no surge
    low, high = climate.surge_share(500, 60), climate.surge_share(2500, 90)
    assert 0 < low < high < 1
    arr = climate.surge_share(np.array([0, 2500]), np.array([20, 90]))
    assert arr[0] == 0 and abs(arr[1] - high) < 1e-9
    assert climate.surge_from_share(0.5, 14) == 7 and climate.surge_from_share(0.5, 0) == 0


def test_hurricane_field_reports_onshore_wind_parts():
    # a big storm coming in from the Gulf past Cedar Key: the wind there blows in off the water for hours
    path = [{"lon": -84.6, "lat": 27.5, "mph": 140}, {"lon": -83.6, "lat": 29.9, "mph": 130}, {"lon": -83.0, "lat": 31.0, "mph": 70}]
    parts: dict = {}
    share = simulate.hurricane_field(path, 18, "large", np.array([-83.03]), np.array([29.14]), parts=parts)[1]
    assert parts["on12_kt2"][0] > 1000 and parts["local_kt"][0] > 64
    assert 0.3 < share[0] < 1.0


def test_one_point_flood_slopes_down_the_river(town, monkeypatch):
    # a valley falling 20 ft a mile to the east with a river down its middle (29.135): a house a
    # quarter mile upstream of the click gets about 5 ft more water than a flat fill, one
    # a quarter mile downstream about 5 ft less
    from landfall import river

    def dem(bbox):
        w, s_, e, n = bbox
        gw, gh = 300, 260
        xs = np.linspace(w, e, gw)[None, :].repeat(gh, 0)
        ys = np.linspace(n, s_, gh)[:, None].repeat(gw, 1)
        east_mi = (xs - (-83.036)) * 69.17 * math.cos(math.radians(29.135))
        z = 100 - 20 * east_mi + 30 * np.abs(ys - 29.135) * 69.17
        return {"z": z, "bbox": bbox, "cell_m": (e - w) * 96000 / gw}

    monkeypatch.setattr(simulate, "basin_dem", dem)
    heights = {(-83.04, 29.135): 101.0, (-83.036, 29.135): 100.0, (-83.032, 29.135): 99.0}
    monkeypatch.setattr(simulate, "ground_ft", lambda pts: [heights.get((round(x, 3), round(y, 3)), 100.0) for x, y in pts])
    r = simulate.run({"kind": "flood", "path": [{"lon": -83.036, "lat": 29.135, "depth_ft": 6}], "reach_mi": 2, "squares": _sq()})
    water = [p["hit"]["water_ft"] for p in r["points"]]
    flat = [5.0, 6.0, 7.0]
    assert water[0] > flat[0] + 3 and water[2] < flat[2] - 3 and abs(water[1] - 6) < 1
    assert any("follows the river" in n for n in r["notes"])
    assert river.UPSTREAM in ("mirror", "branch")


def test_ground_heights_fall_back_to_terrain_tiles(monkeypatch):
    # the USGS image service times out: the same heights come from the open terrain tiles,
    # here a flat 100 m everywhere
    import io

    import requests
    from PIL import Image

    rgb = np.zeros((256, 256, 3), dtype=np.uint8)
    rgb[..., 0], rgb[..., 1] = (32768 + 100) // 256, (32768 + 100) % 256
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    asked = []

    class R:
        def __init__(self, url):
            self.url, self.content = url, buf.getvalue()

        def raise_for_status(self):
            if "exportImage" in self.url:
                raise requests.HTTPError("504 Gateway Time-out")

    def get(url, params=None, timeout=None):
        asked.append(url)
        return R(url)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr("time.sleep", lambda s: None)
    d = simulate.basin_dem((-83.06, 29.12, -83.02, 29.16))
    assert d is not None and d["z"].shape[0] > 100
    assert np.allclose(d["z"], 100 / 0.3048)
    assert sum("exportImage" in u for u in asked) == 2 and any("terrarium" in u for u in asked)
