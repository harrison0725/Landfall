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
    # the Proof tab says houses near the track were damaged about as Landfall expects
    for b in EVIDENCE["track_bands"]:
        assert abs(b["found"] - b["landfall"]) <= 0.15 * max(b["found"], 20)
