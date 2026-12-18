"""Evidence behind Landfall's hurricane wind odds, for the square panel's "Proof" tab.

Reads the 7,431 surveyed buildings (eval/research/buildings.csv) and the HURDAT2
tracks (landfall/history/hurricane_tracks.json), and writes
landfall/history/evidence.json:

* surveys: each surveyed place, its storm, buildings, wind gust range and survey;
* wind_bands: houses whose roof damage came from wind alone, by gust band, with
  what the surveys found, what Landfall's odds expect (as the site runs today)
  and what plain Hazus expects;
* track_bands: the same houses by distance from the storm's track, to check
  whether houses near the center line (where the calm eye passes) were spared;
* fair: the site's survey correction was fit on these same houses, so the
  "landfall" numbers are an in-sample check. The fair test leaves each of the 7
  places out in turn: the correction is refit on the other 6 places (same form
  and fitting code as scripts/research_eval.py) and that place's houses are
  scored with hazards.wind using the refit numbers ("landfall_fair" in every
  band, a per-place table, and held-out log loss / AUC for the site as it is,
  the fair version and plain Hazus);
* example: Hazus and Landfall's chance for one house at each band's middle;
* idalia: a storm the correction never saw, Idalia 2023, checked at 60 to 100 mph
  against a floor from FEMA's home inspections (scripts/build_idalia_check.py ->
  eval/research/idalia_check.json, copied in when present).

With matplotlib installed it also draws app/img/survey-map.png.

  python scripts/build_evidence.py
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from landfall import hazards  # noqa: E402

import research_eval  # noqa: E402  (its fitting code, so the fair test refits exactly what the site uses)

hazards.USE_CALIBRATION = True  # research_eval turns it off on import; odds() below sets it per call

BANDS = [(60, 80), (80, 90), (90, 100), (100, 110), (110, 120), (120, 130), (130, 140), (140, 170)]
TRACK_BANDS = [(0, 5), (5, 10), (10, 20), (20, 40), (40, 200)]
SURVEYS = {
    "PRJ-6245": ("Anton et al., Helene virtual survey", "https://doi.org/10.17603/ds2-q4n1-rf48"),
    "PRJ-5700": ("Figueira et al., Ian virtual survey", "https://doi.org/10.17603/ds2-c1g8-qy41"),
    "PRJ-4186": ("WiSPD v1.0 (Roueche et al.), StEER wind surveys", "https://doi.org/10.17603/ds2-ety5-qv78"),
}
PLACES = [  # (label, event, town filter or None, survey)
    ("Fort Myers Beach, FL", "Ian 2022", None, "PRJ-5700"),
    ("Rockport area, TX", "Harvey 2017", None, "PRJ-4186"),
    ("Florida Keys to NE Florida", "Irma 2017", None, "PRJ-4186"),
    ("Cedar Key, FL", "Helene 2024", "Cedar Key", "PRJ-6245"),
    ("Florida Panhandle", "Michael 2018", None, "PRJ-4186"),
    ("Lake Charles area, LA", "Laura 2020", None, "PRJ-4186"),
    ("Horseshoe Beach, FL", "Helene 2024", "Horseshoe Beach", "PRJ-6245"),
]
EXAMPLE = {"material": "wood", "stories": 1, "foundation": "slab", "year_built": 1985}


def wind_only(t: pd.DataFrame) -> pd.Series:
    """Same rule as scripts/research_eval.py: WiSPD houses that saw wind only, and
    surveyed buildings where the water stayed below the first floor."""
    wispd = t["wind_rating"].notna() & (t["hazards_present"] == "Wind")
    dry = t["obs_roof"].notna() & (t["obs_wet"] == 0)
    return (wispd | dry) & t["obs_roof_damaged"].notna()


def building(r) -> dict:
    v = lambda k: None if pd.isna(r[k]) else r[k]  # noqa: E731
    y = v("year_built")
    return {"material": v("material"), "foundation": v("foundation"), "stories": int(v("stories") or 1),
            "year_built": int(y) if y else None, "flood_zone": v("flood_zone"), "v_ult": v("v_ult"), "green": None,
            "tree_cover": v("tree_cover") if "tree_cover" in r else None}


def track_miles(lon: float, lat: float, track: dict) -> float:
    """Closest approach of the storm's center to a point, in miles: the exact distance to
    each straight piece of the track between its fixes (flat map around the point). Sampling
    13 points per 6-hour piece instead put houses up to 2 miles too far from the track,
    moving about 120 houses from "within 5 miles" to "5 to 10 miles"."""
    la, lo = track["lat"], track["lon"]
    c = math.cos(math.radians(lat))
    pts = [((x - lon) * 69.17 * c, (y - lat) * 69.17) for y, x in zip(la, lo)]
    best = min(math.hypot(x, y) for x, y in pts)
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        if seg > 0:
            f = min(1.0, max(0.0, -(ax * dx + ay * dy) / seg))
            best = min(best, math.hypot(ax + f * dx, ay + f * dy))
    return best


def odds(gust: float, b: dict, state: str | None, calibrated: bool, cal: dict | None = None) -> float:
    """Chance of roof damage from hazards.wind: as the site runs (calibrated), plain Hazus
    (not calibrated), or with another calibration table in place of calibration.json (cal)."""
    hazards.USE_CALIBRATION = calibrated
    saved = hazards.calibration
    if cal is not None:
        hazards.calibration = lambda: cal
    try:
        return hazards.wind(gust, b, state)[0]
    finally:
        hazards.USE_CALIBRATION = True
        hazards.calibration = saved


def town_name(town) -> str:
    """One name per town: the WiSPD records spell Ponte Vedra Beach four ways
    ("Ponte Vedra", "Ponte Verda Beach", "Ponte Vedra Blvd"), which split its houses."""
    t = str(town).strip()
    return "Ponte Vedra Beach" if t.lower().replace("verda", "vedra").startswith("ponte vedra") else t


def place_label(place: str) -> str:
    """research_eval's place name ("Helene 2024, Cedar Key") -> the label in PLACES."""
    for label, ev, town, _sid in PLACES:
        if place.startswith(ev) and (town is None or place.endswith(town)):
            return label
    raise KeyError(place)


def fair_odds(d: pd.DataFrame) -> pd.Series:
    """Leave one place out: for each surveyed place, refit the wind calibration on the
    other places with scripts/research_eval.py's own fitting code (Fits), put the refit
    numbers into a copy of calibration.json's wind entry (so whatever form hazards.wind
    reads from it, and its 70-100 mph fade, stay as the site runs), and score that
    place's houses with hazards.wind. d's index must be buildings.csv's row numbers."""
    t = research_eval.load()
    hz = research_eval.hazus_wind(t)
    base = hazards._table("calibration.json")
    out = pd.Series(index=d.index, dtype=float)
    for place in dict.fromkeys(t.loc[d.index, "place"]):
        F = research_eval.Fits(t, place, hz)
        cal = dict(base, wind=dict(base["wind"], damaged=F.recal_d, severe=F.recal_s))
        g = d[t.loc[d.index, "place"] == place]
        out[g.index] = [odds(r["gust_mph"], building(r), r["state"], True, cal) for _, r in g.iterrows()]
        print(f"  {place}: refit on the other places, {len(g)} houses scored")
    return out


def skill(y: pd.Series, p: pd.Series) -> dict:
    return {"logloss": round(research_eval.logloss(y, p), 4), "auc": round(research_eval.auc(y, p), 3),
            "expected": round(float(p.sum()), 1)}


def rows(d: pd.DataFrame, col: str, bands) -> list[dict]:
    out = []
    for lo, hi in bands:
        g = d[(d[col] >= lo) & (d[col] < hi)]
        if not len(g):
            continue
        out.append({"from": lo, "to": hi, "houses": int(len(g)), "found": int(g["obs_roof_damaged"].sum()),
                    "landfall": round(float(g["p_now"].sum()), 1), "landfall_fair": round(float(g["p_fair"].sum()), 1),
                    "hazus": round(float(g["p_hazus"].sum()), 1),
                    "median_gust": round(float(g["gust_mph"].median()))})
    return out


def main() -> None:
    t = pd.read_csv(ROOT / "eval/research/buildings.csv")
    tracks = {(s["name"], s["year"]): s for s in json.loads((ROOT / "landfall/history/hurricane_tracks.json").read_text())["storms"]}
    surveys = []
    for label, ev, town, sid in PLACES:
        g = t[t["event"] == ev]
        if town:
            g = g[g["town"].str.strip() == town]
        surveys.append({"place": label, "storm": ev, "buildings": int(len(g)), "gust_min": round(float(g["gust_mph"].min())),
                        "gust_max": round(float(g["gust_mph"].max())), "survey": SURVEYS[sid][0], "id": sid, "url": SURVEYS[sid][1]})

    d = t[wind_only(t)].copy()
    d["p_now"] = [odds(r["gust_mph"], building(r), r["state"], True) for _, r in d.iterrows()]
    d["p_hazus"] = [odds(r["gust_mph"], building(r), r["state"], False) for _, r in d.iterrows()]
    d["p_fair"] = fair_odds(d)
    d["track_mi"] = [track_miles(r["lon"], r["lat"], tracks[(r["event"].split()[0].upper(), int(r["event"].split()[1]))]) for _, r in d.iterrows()]

    low = d[d["gust_mph"] < 80]
    low_places = low.assign(place=low["town"].map(town_name)).groupby("place")["obs_roof_damaged"].agg(["size", "sum"]).sort_values("size", ascending=False)
    example = []
    for lo, hi in BANDS:
        mid = (lo + hi) / 2
        example.append({"gust": mid, "hazus": round(odds(mid, EXAMPLE, "FL", False), 3), "landfall": round(odds(mid, EXAMPLE, "FL", True), 3)})

    places = research_eval.load().loc[d.index, "place"].map(place_label)
    by_place = []
    for label, ev, *_ in PLACES:
        g = d[places == label]
        by_place.append({"place": label, "storm": ev, "houses": int(len(g)), "found": int(g["obs_roof_damaged"].sum()),
                         "landfall": round(float(g["p_now"].sum()), 1), "landfall_fair": round(float(g["p_fair"].sum()), 1),
                         "hazus": round(float(g["p_hazus"].sum()), 1)})
    y = d["obs_roof_damaged"].astype(float)
    fair = {
        "how": "each place scored with a survey correction fit on the other 6 places only (leave one place out)",
        "found": int(y.sum()),
        "site_as_is": skill(y, d["p_now"]), "landfall_fair": skill(y, d["p_fair"]), "hazus": skill(y, d["p_hazus"]),
        "places": by_place,
    }
    out = {
        "made": date.today().isoformat(),
        "source": "eval/research/buildings.csv (DesignSafe PRJ-6245, PRJ-5700, PRJ-4186) and HURDAT2 tracks; scripts/build_evidence.py",
        "note": "landfall: the site's odds today, whose survey correction was fit on all these houses (in-sample). "
                "landfall_fair: each place scored with the correction refit on the other 6 places only (held out).",
        "surveys": surveys,
        "buildings": int(len(t)),
        "wind_only": int(len(d)),
        "wind_bands": rows(d, "gust_mph", BANDS),
        "track_bands": rows(d, "track_mi", TRACK_BANDS),
        "fair": fair,
        "low_wind": {"houses": int(len(low)), "found": int(low["obs_roof_damaged"].sum()),
                     "median_track_mi": round(float(low["track_mi"].median())),
                     "places": [{"place": p, "houses": int(r["size"]), "found": int(r["sum"])} for p, r in low_places.head(4).iterrows()]},
        "example": {"house": "one-story wood house on a slab in Florida, built 1985", "rows": example},
    }
    idalia = ROOT / "eval/research/idalia_check.json"
    if idalia.exists():
        out["idalia"] = json.loads(idalia.read_text())
    path = ROOT / "landfall/history/evidence.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    print("wrote", path)
    for k in ("site_as_is", "landfall_fair", "hazus"):
        print(f"  {k}: {fair[k]} (found {fair['found']})")
    try:
        draw_map(t)
    except ImportError:
        print("matplotlib not installed: map not redrawn")


def draw_map(t: pd.DataFrame) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.colors import BoundaryNorm

    coast = json.loads((ROOT / "landfall/history/coast.json").read_text())["lines"]
    levels = [60, 80, 90, 100, 110, 120, 130, 140, 170]
    cmap = plt.get_cmap("YlOrRd", len(levels) - 1)
    norm = BoundaryNorm(levels, cmap.N)
    fig, axes = plt.subplots(3, 3, figsize=(10, 10))
    for ax, (label, ev, town, _sid) in zip(axes.flat, PLACES):
        d = t[t["event"] == ev]
        if town:
            d = d[d["town"].str.strip() == town]
        # extents skip the odd stray record (one Cedar Key row sits at Horseshoe Beach)
        x0, x1 = d.lon.quantile(0.002), d.lon.quantile(0.998)
        y0, y1 = d.lat.quantile(0.002), d.lat.quantile(0.998)
        pad = max(x1 - x0, y1 - y0) * 0.15 + 0.01
        for line in coast:
            a = np.array(line)
            if a[:, 0].max() < x0 - pad or a[:, 0].min() > x1 + pad or a[:, 1].max() < y0 - pad or a[:, 1].min() > y1 + pad:
                continue
            ax.plot(a[:, 0], a[:, 1], color="#7a8ca0", lw=0.6)
        ax.scatter(d.lon, d.lat, c=d.gust_mph, cmap=cmap, norm=norm, s=5, lw=0)
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
        ax.set_aspect(1 / np.cos(np.radians(d.lat.mean())))
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(f"{ev}, {label}\n{len(d):,} buildings, gusts {d.gust_mph.min():.0f} to {d.gust_mph.max():.0f} mph", fontsize=11)
    for ax in list(axes.flat)[len(PLACES):]:
        ax.axis("off")
    cb = fig.colorbar(plt.cm.ScalarMappable(cmap=cmap, norm=norm), ax=axes.flat[-1], fraction=0.9, ticks=levels)
    cb.set_label("Peak 3-second gust at the house (mph)")
    fig.suptitle(f"Where the {len(t):,} surveyed buildings are, and the wind gust each one got", fontsize=14)
    fig.tight_layout()
    out = ROOT / "app/img/survey-map.png"
    fig.savefig(out, dpi=110)
    print("wrote", out)


if __name__ == "__main__":
    main()
