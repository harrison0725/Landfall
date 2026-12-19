import json
from pathlib import Path

import numpy as np

from landfall import displaced


def test_share_follows_the_published_function():
    assert displaced.share(0) == 0
    assert abs(float(displaced.share(1)) - 1) < 1e-9
    assert abs(float(displaced.share(0.1)) - 2 * 0.1 ** 1.6 / (1 + 0.1 ** 2.6)) < 1e-12
    x = np.linspace(0, 1, 50)
    assert np.all(np.diff(displaced.share(x)) >= 0)
    assert np.all(displaced.share_apartments(x[1:-1]) > displaced.share(x[1:-1]))  # apartments empty out sooner


def test_check_file_matches_what_the_panel_says():
    t = json.loads((Path(__file__).resolve().parents[1] / "eval" / "research" / "uninhabitable.json").read_text())
    by = {s["storm"]: s for s in t["storms"]}
    for n in ("Helene 2024", "Ian 2022", "Milton 2024"):
        assert by[n]["passes"]
        r = by[n]["landfall"] / by[n]["fema_floor"]
        assert 2.2 <= r <= 5.0, (n, r)
    assert not by["Idalia 2023"]["passes"] and by["Idalia 2023"]["fema_floor"] / by["Idalia 2023"]["landfall"] > 10
    assert "Idalia" in displaced.CHECKED
