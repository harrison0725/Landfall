import json
from pathlib import Path

from landfall import power

ROOT = Path(__file__).resolve().parents[1]


def test_history_matches_research():
    r = json.loads((ROOT / "eval/research/power.json").read_text())
    for k, v in r["fit"].items():
        assert power.fit()[k] == v
    assert "Checked on 11 Florida hurricanes" in power.fit()["checked"]


def test_more_wind_more_out_and_longer():
    assert power.share_out(40) < power.share_out(70) < power.share_out(110) < 1
    assert power.hours_out(40) < power.hours_out(110)
    assert power.share_out(30) < 0.05 and power.share_out(120) > 0.85


def test_square():
    d = power.square(200, {"cat1": 70, "cat3": 110}, "FL")
    assert d["florida"] and d["households"] == 200
    assert d["by_category"]["cat1"]["homes"] < d["by_category"]["cat3"]["homes"] <= 200
    assert power.square(0, {"cat1": 70}, "FL") is None
    assert power.square(100, {"cat1": 70}, "TX")["florida"] is False
