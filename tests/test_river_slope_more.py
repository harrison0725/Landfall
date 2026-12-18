import json
from pathlib import Path

import pandas as pd

R = Path(__file__).resolve().parents[1] / "eval" / "research"


def test_river_slope_more_consistent():
    d = json.loads((R / "river_slope_more.json").read_text())
    t = pd.read_csv(R / "river_slope_more.csv")
    for name, r in d["rivers"].items():
        g = t[(t["river"] == name) & (t["miles"] > 0)]  # pairs at the same spot sit outside the bands
        assert r["sloped"]["0-2 mi"]["pairs"] == len(g)
        assert abs((g["sloped_ft"] - g["measured_ft"]).abs().median() - r["sloped"]["0-2 mi"]["typical_miss_ft"]) <= 0.05
        assert r["clicks_where_a_river_was_found"] <= r["clicks_with_a_mark_within_2_mi"] <= r["marks"]
    assert d["passes"] == (d["test_typical_miss_ft"] < 3.5)
