import datetime as dt

import numpy as np
import pytest
from fastapi.testclient import TestClient

from landfall import timeline
from landfall.app import app


def test_country_list_and_losses():
    names = {c["iso3"]: c["name"] for c in timeline.countries()}
    assert names["PHL"] == "Philippines" and "USA" in names
    d = timeline.country("PHL")
    assert d["events"] and all(e["from"] <= f["from"] for e, f in zip(d["events"], d["events"][1:]))
    y2013 = next(y for y in d["years"] if y["year"] == 2013)  # Haiyan
    assert y2013["damages"]["storm"] > 5e9
    with pytest.raises(KeyError):
        timeline.country("XXX")


def test_us_events_join_noaa_costs():
    d = timeline.country("USA")
    ian = next(e for e in d["events"] if e["name"] == "Hurricane Ian")
    assert ian["source"] == "GDACS + NOAA" and ian["cost"] > 1e11 and ian["measurable"]
    katrina = next(e for e in d["events"] if e["name"] == "Hurricane Katrina")
    assert katrina["source"] == "NOAA" and not katrina["measurable"]  # before the night-lights satellite
    assert any(e["kind"] == "winter" for e in d["events"])


def test_storm_names_by_ocean():
    assert timeline._plain_name({"type": "TC", "eventname": "HAIYAN-13", "lon": 125.0}, "PHL") == "Typhoon Haiyan"
    assert timeline._plain_name({"type": "TC", "eventname": "IAN-22", "lon": -82.0}, "USA") == "Hurricane Ian"
    assert timeline._plain_name({"type": "EQ", "severity": "Magnitude 7.8M, Depth:17km"}, "TUR") == "Magnitude 7.8 earthquake"


def _fake_event(monkeypatch, nightly):
    """A square of 40x40 lit places; nightly(day offset from the start) gives the share that goes dark."""
    ev = {"id": "TC1", "type": "TC", "eventid": 1, "episode": 1, "from": "2020-09-01", "to": "2020-09-02",
          "lat": 10.0, "lon": 120.0, "iso3": ["PHL"]}
    ring = [[119.9, 9.9], [120.1, 9.9], [120.1, 10.1], [119.9, 10.1], [119.9, 9.9]]
    monkeypatch.setattr(timeline, "_region", lambda e: ([ring], "test zone"))
    monkeypatch.setattr(timeline, "_countries", lambda: {"PHL": [[[119, 9], [121, 9], [121, 11], [119, 11], [119, 9]]]})
    start = dt.date(2020, 9, 1)

    def lights(day, bbox, size):
        k = (day - start).days
        img = np.full((size[1], size[0]), 10.0)
        share = nightly(k)
        n = int(round(share * img.size))
        img.flat[:n] = 1.0
        return img

    monkeypatch.setattr(timeline, "_lights", lights)
    return ev


def test_lights_back_after_outage(monkeypatch):
    # 70% dark on the night after, fading out over five weeks
    ev = _fake_event(monkeypatch, lambda k: 0.0 if k < 1 else max(0.0, 0.7 * (1 - (k - 1) / 35)))
    r = timeline._measure(ev, "PHL")
    assert r["status"] == "back" and 0.6 < r["worst"] < 0.8
    assert 21 <= r["days_back"] <= 35  # 80% of the outage gone by day 29
    assert r["final"]


def test_lights_barely_dip(monkeypatch):
    ev = _fake_event(monkeypatch, lambda k: 0.05 if k in (1, 2) else 0.0)
    assert timeline._measure(ev, "PHL")["status"] == "barely"


def test_lights_not_back(monkeypatch):
    ev = _fake_event(monkeypatch, lambda k: 0.0 if k < 1 else 0.6)
    r = timeline._measure(ev, "PHL")
    assert r["status"] == "not_back" and r["days_back"] is None and r["watched_days"] >= 700


def test_kinds_without_lights_are_not_measured():
    r = timeline._measure({"id": "DR1", "type": "DR", "from": "2020-01-01", "to": "2020-06-01"}, "PHL")
    assert r["status"] == "not_measured"


def test_api():
    c = TestClient(app)
    assert any(x["iso3"] == "JPN" for x in c.get("/api/timeline/countries").json()["countries"])
    assert c.get("/api/timeline/ZZZ").status_code == 404
    assert c.get("/api/timeline/USA/recovery/NOPE1").status_code == 404


def test_us_list_includes_territories():
    maria = next(e for e in timeline.country("USA")["events"] if e["name"] == "Hurricane Maria")
    assert maria["where"] == "PRI" and maria["cost"] > 5e10 and maria["measurable"]
