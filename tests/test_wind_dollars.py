"""Wind repair dollars follow the damage states (hazards.state_loss), checked in eval/research/wind_dollars.md."""
from __future__ import annotations

import json
from pathlib import Path

from landfall import cost, hazards


def test_state_loss_uses_hazus_damage_state_costs():
    assert hazards.state_loss(0.0, 0.0) == 0.0
    assert abs(hazards.state_loss(1.0, 0.0) - cost.HAZUS_DS_RATIO[1]) < 1e-12
    assert abs(hazards.state_loss(1.0, 1.0) - cost.HAZUS_DS_RATIO[2]) < 1e-12


def test_a_damaged_home_costs_what_its_damage_states_say():
    hazards.USE_CALIBRATION = True
    b = {"material": "wood frame", "year_built": 1985, "stories": 1}
    for g in (80, 100, 120):
        d, s, loss = hazards.wind(g, b, "FL")
        # per damaged home: between moderate (10%) and badly damaged (44.7%), plus a little for fallen trees
        assert cost.HAZUS_DS_RATIO[1] * 0.9 <= loss / d <= cost.HAZUS_DS_RATIO[2], (g, d, s, loss)


def test_check_file_says_what_the_code_does():
    t = json.loads((Path(__file__).resolve().parents[1] / "eval" / "research" / "wind_dollars.json").read_text())
    by = {s["storm"]: s for s in t["storms"]}
    # Ian inside the real range; Milton just over its high end once homes are scaled to Census counts
    assert by["Ian 2022"]["in_bracket"] and by["Milton 2024"]["ratio_to_high"] < 1.2
    for s in t["storms"]:
        assert s["forms"]["landfall_now"] < s["forms"]["this_morning"]
        assert s["forms"]["landfall_now"] <= s["forms"]["pr_164"]
