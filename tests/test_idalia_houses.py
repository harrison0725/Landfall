import json
from pathlib import Path

import pandas as pd

R = Path(__file__).resolve().parents[1] / "eval" / "research"


def test_idalia_houses_consistent():
    d = json.loads((R / "idalia_houses.json").read_text())
    t = pd.read_csv(R / "idalia_houses.csv")
    for c in d["counties"]:
        g = t[t["county"] == c["county"]]
        assert c["rated"] == len(g)
        assert c["levels"] == {k: int((g["level"] == k).sum()) for k in ("affected", "minor", "major", "destroyed")}
        assert c["rated_major_plus"] == c["levels"]["major"] + c["levels"]["destroyed"]
        assert c["floor_passes"] == (c["landfall_expected_moderate_plus"] >= c["rated_major_plus"])
        assert c["visited_rated_minor_plus"] <= c["visited_homes"]
        lo, hi = c["auc_landfall_90"]
        assert lo <= c["auc_landfall"] <= hi
