"""Roof damage read from the air, to check the wind odds where no one surveyed house by house.

Idalia's inland homes were never photographed after the storm (NOAA's flights
follow the coast; Maxar's after-storm scenes cover Crystal River only; Esri has
nothing over Perry between 2019 and Helene), so this reads the homes NOAA did
photograph at 60 to 95 mph gusts, after first measuring how well the AI reads
roofs from the air on houses engineers surveyed.

Stages (each writes into the scratch folder S, and the results into eval/research/):

  calib   surveyed wind-only houses (eval/research/buildings.csv, research_eval's
          wind_only rule) with a NOAA after-storm flight over them, up to N_CALIB
          damaged and N_CALIB undamaged per storm: NAIP before / NOAA after crops
  targets NSI houses in a few places NOAA photographed at 60-95 mph (PLACES), above
          the storm's water (ground at least SURGE_FT above the sea, 3DEP), with
          the NIST/ARA gust at each house and Landfall's expected chance
  read    the AI (Muse Spark) on each before/after pair: roof "none", "minor",
          "damaged" (more than a few shingles: covering gone over a patch, bare
          deck, tarp, a hole or a missing section) or "can't tell"
  score   AI hit rate and false-alarm rate on the surveyed houses; the target
          places' "damaged" share corrected by them (Rogan-Gladen), against
          Landfall's expected share. Writes eval/research/aerial_wind.json and
          aerial_wind.csv.

  python scripts/research_aerial_wind.py <scratch folder> calib|targets|read|score|all
"""
from __future__ import annotations

import base64
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
SEED = 7
N_CALIB = 40  # damaged and undamaged surveyed houses per storm
ZOOM = 19  # NOAA's older flights stop at 19 (about 0.27 m a pixel here)
HALF = 112  # px each way at zoom 19: about 55 m across, the house and its yard
# NOAA storm catalog names (storms.ngs.noaa.gov/storms/<name>) and landfall dates
STORM = {"Harvey 2017": ("harvey", "2017-08-25"), "Irma 2017": ("irma", "2017-09-10"), "Laura 2020": ("laura", "2020-08-27"),
         "Michael 2018": ("michael", "2018-10-10"), "Helene 2024": ("helene", "2024-09-26"), "Ian 2022": ("ian", "2022-09-28"),
         "Idalia 2023": ("idalia", "2023-08-30")}
# NOAA's older storms (Harvey, Irma, Laura) have no tile catalog at storms.ngs.noaa.gov, so the AI is checked on these
CALIB_STORMS = ("Michael 2018", "Helene 2024", "Ian 2022")
# places NOAA photographed after the storm, gust from the NIST/ARA map (checked Dec 17)
PLACES = [  # (label, storm, wind map file in data/research_raw, bbox west, south, east, north, houses to read)
    ("Daytona Beach to Ormond Beach, inland", "Ian 2022", "ian_wind.xlsx", (-81.10, 29.18, -81.04, 29.30), 160),
    ("Port Orange to New Smyrna Beach, inland", "Ian 2022", "ian_wind.xlsx", (-81.02, 28.98, -80.93, 29.10), 160),
    ("Sarasota, inland", "Ian 2022", "ian_wind.xlsx", (-82.52, 27.28, -82.46, 27.36), 160),
    ("Suwannee and Shired Island", "Idalia 2023", "idalia_wind.csv", (-83.22, 29.30, -83.12, 29.42), 120),
    ("Steinhatchee and Jena", "Idalia 2023", "idalia_wind.csv", (-83.42, 29.64, -83.36, 29.70), 160),
    ("Keaton Beach and Dekle Beach", "Idalia 2023", "idalia_wind.csv", (-83.64, 29.80, -83.57, 29.87), 120),
]
SURGE_FT = {"Ian 2022": 6.0, "Idalia 2023": 12.0}  # ground above this (ft NAVD88) stayed dry: Idalia's highest surge was 12 ft (NHC)

READ = """Two aerial photos of the same house, looking straight down, north up, about 55 m across. BEFORE was taken months or years before a hurricane; AFTER one to three days after it. The magenta circle marks the house in both.

Look only at the ROOF of the house at the circle, and compare AFTER with BEFORE. Differences in color, sun angle, shadows and sharpness between the two photos are NOT damage. A roof that only looks a little lighter or darker overall is NOT damage.

How damaged is that roof in AFTER?
- "none": the roof looks the same as BEFORE
- "minor": a few missing shingles or small light spots, under about 1 square meter in all; gutters, a carport or porch cover damaged but the main roof intact
- "damaged": roof covering clearly gone over one or more patches (light or brown bare decking, missing rows of shingles or metal panels), a blue or other tarp, a hole, part or all of the roof missing, or a tree lying across the roof
- "can't tell": trees, shadow, blur or clouds hide the roof in either photo, or there is no house at the circle in BEFORE or AFTER

Answer only with JSON: {"roof": "none" | "minor" | "damaged" | "can't tell", "sure": 0 to 1, "evidence": "one sentence on what you see"}"""


def _noaa_flights(name: str) -> list[dict]:
    from landfall.sources import _get

    return json.loads(_get(f"https://storms.ngs.noaa.gov/storms/{name}/services/index.json")[0])


def _flight_for(flights: list[dict], lon: float, lat: float) -> str | None:
    """The first NOAA flight with a real tile over the point (not clear.png), aerial ones first."""
    from landfall.geo import lonlat_to_pixel
    from landfall.sources import _get

    x, y = lonlat_to_pixel(lon, lat, ZOOM)
    for f in sorted(flights, key=lambda f: (int(f.get("maxzoom", 21)) < 20, f["name"])):
        b = f["bounds"]
        if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]) or int(f.get("maxzoom", 21)) < ZOOM:
            continue
        url = f["tiles"][0].format(z=ZOOM, x=int(x // 256), y=int(y // 256))
        try:
            if "clear.png" not in _get(url)[1]:
                return f["tiles"][0].rstrip("/").split("/")[-4]
        except Exception:  # noqa: BLE001
            continue
    return None


def crops(S: Path, rows: pd.DataFrame, tag: str) -> pd.DataFrame:
    """NAIP (newest before landfall) and NOAA after crops around each house; rows need
    key, event, lon, lat. Returns the rows that got both photos, with flight and naip date."""
    from PIL import Image, ImageDraw

    from landfall import sources
    from landfall.geo import Window, lonlat_to_pixel

    d = S / tag
    d.mkdir(parents=True, exist_ok=True)
    fl = {ev: _noaa_flights(STORM[ev][0]) for ev in rows["event"].unique()}

    def one(r):
        key = r["key"]
        if (d / f"{key}_after.jpg").exists() and (d / f"{key}.json").exists():
            return json.loads((d / f"{key}.json").read_text())
        try:
            flight = _flight_for(fl[r["event"]], r["lon"], r["lat"])
            if not flight:
                return None
            x, y = lonlat_to_pixel(r["lon"], r["lat"], ZOOM)
            win = Window(int(x) - HALF, int(y) - HALF, int(x) + HALF, int(y) + HALF)
            after, ok = sources.noaa_mosaic(flight, win, ZOOM, S / "noaa_cache")
            if ok.mean() < 0.9:
                return None
            scenes = [s for s in sources.naip_scenes(r["lon"], r["lat"], STORM[r["event"]][1]) if s.gsd <= 1.0]
            if not scenes:
                return None
            before, okb = sources.naip_mosaic(scenes[0], win, ZOOM)
            if okb.mean() < 0.9:
                return None
            for name, arr in (("before", before), ("after", after)):
                im = Image.fromarray(arr).resize((448, 448))
                ImageDraw.Draw(im).ellipse((174, 174, 274, 274), outline=(255, 0, 255), width=3)
                im.save(d / f"{key}_{name}.jpg", quality=88)
            meta = {"key": key, "flight": flight, "naip": scenes[0].date}
            (d / f"{key}.json").write_text(json.dumps(meta))
            return meta
        except Exception as e:  # noqa: BLE001
            print("crop failed", key, str(e)[:120])
            return None

    with ThreadPoolExecutor(8) as ex:
        metas = [m for m in ex.map(one, [r for _, r in rows.iterrows()]) if m]
    m = pd.DataFrame(metas)
    return rows.merge(m, on="key") if len(m) else rows.iloc[:0]


def calib(S: Path) -> None:
    import build_evidence

    t = pd.read_csv(OUT / "buildings.csv")
    d = t[build_evidence.wind_only(t)].copy()
    d["key"] = "c" + d.index.astype(str)
    picks = []
    for ev, g in d[d["event"].isin(CALIB_STORMS)].groupby("event"):
        for flag in (1.0, 0.0):
            h = g[g["obs_roof_damaged"] == flag]
            picks.append(h.sample(min(N_CALIB, len(h)), random_state=SEED))
    rows = pd.concat(picks)[["key", "event", "town", "lon", "lat", "gust_mph", "obs_roof_damaged", "wind_rating", "roof_cover_loss_pct"]]
    got = crops(S, rows, "calib")
    got.to_csv(S / "calib.csv", index=False)
    print("calibration houses with both photos:", len(got), "of", len(rows))
    print(got.groupby(["event", "obs_roof_damaged"]).size())


def _gusts(wind_file: str, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    from scipy.spatial import cKDTree

    p = RAW / wind_file
    w = pd.read_excel(p) if p.suffix == ".xlsx" else pd.read_csv(p)
    w.columns = [c.lower() for c in w.columns]
    g = "gust_mph" if "gust_mph" in w else "vg_mph"
    w = w[np.isfinite(w["lon"]) & np.isfinite(w["lat"]) & np.isfinite(w[g])]
    k = math.cos(math.radians(float(np.mean(lat))))
    dist, i = cKDTree(np.c_[w["lon"].to_numpy() * k, w["lat"].to_numpy()]).query(np.c_[lon * k, lat], k=4)
    wt = 1 / np.maximum(dist, 1e-6)
    return (w[g].to_numpy()[i] * wt).sum(1) / wt.sum(1)


def _ground_ft(points: list[tuple[float, float]]) -> list[float | None]:
    """USGS 3DEP ground elevation (ft NAVD88) at each point (EPQS)."""
    import requests

    def one(p):
        for _ in range(3):
            try:
                r = requests.get("https://epqs.nationalmap.gov/v1/json", params={"x": p[0], "y": p[1], "units": "Feet", "wkid": 4326}, timeout=30)
                v = float(r.json()["value"])
                return v if v > -1000 else None
            except Exception:  # noqa: BLE001
                continue
        return None

    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(one, points))


def targets(S: Path) -> None:
    from landfall import hazards, odds

    hazards.USE_CALIBRATION = True
    rows = []
    for label, ev, wind_file, (w, s, e, n), want in PLACES:
        ring = [[w, s], [e, s], [e, n], [w, n], [w, s]]
        got = odds.buildings_in(ring, "hurricane")
        b = pd.DataFrame(got["buildings"])
        if not len(b):
            print("no NSI buildings in", label)
            continue
        b = b[b["occtype"].astype(str).str.startswith(("RES1", "RES2"))]  # houses and mobile homes
        b = b.sample(min(len(b), want * 2), random_state=SEED)
        miss = b["ground_ft"].isna()
        if miss.any():  # the structure inventory's ground height, else USGS 3DEP
            b.loc[miss, "ground_ft"] = _ground_ft(list(zip(b.loc[miss, "lon"], b.loc[miss, "lat"])))
        b = b[b["ground_ft"].notna() & (b["ground_ft"] >= SURGE_FT[ev])]
        b = b.head(want).copy()
        if not len(b):
            print("no houses above", SURGE_FT[ev], "ft in", label)
            continue
        b["gust_mph"] = _gusts(wind_file, b["lon"].to_numpy(), b["lat"].to_numpy())
        b["expected"] = [hazards.wind(g, {**r.to_dict(), "material": "manufactured (mobile) home" if str(r["occtype"]).startswith("RES2") else r["material"]}, "FL")[0]
                         for g, (_, r) in zip(b["gust_mph"], b.iterrows())]
        b["place"], b["event"] = label, ev
        rows.append(b)
        print(label, len(b), "houses above", SURGE_FT[ev], "ft; gust", round(b.gust_mph.min()), "-", round(b.gust_mph.max()))
    t = pd.concat(rows, ignore_index=True)
    t["key"] = "t" + t.index.astype(str)
    keep = [c for c in ("key", "place", "event", "lon", "lat", "ground_ft", "gust_mph", "expected", "material", "year_built", "stories", "foundation", "occtype", "v_ult", "flood_zone") if c in t]
    got = crops(S, t[keep], "targets")
    got.to_csv(S / "targets.csv", index=False)
    print("target houses with both photos:", len(got), "of", len(t))


def read(S: Path) -> None:
    from landfall import agent

    def img(path: Path) -> dict:
        return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()}}

    out_path = S / "reads.json"
    done = json.loads(out_path.read_text()) if out_path.exists() else {}
    todo = []
    for tag in ("calib", "targets"):
        if (S / f"{tag}.csv").exists():
            todo += [(tag, k) for k in pd.read_csv(S / f"{tag}.csv")["key"] if k not in done or "error" in done[k]]

    def one(item):
        tag, k = item
        parts = [{"type": "text", "text": READ}, {"type": "text", "text": "BEFORE:"}, img(S / tag / f"{k}_before.jpg"),
                 {"type": "text", "text": "AFTER:"}, img(S / tag / f"{k}_after.jpg")]
        err = ""
        for _ in range(3):
            try:
                txt, model = agent.muse_chat("muse-spark", [{"role": "user", "content": parts}], max_tokens=1200)
                a = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
                a["model"] = model
                return k, a
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        return k, {"error": err}

    with ThreadPoolExecutor(10) as ex:
        for k, a in ex.map(one, todo):
            done[k] = a
    out_path.write_text(json.dumps(done, indent=0))
    print("reads", len(done), "errors", sum("error" in a for a in done.values()))


def wilson(k: float, n: float, z: float = 1.645) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, c - h), min(1.0, c + h)


def score(S: Path) -> None:
    reads = json.loads((S / "reads.json").read_text())
    roof = lambda k: (reads.get(k) or {}).get("roof")  # noqa: E731
    c = pd.read_csv(S / "calib.csv")
    c["ai"] = c["key"].map(roof)
    c["ai_sure"] = c["key"].map(lambda k: (reads.get(k) or {}).get("sure"))
    c["ai_evidence"] = c["key"].map(lambda k: (reads.get(k) or {}).get("evidence"))
    c.to_csv(OUT / "aerial_wind_calib.csv", index=False)
    c = c[c["ai"].isin(["none", "minor", "damaged"])]
    c["ai_damaged"] = c["ai"] == "damaged"
    dmg, und = c[c.obs_roof_damaged == 1], c[c.obs_roof_damaged == 0]
    sens, fa = dmg.ai_damaged.mean(), und.ai_damaged.mean()
    sure = c["ai_damaged"] & (c["ai_sure"] >= 0.8)  # only the reads the AI calls sure
    sure_rates = {"hit_rate": round(float(sure[c.obs_roof_damaged == 1].mean()), 3), "false_alarm_rate": round(float(sure[c.obs_roof_damaged == 0].mean()), 3)}
    by_storm = [{"storm": ev, "damaged": int((g.obs_roof_damaged == 1).sum()), "found": int(g[g.obs_roof_damaged == 1].ai_damaged.sum()),
                 "undamaged": int((g.obs_roof_damaged == 0).sum()), "false_alarms": int(g[g.obs_roof_damaged == 0].ai_damaged.sum())}
                for ev, g in c.groupby("event")]
    t = pd.read_csv(S / "targets.csv")
    t["ai"] = t["key"].map(roof)
    t["ai_evidence"] = t["key"].map(lambda k: (reads.get(k) or {}).get("evidence"))
    t.to_csv(OUT / "aerial_wind.csv", index=False)
    r = t[t["ai"].isin(["none", "minor", "damaged"])].copy()
    bands = []
    for lo, hi in ((60, 70), (70, 80), (80, 90), (90, 100)):
        g = r[(r.gust_mph >= lo) & (r.gust_mph < hi)]
        if not len(g):
            continue
        k, n = int((g.ai == "damaged").sum()), len(g)
        raw = k / n
        # Rogan-Gladen: true share = (AI share - false alarms) / (hit rate - false alarms)
        true = min(1.0, max(0.0, (raw - fa) / (sens - fa))) if sens > fa else None
        lo_r, hi_r = wilson(k, n)
        rng = [round(max(0.0, (x - fa) / (sens - fa)), 3) if sens > fa else None for x in (lo_r, hi_r)]
        bands.append({"from": lo, "to": hi, "houses": n, "ai_damaged": k, "ai_share": round(raw, 3), "corrected_share": round(true, 3) if true is not None else None,
                      "corrected_range": rng, "landfall_share": round(float(g.expected.mean()), 3), "landfall": round(float(g.expected.sum()), 1),
                      "places": sorted(g.place.unique().tolist())})
    out = {"calibration": {"houses": int(len(c)), "damaged": int(len(dmg)), "hit_rate": round(sens, 3), "false_alarm_rate": round(fa, 3),
                           "when_sure": sure_rates, "by_storm": by_storm},
           "targets": {"houses": int(len(r)), "cant_tell": int((t.ai == "can't tell").sum()), "places": [p[0] for p in PLACES]},
           "bands": bands}
    (OUT / "aerial_wind.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    S = Path(sys.argv[1])
    S.mkdir(parents=True, exist_ok=True)
    stage = sys.argv[2] if len(sys.argv) > 2 else "all"
    for name, fn in (("calib", calib), ("targets", targets), ("read", read), ("score", score)):
        if stage in (name, "all"):
            fn(S)
