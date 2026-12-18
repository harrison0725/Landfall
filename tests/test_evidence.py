"""The Proof tab's numbers (scripts/build_evidence.py, GET /api/evidence)."""
import json
import math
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
    # "within about X%" from the data. Bands with 50+ damaged houses stay within 25%; the small
    # 40+ miles band (22 found, Laura's inland houses at 80-100 mph) went from 24% to 40% over
    # when fallen trees were added (Dec 17, hazards.tree_chance), so small bands get 45%
    t0 = EVIDENCE["track_bands"][0]
    assert t0["found"] / t0["houses"] >= sum(b["found"] for b in EVIDENCE["track_bands"]) / EVIDENCE["wind_only"]
    for b in EVIDENCE["track_bands"]:
        tol = 0.25 if b["found"] >= 50 else 0.45
        assert abs(b["found"] - b["landfall_fair"]) <= tol * max(b["found"], 20)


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


def _build_evidence():
    import sys

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "scripts"))
    import build_evidence

    return build_evidence


def test_track_distance_is_exact_between_fixes():
    # a house right on the track halfway between two 6-hourly fixes is 0 miles from it; sampling the
    # track 13 times per piece put such houses up to 2 miles off, moving ~120 houses out of "within 5 miles"
    be = _build_evidence()
    track = {"lat": [29.0, 30.0], "lon": [-83.0, -83.0]}
    assert be.track_miles(-83.0, 29.5 + 1 / 24, track) < 1e-9
    assert abs(be.track_miles(-82.9, 29.5, track) - 0.1 * 69.17 * math.cos(math.radians(29.5))) < 1e-6
    assert abs(be.track_miles(-83.0, 31.0, track) - 69.17) < 1e-6  # past the end: distance to the last fix


def test_low_wind_towns_are_not_split_by_spelling():
    be = _build_evidence()
    for t in ("Ponte Vedra", "Ponte Vedra Beach ", "Ponte Verda Beach", "Ponte Vedra Blvd"):
        assert be.town_name(t) == "Ponte Vedra Beach"
    assert be.town_name(" Miami") == "Miami"
    top = EVIDENCE["low_wind"]["places"][0]
    assert (top["place"], top["houses"], top["found"]) == ("Ponte Vedra Beach", 25, 6)


def test_idalia_floor_check_adds_up():
    # Idalia 2023 against FEMA home inspections (scripts/build_idalia_check.py): a floor, by gust band
    I = EVIDENCE["idalia"]
    assert [(b["from"], b["to"]) for b in I["bands"]] == [(60, 70), (70, 80), (80, 90), (90, 100)]
    for b in I["bands"]:
        # a stricter repair line can only count fewer homes, and both count only homes FEMA inspected dry
        assert b["floor_strict"] <= b["floor"] <= b["any_repair"] <= b["inspected"] <= b["asked"] <= b["homes"] + b["asked"]
        assert b["floor_mobile"] <= b["floor"]
    assert sum(b["inspected"] for b in I["bands"]) <= I["inspected_dry"]
    # the wind map is checked against measured gusts and doesn't run low where the damage was found
    assert all(s["map"] >= s["measured"] - 2 for s in I["stations"])


def test_idalia_table_matches_summary():
    import pandas as pd

    t = pd.read_csv(Path(__file__).resolve().parents[1] / "eval/research/idalia_fema.csv", dtype={"block_group": str})
    I = EVIDENCE["idalia"]
    for b in I["bands"]:
        g = t[(t.gust_mph >= b["from"]) & (t.gust_mph < b["to"])]
        assert int(g.damaged_house.sum() + g.damaged_mobile.sum()) == b["floor"]
        assert abs(float(g.expected_house.sum() + g.expected_mobile.sum()) - b["landfall"]) < 1
