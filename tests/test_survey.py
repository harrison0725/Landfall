"""Street-survey records (landfall/survey.py) and photo intake (landfall/panos.py)."""

import json

import pytest
from PIL import Image

from landfall import panos, survey


def test_structure_from_county_codes():
    assert survey.structure("15-CONCRETE BLOCK", None) == "masonry"
    assert survey.structure("30-HARDIBOARD", None) == "wood frame"
    assert survey.structure("20-FACE BRICK", None) is None  # brick can be a veneer on a wood frame
    assert survey.structure("20-FACE BRICK", "02-WOOD FRAME") == "wood frame"  # the frame code wins
    assert survey.structure("05-AVERAGE", "00-N/A") is None
    assert survey.cover("12-MODULAR METAL") == "metal" and survey.cover("03-ASPHALT") is None


def test_roof_age():
    r = {"id": "x", "yb": 1985, "roof_permits": [["2012-03-01", "county", ""], ["2019-06-10", "county", ""]]}
    a = survey.roof_age(r, today=2026)
    assert a["roof_year"] == 2019 and a["roof_years_old"] == 7
    assert survey.roof_age({"id": "x", "yb": 1985}, today=2026)["roof_years_old"] is None  # no permit: older than the records, or unpermitted
    assert survey.roof_age({"id": "x", "yb": 2018}, today=2026)["roof_years_old"] == 8  # built after the records began


def test_gainesville_records_attach_to_buildings():
    d = survey.load("gainesville")
    assert d and d["meta"]["counts"]["with_building"] > 2000
    p = next(r for r in d["parcels"] if r.get("yb") and r.get("nsi") and survey.structure(r.get("walls"), r.get("frame")))
    lon, lat = p["nsi"][0]
    rows = [{"lon": lon, "lat": lat, "year_built": 1950, "material": "steel"}, {"lon": -82.33, "lat": 29.65}]
    assert survey.attach(rows, "FL", "hurricane") == 1
    b = rows[0]
    assert b["year_built"] == p["yb"] and b["year_source"] == "county property appraiser"
    assert b["material"] == survey.structure(p.get("walls"), p.get("frame"))
    assert b["county"]["parcel"] == p["id"] and "roof_basis" in b["county"]
    assert "county" not in rows[1]  # downtown Gainesville is outside the survey area


def test_photo_table_columns(tmp_path):
    t = tmp_path / "photos.csv"
    t.write_text("Filename,Timestamp,Latitude,Longitude,Yaw\nP1.jpg,2027-01-05 10:00,29.68,-82.40,90\nbad.jpg,,,,\n")
    ph = panos.read_table(t, heading_offset=10)
    assert len(ph) == 1 and ph[0].file == "P1.jpg" and ph[0].heading == 100 and ph[0].is_pano is None
    t.write_text("file\tlat\tlon\n1.jpg\t1\t2\n")
    with pytest.raises(ValueError, match="heading"):
        panos.read_table(t)


def test_match_prefers_side_view_and_skips_plain_photos_looking_away():
    k = 1 / 111_320
    house = {"id": "h", "lon": -82.40, "lat": 29.68}
    # driving north on the street 15 m west of the house: the house is due east
    side = panos.Photo("side.jpg", "", house["lon"] - 15 * k / 0.869, house["lat"], 0.0, True)
    ahead = panos.Photo("ahead.jpg", "", house["lon"], house["lat"] - 12 * k, 0.0, True)  # house straight ahead
    away = panos.Photo("away.jpg", "", house["lon"] - 10 * k / 0.869, house["lat"], 0.0, False)  # plain photo looking north
    m = panos.match([ahead, side, away], [house], per_building=2, min_apart_m=5)
    files = [p["file"] for p in m["h"]]
    assert files[0] == "side.jpg" and "away.jpg" not in files
    assert m["h"][0]["bearing"] == 90


def test_crop_faces_the_building():
    # a panorama whose right quarter (90 deg east of a north heading) is red
    img = Image.new("RGB", (800, 400), "blue")
    img.paste((255, 0, 0), (550, 0, 650, 400))
    out = panos.crop(img, heading=0, bearing=90, is_pano=None, fov=40)
    assert out.getpixel((out.size[0] // 2, out.size[1] // 2)) == (255, 0, 0)


def test_clean_and_house_number():
    c = panos.clean({"visible": True, "material": "masonry", "stories": 2, "roof_cover": "shingle", "house_number": "4110", "evidence": "x"},
                    [{"file": "a.jpg", "time": "2027-01-05"}])
    assert c["roof_cover"] == "asphalt shingles" and c["photo_date"] == "2027-01-05"
    assert panos.number_matches(c, "4110 NW 37TH PL") is True and panos.number_matches(c, "4112 NW 37TH PL") is False
    assert panos.clean({"error": "x"}, [{"file": "a"}])["visible"] is False


def test_survey_endpoints():
    from fastapi.testclient import TestClient

    from landfall.app import app

    c = TestClient(app)
    s = c.get("/api/surveys").json()
    assert s[0]["name"] == "gainesville" and s[0]["counts"]["with_building"] > 2000
    pts = c.get("/api/surveys/gainesville/buildings").json()
    assert len(pts) == s[0]["counts"]["with_building"] and all("owner" not in json.dumps(p).lower() for p in pts[:50])
    assert c.get("/api/surveys/nowhere/buildings").status_code == 404
