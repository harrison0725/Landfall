import numpy as np

from landfall import drainage


def _valley(n=120, cell=30.0, side=0.02, fall=0.001):
    """A straight valley running south, sides rising `side` per meter, floor falling `fall` per meter."""
    i, j = np.mgrid[0:n, 0:n].astype(float)
    return np.abs(j - n / 2) * cell * side + (n - i) * cell * fall + 50, cell


def test_dip_fills_only_to_its_spill():
    n, cell = 80, 30.0
    i, j = np.mgrid[0:n, 0:n].astype(float)
    z = 20 + 0.01 * i * cell - 5 * np.exp(-((i - 40) ** 2 + (j - 40) ** 2) / (2 * 4.0 ** 2))  # a 5-ft bowl on a slope
    b = drainage.Basin(z, (0.0, 0.0, 1.0, 1.0), cell)
    k = 40 * n + 40
    d = int(b.dip[k])
    assert d >= 0
    low = b.dip_level(d, 0.002) - z.ravel()[k]
    full = b.dip_level(d, 500.0) - z.ravel()[k]
    assert 0 < low < full <= b.dip_info[d]["spill"] - z.ravel()[k] + 1e-6 < 5.5


def test_creek_rises_with_flow_and_floods_the_low_ground_first():
    z, cell = _valley()
    b = drainage.Basin(z, (0.0, 0.0, 1.0, 1.0), cell)
    n = z.shape[0]
    floor = 40 * n + 60
    bank = 40 * n + 80  # 20 cells up the side: 12 ft higher
    assert b.chan[floor] and not b.chan[bank]
    spf, spb = b.spot(*_lonlat(b, floor)), b.spot(*_lonlat(b, bank))
    assert spf["reach"] >= 0 and spb["reach"] >= 0 and spb["hand"] > 10
    small, big = b.stage_ft(spf["reach"], 2.0), b.stage_ft(spf["reach"], 200.0)
    assert 0 < small < big
    assert b.depth_ft(spb, 0, 2.0)[0] == 0  # a little flow stays in the creek
    deep, src = b.depth_ft(spf, 0, 200.0)
    assert deep > 0 and src == "creek"


def test_creek_flow_follows_the_rain():
    hours = np.arange(0, 30, 0.5)
    runoff = np.clip((hours - 5) / 10, 0, 1) * 4.0  # 4 inches of runoff over 10 hours
    q = drainage.creek_flow(runoff, hours, 2.0, 1.0)
    # 0.4 in/h over 2 km2 = 5.6 m3/s while it rains, then it drains away
    assert abs(q.max() - 0.4 * 0.0254 * 2e6 / 3600) < 0.1 and q[-1] == 0


def _lonlat(b, k):
    i, j = divmod(k, b.w)
    return b.w0 + j / (b.w - 1) * (b.e0 - b.w0), b.n0 - i / (b.h - 1) * (b.n0 - b.s0)


def test_maps_are_downloaded_once(tmp_path, monkeypatch):
    """A place's ground heights are kept on disk: after a restart (memory cleared) no new download."""
    monkeypatch.setattr(drainage, "DISK", tmp_path)
    monkeypatch.setattr(drainage, "_cache", drainage.OrderedDict())
    calls = []

    def fetch(bbox):
        calls.append(bbox)
        z, cell = _valley(60)
        return {"z": z, "bbox": bbox, "cell_m": cell}

    a = drainage.basin_for(-82.34, 29.64, fetch)
    assert drainage.basin_for(-82.341, 29.641, fetch) is a  # a nearby square shares the map
    drainage._cache.clear()
    b = drainage.basin_for(-82.34, 29.64, fetch)
    assert len(calls) == 1 and b is not a and np.allclose(b.z, a.z, atol=0.01)
