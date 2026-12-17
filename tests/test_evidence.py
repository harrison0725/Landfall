"""The Proof tab's numbers (scripts/build_evidence.py, GET /api/evidence)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from landfall.app import app

EVIDENCE = json.loads((Path(__file__).resolve().parents[1] / "landfall/history/evidence.json").read_text())


def test_evidence_served():
    r = TestClient(app).get("/api/evidence")
    assert r.status_code == 200
    assert r.json()["wind_only"] == EVIDENCE["wind_only"]


def test_bands_cover_every_wind_only_house():
    # every wind-only house falls in exactly one gust band and one distance band
    assert sum(b["houses"] for b in EVIDENCE["wind_bands"]) == EVIDENCE["wind_only"]
    assert sum(b["houses"] for b in EVIDENCE["track_bands"]) == EVIDENCE["wind_only"]
    assert sum(b["found"] for b in EVIDENCE["wind_bands"]) == sum(b["found"] for b in EVIDENCE["track_bands"])


def test_surveys_add_up_to_all_buildings():
    assert sum(s["buildings"] for s in EVIDENCE["surveys"]) == EVIDENCE["buildings"] == 7431


def test_center_line_not_spared():
    # the Proof tab's fair (held-out) numbers: houses near the track were damaged about as
    # Landfall expects when each place is scored by odds learned without it; the tab says
    # "within about X%" from the data, and today the worst band (40+ miles, 22 found) is ~24% off
    t0 = EVIDENCE["track_bands"][0]
    assert t0["found"] / t0["houses"] >= sum(b["found"] for b in EVIDENCE["track_bands"]) / EVIDENCE["wind_only"]
    for b in EVIDENCE["track_bands"]:
        assert abs(b["found"] - b["landfall_fair"]) <= 0.25 * max(b["found"], 20)


def test_fair_test_is_held_out_and_honest():
    F = EVIDENCE["fair"]
    # every place scored, adding up to every wind-only house
    assert len(F["places"]) == 7
    assert sum(p["houses"] for p in F["places"]) == EVIDENCE["wind_only"]
    assert sum(p["found"] for p in F["places"]) == F["found"]
    assert abs(sum(p["landfall_fair"] for p in F["places"]) - F["landfall_fair"]["expected"]) < 1
    assert abs(sum(b["landfall_fair"] for b in EVIDENCE["wind_bands"]) - F["landfall_fair"]["expected"]) < 1
    # held out it scores a little worse than in-sample (as it should), and still far better than plain Hazus
    assert F["site_as_is"]["logloss"] <= F["landfall_fair"]["logloss"] < F["hazus"]["logloss"]
    # total damaged houses within 10% when no place is seen; Hazus alone misses by far more
    assert abs(F["landfall_fair"]["expected"] - F["found"]) <= 0.10 * F["found"]
    assert abs(F["hazus"]["expected"] - F["found"]) > 0.25 * F["found"]
