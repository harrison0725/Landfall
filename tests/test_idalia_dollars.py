import json
from pathlib import Path

import pandas as pd

R = Path(__file__).resolve().parents[1] / "eval" / "research"


def test_idalia_dollars_add_up():
    d = json.loads((R / "idalia_dollars.json").read_text())
    t = pd.read_csv(R / "idalia_dollars_county.csv")
    assert d["landfall"]["repairs"] == t["landfall_repairs"].sum()
    assert d["real"]["low"] == d["real"]["oir_low"] + d["real"]["fema_uninsured"]
    assert d["real"]["high"] == d["real"]["oir_high"] + d["real"]["fema_uninsured"]
    assert d["real"]["low"] < d["real"]["high"]
    assert d["passes"] == (d["real"]["low"] / 2 <= d["landfall"]["repairs"] <= 2 * d["real"]["high"])
    assert abs(sum(b["landfall_repairs"] for b in d["bands"]) - d["landfall"]["repairs"]) < 0.01 * d["landfall"]["repairs"]
    assert set(d["counties_over_2x_low"]) == set(t.loc[t["landfall_to_low"] > 2, "county"])
