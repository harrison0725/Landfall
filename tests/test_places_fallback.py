import json

from landfall import places

PHOTON = {"features": [{"geometry": {"coordinates": [-82.32, 29.65]}, "properties": {
    "osm_key": "place", "osm_value": "city", "type": "city", "name": "Gainesville", "county": "Alachua", "state": "Florida",
    "country": "United States", "countrycode": "US", "extent": [-82.42, 29.77, -82.22, 29.59]}}]}


def test_search_falls_back_to_photon_when_nominatim_fails(monkeypatch):
    def down(url):
        raise OSError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(places, "_nominatim", down)
    seen = []
    monkeypatch.setattr(places, "_get", lambda url: (seen.append(url) or json.dumps(PHOTON).encode(), None))
    rows = places.search("Gainesville")
    assert "photon.komoot.io" in seen[0]
    assert rows == [{"label": "Gainesville, Alachua, Florida, United States", "short": "Gainesville, Florida", "cc": "us", "address": False,
                     "lat": 29.65, "lon": -82.32, "bbox": [-82.42, 29.59, -82.22, 29.77]}]
