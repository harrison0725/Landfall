"""Storm debris to clear: the US Army Corps of Engineers hurricane debris model.

    debris (cubic yards) = H x C x V x B x S

H households, C cubic yards per household for the storm's category where it hits, V tree cover,
B how much of the place is businesses, S rain. The Corps built it for planners to use just before a
hurricane, with an accuracy of about +/- 30% (USACE Hurricane Debris Estimating Model, as given in
state debris management plans, e.g. New Jersey DEP's and South Dakota DPS's appendices).

Landfall applies it to the buildings in a square:
* H: homes from the national structure inventory's use code (one per house or mobile home; for
  apartment buildings the middle of the Hazus unit range of the code, or the Florida tax roll's
  unit count where it has one).
* C: by the Saffir-Simpson category of the storm's wind at the square (the gust after inland
  decay, as a 1-minute wind). Under hurricane strength the Corps model gives no number.
* V: by the tree cover around the homes (USFS/NLCD tree canopy, median of the buildings). The
  Corps describes light cover as more ground showing than trees, medium as an even mix and heavy
  as trees hiding the ground; Landfall reads that as under a third, a third to two thirds, and
  over two thirds of the ground under tree crowns (an assumption: the Corps gives no percentages).
* B: by the share of the buildings that aren't homes (an assumption for the same reason: under
  10% light, 10-25% medium, over 25% heavy).
* S: 1.0 for a dry storm; the panel gives the wet-storm number (x1.3) beside it.

Checked against reported debris after three storms (scripts/check_debris.py, eval/debris_check.md): what was
reported came to 0.29 to 3.33 times Landfall's number, and Ian 2022 missed the reported range, so the panel
labels it rough and shows that spread as its range.
"""

from __future__ import annotations

import statistics

# Corps model factors (USACE Hurricane Debris Estimating Model)
CY_PER_HOUSEHOLD = {1: 2, 2: 8, 3: 26, 4: 50, 5: 80}
VEGETATION = {"light": 1.1, "medium": 1.3, "heavy": 1.5}
COMMERCIAL = {"light": 1.0, "medium": 1.2, "heavy": 1.3}
RAIN = {"dry": 1.0, "wet": 1.3}
ACCURACY = 0.30  # the Corps' own stated accuracy, +/-
# What was reported after Michael, Ian and Irma, as a multiple of Landfall's number (scripts/check_debris.py,
# eval/debris_check.json reported_to_landfall): far wider than the Corps' +/-30%, so the panel shows this.
CHECKED = (0.29, 3.33)
# Landfall's reading of the Corps' words (assumptions: the Corps gives no percentages)
TREE_THIRDS = (100 / 3, 200 / 3)  # % of ground under tree crowns: light / medium / heavy
NON_HOME_SHARE = (0.10, 0.25)  # share of buildings that aren't homes: light / medium / heavy
# Households in a building by the structure inventory's use code: Hazus occupancy classes
# (FEMA Hazus Inventory Technical Manual): RES3A duplex 2, RES3B 3-4 units, RES3C 5-9,
# RES3D 10-19, RES3E 20-49, RES3F 50+; the middle of each range (50+ counted as 60).
UNITS = {"RES1": 1, "RES2": 1, "RES3A": 2, "RES3B": 3.5, "RES3C": 7, "RES3D": 14.5, "RES3E": 34.5, "RES3F": 60}
GUST = 1.22  # 3-second gust / 1-minute wind (climate.GUST)
MPH_PER_KT = 1.15078
CAT_KT = [(64, 1), (83, 2), (96, 3), (113, 4), (137, 5)]  # Saffir-Simpson, as climate.CATS


def category(gust_mph: float) -> int:
    kt = gust_mph / GUST / MPH_PER_KT
    c = 0
    for lo, n in CAT_KT:
        if kt >= lo:
            c = n
    return c


def households(b: dict) -> float:
    occ = (b.get("occtype") or "").split("-")[0].upper()
    if not occ.startswith("RES"):
        return 0.0
    if occ.startswith("RES3") and b.get("res_units"):
        return float(b["res_units"])
    return float(UNITS.get(occ, UNITS.get(occ[:4], 1)))


def band(value: float | None, cuts: tuple[float, float]) -> str:
    if value is None:
        return "medium"
    return "light" if value < cuts[0] else "medium" if value < cuts[1] else "heavy"


def square(buildings: list[dict], gusts: dict[str, float]) -> dict | None:
    """Debris for each hurricane category the square's menu offers (gusts: category id -> gust
    at the square, mph). None when the square has no homes."""
    h = sum(households(b) for b in buildings)
    if not buildings or h <= 0:
        return None
    covers = [b["tree_cover"] for b in buildings if b.get("tree_cover") is not None and households(b) > 0]
    cover = statistics.median(covers) if covers else None
    non_home = sum(1 for b in buildings if households(b) == 0) / len(buildings)
    v, bb = band(cover, TREE_THIRDS), band(non_home, NON_HOME_SHARE)
    by = {}
    for cid, g in gusts.items():
        c = category(g)
        cy = h * CY_PER_HOUSEHOLD[c] * VEGETATION[v] * COMMERCIAL[bb] * RAIN["dry"] if c else None
        by[cid] = {"category_here": c, "cubic_yards": round(cy) if cy else None,
                   "wet_cubic_yards": round(cy * RAIN["wet"]) if cy else None,
                   "low": round(cy * CHECKED[0]) if cy else None, "high": round(cy * CHECKED[1]) if cy else None}
    return {"households": round(h), "tree_cover_pct": None if cover is None else round(cover), "vegetation": v,
            "non_home_share": round(non_home, 2), "business": bb, "by_category": by,
            "source": "US Army Corps of Engineers hurricane debris model: households x cubic yards "
                      "per household for the category here (2, 8, 26, 50, 80) x tree cover (1.1, 1.3, 1.5) x businesses (1.0, 1.2, 1.3) x rain (1.0, 1.3); "
                      "+/-30% by the Corps' own account",
            "checked": (f"Rough. Run on three past Florida storms, what was reported came to {CHECKED[0]:.1f} to {CHECKED[1]:.1f} times "
                        "Landfall's number: too low for Michael 2018 in Bay County, too high for Ian 2022 in Lee County (it missed "
                        "the reported range there), close for Irma 2017 in Lee County. The range shown is that spread."),
            "check": "eval/debris_check.md"}
