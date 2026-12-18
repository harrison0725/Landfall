import json
from pathlib import Path

R = Path(__file__).resolve().parents[1] / "eval" / "research"


def test_rank_bar_matches_numbers():
    d = json.loads((R / "rank.json").read_text())
    for name, c in d["candidates"].items():
        ok = c["auc"] > 0.72 and c["auc"] > d["hazus"]["auc"] and c["logloss"] <= d["landfall_fair"]["logloss"]
        assert c["passes"] == ok, name
        if ok:
            lo, hi = c["auc_minus_hazus_90"]
            assert lo <= hi
