"""Are Landfall's wind repair dollars right? Whole-state checks on Florida storms with public dollars.

Florida's Office of Insurance Regulation (OIR) publishes each storm's insured losses statewide
(https://floir.gov/tools-and-data/catastrophe-reporting). For Helene 2024 and Milton 2024 it splits
the dollars by line of business, so the residential property dollars (homeowners, dwelling, mobile
homeowners, commercial residential) are known. Homeowners policies don't cover flood, so these are
wind (and rain through a broken roof). For Idalia 2023 only the all-lines total is given; the
residential part is bracketed by the residential share of claims (low) and the whole total (high).

Insured dollars leave out deductibles and homes with no insurance, so they are a floor for what the
repairs cost. FEMA's verified repairs for uninsured owners (OpenFEMA IHP Valid Registrations v2, owners,
inspected, no homeowners insurance, no flood damage) are added to the floor. The upper end adds the
Florida hurricane deductible (2% of the dwelling's value, the smallest allowed under Florida Statutes
627.701, for each residential claim) to the insured dollars, then grosses up for the Florida homes with
no homeowners insurance.

Landfall's side: a fixed random sample of Florida's houses and mobile homes (USACE National Structure
Inventory RES1/RES2: one 0.04-degree box drawn at random in every 0.2-degree box over Florida, so each
home stands for 25), the storm's peak gust at each from Landfall's own storm model (climate.pass_by on the
HURDAT2 best track, as "Over the years" uses it), and hazards.wind's repair share x hazards.rebuild_value,
the same numbers the square panel adds up.

  PYTHONPATH=. python scripts/research_wind_dollars.py [--forms]

--forms also scores other ways of turning the damage odds into dollars (eval/research/wind_dollars.json
"forms"). Writes eval/research/wind_dollars.json and wind_dollars.md.
"""
from __future__ import annotations

import json
import math
import random
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
FL_BOX = (-87.7, 24.4, -79.9, 31.1)
TILE, SUB = 0.2, 0.04
WEIGHT = (TILE / SUB) ** 2  # each sampled home stands for this many
DEDUCTIBLE = 0.02  # Florida Statutes 627.701: hurricane deductibles of $500, 2%, 5% or 10% of dwelling coverage; 2% the smallest percentage
# Share of Florida homes with homeowners insurance: owner-occupied homes with a mortgage must carry it; Census
# ACS 2022 B25081 gives the share with a mortgage (computed below); homes without a mortgage are counted
# insured or not in the two ends of the bracket.

# OIR data calls (statewide). residential = Residential Property dollars where OIR splits them by line.
STORMS = {
    "Idalia 2023": {"id": "AL102023", "dr": 4734, "as_of": "2023-11-16", "total": 309_530_946, "claims": 25_047,
                    "residential_claims": 17_005, "residential": None},
    "Helene 2024": {"id": "AL092024", "dr": 4828, "as_of": "2025-06-10", "total": 2_584_892_782, "claims": 155_182,
                    "residential_claims": 72_037, "residential": 567_473_233},
    "Ian 2022": {"id": "AL092022", "dr": 4673, "as_of": "2025-03-04", "total": 22_235_966_358, "claims": 789_066,
                 "residential_claims": 565_101, "residential": None},
    "Milton 2024": {"id": "AL142024", "dr": 4834, "as_of": "2025-12-09", "total": 5_615_415_911, "claims": 385_146,
                    "residential_claims": 304_408, "residential": 4_037_291_278},
}


def sample() -> pd.DataFrame:
    p = RAW / "fl_nsi_sample.csv"
    if p.exists():
        return pd.read_csv(p, dtype={"cbfips": str})
    from landfall.structures import _query

    rng = random.Random(20261218)
    w, s, e, n = FL_BOX
    boxes = []
    for x in np.arange(w, e, TILE):
        for y in np.arange(s, n, TILE):
            ox, oy = rng.randrange(int(TILE / SUB)) * SUB, rng.randrange(int(TILE / SUB)) * SUB
            boxes.append((round(x + ox, 4), round(y + oy, 4), round(x + ox + SUB, 4), round(y + oy + SUB, 4)))

    def q(b):
        for _ in range(3):
            try:
                return _query(b, timeout=120)
            except Exception:  # noqa: BLE001
                continue
        return []

    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(q, boxes))
    keep = ("fd_id", "x", "y", "cbfips", "occtype", "bldgtype", "found_type", "num_story", "med_yr_blt", "val_struct", "sqft")
    d = pd.DataFrame([{k: r.get(k) for k in keep} for g in got for r in g]).drop_duplicates("fd_id")
    d["cbfips"] = d["cbfips"].astype(str)
    d = d[d["cbfips"].str.startswith("12") & d["occtype"].astype(str).str.startswith(("RES1", "RES2"))]
    RAW.mkdir(parents=True, exist_ok=True)
    d.to_csv(p, index=False)
    return d


def weights(d: pd.DataFrame) -> np.ndarray:
    """How many homes each sampled home stands for. The random boxes over- or under-sample a county's
    density, so each county's sampled homes are scaled to its houses and mobile homes in Census ACS
    2022 5-year B25024 (1-unit detached + attached + mobile home)."""
    import build_idalia_check as bic

    p = RAW / "acs2022_B25024_fl_county.json"
    if not p.exists():
        p.write_bytes(bic.get("https://data.census.gov/api/access/data/table?id=ACSDT5Y2022.B25024&g=0400000US12$0500000"))
    rows = json.loads(p.read_text())["response"]["data"]
    h = rows[0]
    homes = {r[h.index("GEO_ID")][-3:]: sum(float(r[h.index(k)]) for k in ("B25024_002E", "B25024_003E", "B25024_010E")) for r in rows[1:]}
    cty = d["cbfips"].astype(str).str[2:5]
    n = cty.value_counts()
    return np.array([homes.get(c, 0) / n[c] if c in homes else WEIGHT for c in cty])


def gusts(storm_id: str, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    from landfall import climate

    s = next(v for v in climate.tracks()["storms"] if v["id"] == storm_id)
    # on a 0.02-degree grid (about a mile), then each home takes its grid point's gust
    gx, gy = np.round(lon / 0.02) * 0.02, np.round(lat / 0.02) * 0.02
    cells = {}
    for x, y in set(zip(gx.round(3), gy.round(3))):
        r = climate.pass_by(s, float(x), float(y))
        cells[(x, y)] = r["gust_mph"] if r else 0.0
    return np.array([cells[(x, y)] for x, y in zip(gx.round(3), gy.round(3))])


def fema_uninsured(dr: int) -> float:
    import build_idalia_check as bic

    p = RAW / f"ihp_owners_{dr}.csv"
    if not p.exists():
        cols = ("disasterNumber,censusGeoid,ownRent,residenceType,inspnReturned,rpfvl,waterLevel,floodDamage,homeOwnersInsurance")
        rows, skip = [], 0
        while True:
            q = urllib.parse.urlencode({"$filter": f"disasterNumber eq {dr} and ownRent eq 'O'", "$select": cols, "$top": 10000, "$skip": skip})
            page = json.loads(bic.get(f"{bic.FEMA}?{q}"))["IndividualsAndHouseholdsProgramValidRegistrations"]
            rows += page
            skip += len(page)
            if len(page) < 10000:
                break
        pd.DataFrame(rows).to_csv(p, index=False)
    r = pd.read_csv(p)
    m = (r["residenceType"].isin(bic.HOMES) & (r["inspnReturned"] == True) & (r["homeOwnersInsurance"] == False)  # noqa: E712
         & (r["floodDamage"] != True) & (r["waterLevel"].fillna(0) == 0))  # noqa: E712
    return float(r.loc[m, "rpfvl"].sum())


def _old_loss(gust: float, b: dict, d: float, s: float, loss: float, shift: float) -> float:
    """The repair share before Dec 18: Hazus's whole repair cost at the gust where Hazus gives the same
    chance of damage (plus the same fallen-tree repairs)."""
    from landfall import hazards

    xs = hazards._table("hazus_wind.json")["speeds_mph"]
    rows = hazards._wind_odds(hazards.wind_key(b, "FL"))
    keep = hazards.TREE_LEVEL_SHIFT
    hazards.TREE_LEVEL_SHIFT = shift
    t = hazards.tree_chance(gust, b)
    hazards.TREE_LEVEL_SHIFT = keep
    d0 = 1 - (1 - d) / (1 - t) if t < 1 else d  # the wind-only chance, before trees
    if gust <= hazards.CAL_ZERO_MPH and abs(d0 - hazards._interp(xs, list(rows[0]), gust)) < 1e-12:
        return loss
    dr, lr = list(rows[0]), list(rows[2])
    if d0 <= dr[0]:
        m = lr[0] * d0 / dr[0] if dr[0] > 0 else hazards._interp(xs, lr, gust)
    else:
        m = lr[-1]
        for i in range(1, len(xs)):
            if dr[i] >= d0:
                lo, hi = dr[i - 1], dr[i]
                m = hazards._interp(xs, lr, xs[i - 1] + (xs[i] - xs[i - 1]) * ((d0 - lo) / (hi - lo) if hi > lo else 1.0))
                break
    return m + (1 - d0) * t * hazards.tree_repair_share()


def mortgage_share() -> float:
    """Owner-occupied Florida homes with a mortgage (Census ACS 2022 5-year B25081, state)."""
    import build_idalia_check as bic

    p = RAW / "acs2022_B25081_fl.json"
    if not p.exists():
        p.write_bytes(bic.get("https://data.census.gov/api/access/data/table?id=ACSDT5Y2022.B25081&g=0400000US12"))
    t = json.loads(p.read_text())
    rows = t["response"]["data"] if "response" in t else t["data"]
    head, vals = rows[0], rows[1]
    total, withm = float(vals[head.index("B25081_001E")]), float(vals[head.index("B25081_002E")])
    return withm / total


def main() -> None:
    from landfall import hazards
    from landfall.structures import FOUNDATION, MATERIAL

    hazards.USE_CALIBRATION = True
    forms = "--forms" in sys.argv
    d = sample()
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")
    d["rebuild"] = [hazards.rebuild_value(v) or 0 for v in d["val_struct"]]
    d["w"] = weights(d)
    xs = hazards._table("hazus_wind.json")["speeds_mph"]
    insured_low = mortgage_share()
    out = {"made": "2026-12-18", "homes_sampled": len(d), "each_stands_for": WEIGHT, "storms": []}
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    for name, st in STORMS.items():
        if only and not any(o.lower() in name.lower() for o in only):
            continue
        g = gusts(st["id"], d["x"].to_numpy(), d["y"].to_numpy())
        hit = g >= 50
        rows = []
        for r, gu in zip(d[hit].itertuples(), g[hit]):
            b = {"material": "manufactured (mobile) home" if r.mobile else MATERIAL.get(r.bldgtype), "foundation": FOUNDATION.get(r.found_type),
                 "stories": r.num_story, "year_built": int(r.med_yr_blt) if r.med_yr_blt == r.med_yr_blt and r.med_yr_blt else None}
            dmg, sev, loss = hazards.wind(float(gu), b, "FL")
            hz = [hazards._interp(xs, list(row), float(gu)) for row in hazards._wind_odds(hazards.wind_key(b, "FL"))]
            shift = hazards.TREE_LEVEL_SHIFT
            hazards.TREE_LEVEL_SHIFT = 0.0  # the tree odds as fit on Valdosta, before the Florida level shift
            d0, s0, l0 = hazards.wind(float(gu), b, "FL")
            hazards.TREE_LEVEL_SHIFT = shift
            rows.append((gu, dmg, sev, loss, hz[0], hz[1], hz[2], _old_loss(float(gu), b, d0, s0, l0, 0.0), l0, d0))
        a = np.array(rows) if rows else np.zeros((0, 10))
        v = d.loc[hit, "rebuild"].to_numpy()
        wt = d.loc[hit, "w"].to_numpy()
        lf = float((a[:, 3] * v * wt).sum())
        fema = fema_uninsured(st["dr"])
        res_low = st["residential"] if st["residential"] else st["total"] * st["residential_claims"] / st["claims"]
        res_high = st["residential"] if st["residential"] else st["total"]
        mean_rebuild = float((v * wt).sum() / wt.sum()) if len(v) else 0
        low = res_low + fema
        high = (res_high + DEDUCTIBLE * mean_rebuild * st["residential_claims"]) / insured_low + fema
        bands = []
        for lo, hi in ((50, 70), (70, 90), (90, 110), (110, 130), (130, 999)):
            m = (a[:, 0] >= lo) & (a[:, 0] < hi)
            bands.append({"from": lo, "to": hi if hi < 999 else None, "homes": round(float(wt[m].sum())),
                          "damaged": round(float((a[m, 1] * wt[m]).sum())), "repairs": round(float((a[m, 3] * v[m] * wt[m]).sum()))})
        one = {"damaged_this_morning": round(float((a[:, 9] * wt).sum())), "storm": name, "oir_as_of": st["as_of"], "homes_50mph_plus": round(float(wt.sum())),
               "landfall_damaged": round(float((a[:, 1] * wt).sum())), "landfall_repairs": round(lf),
               "real_low": round(low), "real_high": round(high), "insured_residential": round(res_low) if st["residential"] else [round(res_low), round(res_high)],
               "residential_claims": st["residential_claims"], "fema_uninsured": round(fema),
               "ratio_to_low": round(lf / low, 2), "ratio_to_high": round(lf / high, 2), "in_bracket": bool(low <= lf <= high), "bands": bands}
        if forms:
            hd, hs, hl, dm, sv = a[:, 4], a[:, 5], a[:, 6], a[:, 1], a[:, 2]
            from landfall import cost
            r2, r3 = cost.HAZUS_DS_RATIO[1], cost.HAZUS_DS_RATIO[2]
            # a severe home's cost where Hazus itself has severe damage: what Hazus's loss leaves after its moderate homes
            beff = np.where(hs >= 0.05, np.clip((hl - (hd - hs) * r2) / np.maximum(hs, 1e-9), r3, 1.0), r3)
            fm = {"landfall_now": a[:, 3], "this_morning": a[:, 7], "pr_164": a[:, 8], "hazus_alone": hl, "damage_states": (dm - sv) * r2 + sv * r3,
                  "damage_states_hazus_severe": (dm - sv) * r2 + sv * beff,
                  "hazus_or_damage_states": np.maximum(hl, (dm - sv) * r2 + sv * r3)}
            one["forms"] = {k: round(float((x * v * wt).sum())) for k, x in fm.items()}
        out["storms"].append(one)
        print(json.dumps({k: one[k] for k in one if k != "bands"}), flush=True)
    out["insured_share_low"] = round(insured_low, 3)
    if only:
        print(json.dumps(out, indent=1))
        return
    (OUT / "wind_dollars.json").write_text(json.dumps(out, indent=1) + "\n")
    def m(x):
        return f"${x / 1e9:.2f}B" if x >= 1e9 else f"${x / 1e6:.0f}M"
    rows = []
    for o in out["storms"]:
        f = o.get("forms", {})
        rows.append(f"| {o['storm']} | {o['homes_50mph_plus']:,} | {o['landfall_damaged']:,} | {m(o['real_low'])} to {m(o['real_high'])} | "
                    + " | ".join(f"{m(f[k])} ({f[k] / o['real_low']:.2f}x)" for k in ("this_morning", "pr_164", "landfall_now", "hazus_alone") if k in f) + " |")
    (OUT / "wind_dollars.md").write_text(f"""# Wind repair dollars against what Florida storms really cost (Dec 18 2026)

Made by `scripts/research_wind_dollars.py --forms`. {out['homes_sampled']:,} Florida houses and mobile homes sampled from the
National Structure Inventory (scaled to each county's houses and mobile homes, Census ACS B25024); gusts from Landfall's storm model on the HURDAT2 track.

Real dollars, as a bracket: the low end is Florida OIR's insured residential property losses (Helene, Milton: as
reported by line; Idalia, Ian: all lines x the residential share of claims) plus FEMA's verified repairs for
uninsured owners. The high end adds a 2% hurricane deductible per residential claim and grosses up for homes with
no homeowners insurance, counting only mortgaged homes ({100 * insured_low:.0f}%, Census ACS B25081) as surely insured.

| Storm | Homes with 50+ mph gusts | Landfall damaged | Real | This morning (x low) | After PR 164 | Now, with Florida tree level | Hazus alone |
|---|---|---|---|---|---|---|---|
""" + "\n".join(rows) + """

"This morning": each damaged home carried Hazus's whole repair cost at the gust where Hazus gives the same chance of
damage (about 39% of its rebuild cost), with the tree odds as fit on Valdosta. "After PR 164": costed by damage state,
damaged but not badly at Hazus's 10% of rebuild cost, badly damaged at 44.7% (cost.HAZUS_DS_RATIO). "Now": that, with
the tree odds at their Florida level (hazards.TREE_LEVEL_SHIFT, scripts/research_low_wind_count.py).
The forms were compared on these same four storms, and none has a fitted number.

What is left over is mostly high-wind counties where even the wind-only count tops the claims (eval/research/low_wind_count.md):
Helene in Taylor, Suwannee and Hamilton, Milton in Manatee, Sarasota and Charlotte, Ian in Highlands and DeSoto.
""")


if __name__ == "__main__":
    main()
