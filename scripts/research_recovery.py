"""Step 8: does night-light recovery go with surveyed building damage?

For every surveyed storm since the night-lights satellite started (2012):
Harvey 2017, Irma 2017, Michael 2018, Laura 2020, Ian 2022 and Helene 2024
(eval/research/buildings.csv), two comparisons:

* town by town: for each surveyed town with at least 20 buildings, the share
  of its surveyed buildings damaged (and badly damaged) next to how many days
  its lights took to come mostly back (the same measure the "Compare" tab
  uses: share of lit places under half their usual light, "back" when 80% of
  the outage is gone and stays gone at the next look);
* place by place: inside each town, every 500 m night-lights pixel with at
  least 5 surveyed buildings; its damage share next to the days until that
  pixel was back to half its usual light and stayed there.

Lights are NASA Black Marble (VIIRS, gap-filled) through NASA GIBS, read with
landfall.timeline._lights. Writes eval/research/recovery.csv (pixels),
recovery_towns.csv and recovery.json.

Run: python scripts/research_recovery.py
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landfall import timeline as tl  # noqa: E402

OUT = ROOT / "eval" / "research"
RES = 0.0042  # degrees per pixel (about 460 m, the satellite's own grid)
PAD = 0.01
MIN_TOWN = 20
MIN_PIXEL = 5
# night of landfall (UTC date of the first overpass after it)
LANDFALL = {"Harvey 2017": "2017-08-26", "Irma 2017": "2017-09-10", "Michael 2018": "2018-10-11",
            "Laura 2020": "2020-08-27", "Ian 2022": "2022-09-29", "Helene 2024": "2024-09-27"}
LOOKS = [3, 7, 10, 14, 21, 28, 35, 42, 56, 70, 90, 120, 150, 180, 240, 300, 365]


def town_key(s: str) -> str:
    s = re.sub(r"[^a-z ]", " ", str(s).lower())
    s = re.sub(r"\s+", " ", s).strip()
    return {"city by the sea": "aransas pass", "rockport": "rockport", "port saint joe": "port st joe",
            "mexico beach": "mexico beach", "ingleside on the bay": "ingleside"}.get(s, s)


def frame(b: pd.DataFrame):
    s, n = b.lat.min() - PAD, b.lat.max() + PAD
    w, e = b.lon.min() - PAD, b.lon.max() + PAD
    W, H = max(4, round((e - w) / RES)), max(4, round((n - s) / RES))
    return (s, w, s + H * RES, w + W * RES), (W, H)


def pixel_of(b: pd.DataFrame, bbox, size):
    s, w, n, e = bbox
    W, H = size
    col = np.clip(((b.lon - w) / RES).astype(int), 0, W - 1)
    row = np.clip(((n - b.lat) / RES).astype(int), 0, H - 1)
    return row.to_numpy(), col.to_numpy()


def nights(start: dt.date, bbox, size):
    """Before median, single nights days 0-10, then 3-night medians at LOOKS."""
    before_days = [start - dt.timedelta(days=d) for d in (40, 35, 30, 25, 20, 15, 10, 7)]
    with ThreadPoolExecutor(4) as ex:
        singles = [g for g in ex.map(lambda d: tl._lights(d, bbox, size), before_days) if g is not None]
    if len(singles) < 3:
        return None, [], []
    before = np.nanmedian(np.stack(singles), axis=0)
    early = [start + dt.timedelta(days=i) for i in range(0, 11)]
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(lambda d: tl._lights(d, bbox, size), early))
    series = [(i, g) for i, g in enumerate(got) if g is not None]
    for k in LOOKS:
        if k <= 10:
            continue
        d = start + dt.timedelta(days=k)
        g = tl._median([d, d + dt.timedelta(days=1), d + dt.timedelta(days=2)], bbox, size)
        if g is not None:
            series.append((k, g))
    return before, series, singles


def town_days(before, series, lit, singles):
    """Compare-tab measure on this town's lit pixels: (worst, normal, days back or None, status)."""
    ref = before[lit]

    def dark(img):
        v = img[lit]
        ok = ~np.isnan(v)
        return float((v[ok] < tl.HALF * ref[ok]).mean()) if ok.sum() >= 3 else None

    pts = [(k, dark(g)) for k, g in series]
    pts = [(k, r) for k, r in pts if r is not None]
    if not pts:
        return None
    early = [(k, r) for k, r in pts if k <= 10]
    dk, worst = max(early or pts, key=lambda t: t[1])
    normal = float(np.median([d for d in (dark(g) for g in singles) if d is not None] or [0]))  # an ordinary night
    outage = worst - normal
    if outage <= tl.DIP_MARGIN:
        return {"worst": round(worst, 3), "normal": round(normal, 3), "days_back": 0, "status": "barely"}
    goal, stay = normal + tl.BACK_SHARE * outage, normal + tl.STAY_SHARE * outage
    after = [(k, r) for k, r in pts if k > dk]
    for (k1, r1), (k2, r2) in zip(after, after[1:]):
        if k2 > 10 and r1 <= goal and r2 <= stay:
            return {"worst": round(worst, 3), "normal": round(normal, 3), "days_back": k1 - dk, "status": "back"}
    return {"worst": round(worst, 3), "normal": round(normal, 3), "days_back": None, "status": "not_back"}


def pixel_days(before, series):
    """Per pixel: days from landfall until it is at half its usual light and still is at the next look.
    NaN where it never went dark (all looks fine), inf where it never came back in a year."""
    H, W = before.shape
    out = np.full((H, W), np.nan)
    went_dark = np.zeros((H, W), bool)
    ks = [k for k, _ in series]
    ok = np.stack([g >= tl.HALF * before for _, g in series])  # look x H x W
    seen = np.stack([~np.isnan(g) for _, g in series])
    early = np.array([k <= 10 for k in ks])
    went_dark = ((~ok) & seen & early[:, None, None]).any(axis=0)
    for i in range(H):
        for j in range(W):
            if not went_dark[i, j]:
                out[i, j] = 0
                continue
            last_dark = max(a for a in range(len(ks)) if seen[a, i, j] and not ok[a, i, j] and ks[a] <= 10) \
                if any(seen[a, i, j] and not ok[a, i, j] and ks[a] <= 10 for a in range(len(ks))) else 0
            back = np.inf
            idx = [a for a in range(last_dark + 1, len(ks)) if seen[a, i, j]]
            for a, b2 in zip(idx, idx[1:]):
                if ok[a, i, j] and ok[b2, i, j] and ks[b2] > 10:
                    back = ks[a]
                    break
            out[i, j] = back
    return out


def main() -> None:
    t = pd.read_csv(OUT / "buildings.csv", low_memory=False)
    t = t[t.event.isin(LANDFALL) & t.obs_damaged.notna()].copy()
    t["tk"] = t.town.map(town_key)
    towns, pixels = [], []
    for (ev, tk), b in t.groupby(["event", "tk"]):
        if len(b) < MIN_TOWN:
            continue
        # split very spread-out towns (e.g. Naples) to the main cluster: within 0.05 deg of the median
        b = b[(abs(b.lat - b.lat.median()) < 0.05) & (abs(b.lon - b.lon.median()) < 0.05)]
        if len(b) < MIN_TOWN:
            continue
        start = dt.date.fromisoformat(LANDFALL[ev])
        bbox, size = frame(b)
        before, series, singles = nights(start, bbox, size)
        if before is None or not series:
            print(ev, tk, "no lights data")
            continue
        r, c = pixel_of(b, bbox, size)
        bp = before[r, c]
        lit_px = np.zeros_like(before, bool)
        lit_px[r, c] = True
        lit = lit_px & (before >= tl.LIT)
        row = {"event": ev, "town": tk, "buildings": len(b), "damaged": round(b.obs_damaged.mean(), 3),
               "badly": round(b.obs_severe.mean(), 3), "lit_pixels": int(lit.sum()),
               "built_pixels": int(lit_px.sum())}
        if lit.sum() >= 3:
            row.update(town_days(before, series, lit, singles) or {})
        towns.append(row)
        print(row)
        pd_ = pixel_days(before, series)
        b = b.assign(px=r * size[0] + c, lit=bp >= tl.LIT)
        for px, g in b.groupby("px"):
            i, j = divmod(px, size[0])
            if len(g) < MIN_PIXEL or before[i, j] < tl.LIT:
                continue
            pixels.append({"event": ev, "town": tk, "pixel": int(px), "buildings": len(g),
                           "damaged": round(g.obs_damaged.mean(), 3), "badly": round(g.obs_severe.mean(), 3),
                           "before": round(float(before[i, j]), 2),
                           "days_back": None if np.isinf(pd_[i, j]) else float(pd_[i, j])})
    T = pd.DataFrame(towns)
    P = pd.DataFrame(pixels)
    T.to_csv(OUT / "recovery_towns.csv", index=False)
    P.to_csv(OUT / "recovery.csv", index=False)
    summary(T, P)


def rho(x, y):
    ok = x.notna() & y.notna()
    if ok.sum() < 5:
        return None
    r, p = stats.spearmanr(x[ok], y[ok])
    return {"rho": round(float(r), 2), "p": round(float(p), 4), "n": int(ok.sum())}


def summary(T: pd.DataFrame, P: pd.DataFrame) -> None:
    # never back within a year counts as the longest wait (ranks only)
    T = T.copy()
    T["wait"] = T.days_back.where(T.status != "not_back", 999)
    P = P.copy()
    P["wait"] = P.days_back.fillna(999)
    res = {"towns": {"damaged": rho(T.damaged, T.wait), "badly": rho(T.badly, T.wait)},
           "pixels": {"damaged": rho(P.damaged, P.wait), "badly": rho(P.badly, P.wait)},
           "pixels_by_storm": {}, "pixel_groups": {}}
    for ev, g in P.groupby("event"):
        res["pixels_by_storm"][ev] = {"pixels": len(g), "damaged": rho(g.damaged, g.wait), "badly": rho(g.badly, g.wait),
                                      "median_wait": float(g.wait.median())}
    # within-storm: centered on each storm's median wait so storms don't drive it
    M = T[T.status.notna()].copy()
    M["wait_rank"], M["bad_rank"] = M.groupby("event").wait.rank(pct=True), M.groupby("event").badly.rank(pct=True)
    res["towns_within_storm"] = {"badly": rho(M.bad_rank, M.wait_rank)}
    P["wait_rank"] = P.groupby("event").wait.rank(pct=True)
    res["pixels_within_storm"] = {"damaged": rho(P.damaged, P.wait_rank), "badly": rho(P.badly, P.wait_rank)}
    for name, g in (("half or more badly damaged", P[P.badly >= 0.5]), ("under half badly damaged", P[P.badly < 0.5])):
        res["pixel_groups"][name] = {"pixels": len(g), "median_days": float(g.wait.median()) if len(g) else None,
                                     "share_back_in_30_days": round(float((g.wait <= 30).mean()), 2) if len(g) else None}
    (OUT / "recovery.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "summary":
        summary(pd.read_csv(OUT / "recovery_towns.csv"), pd.read_csv(OUT / "recovery.csv"))
    else:
        main()
