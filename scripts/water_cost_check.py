"""Check Landfall's interior water repair dollars against real flood insurance payouts.

Landfall gives flooded buildings an expected repair cost for the water inside (drywall, insulation
and wood panels that must be torn out): hazards.water_repair_share, the FEMA Hazus Flood FIA building
depth-damage curve read where the water is above the first floor. This compares that with what the
National Flood Insurance Program paid on building claims (OpenFEMA NfipClaims v3, the redacted claims
formerly called FimaNfipClaims) in three surveyed towns:

    Cedar Key (zip 32625) and Horseshoe Beach (32648): Hurricane Helene, Sept 26-27, 2024
    Fort Myers Beach (33931): Hurricane Ian, Sept 28-29, 2022

Predicted side: the surveyed buildings of each town in eval/research/buildings.csv, with the water
depth above the ground the survey measured (water_ft) and the National Structure Inventory rebuild cost
(value). "As Landfall runs": the first floor is unknown, so it averages over surveyed first-floor
heights for that foundation, as the app does. "Floor known": the survey's own first-floor elevation.

Bar, stated before the numbers were computed: per-building mean, predicted water repair dollars per
predicted wet building (each building's dollars capped at $250,000, the NFIP limit for a home) against
the mean NFIP building payment per claim with a payment, for the storm's own claims in that zip. Within
a factor of 2 (ratio 0.5 to 2) in at least 2 of the 3 towns: supported. Otherwise: rough.

Caveats the comparison can't remove: NFIP pays only insured buildings (take-up is partial and
skewed to mortgaged, flood-zone homes), pays after a deductible and up to the coverage bought (often
less than full value), and the zip is not exactly the surveyed area. NFIP building payments also include
some damage that isn't interior (foundation, outside walls), so they should run somewhat above an
interior-only number when the curve is right.

Run: python scripts/water_cost_check.py   (fetches the claims once into eval/research/nfip_claims.csv)
Writes eval/research/water_cost.json.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from landfall import hazards  # noqa: E402

CLAIMS = ROOT / "eval" / "research" / "nfip_claims.csv"
OUT = ROOT / "eval" / "research" / "water_cost.json"
API = "https://www.fema.gov/api/open/v3/NfipClaims"
TOWNS = [  # town in buildings.csv, zip, year of loss, NFIP flood event, survey event
    ("Cedar Key", "32625", 2024, "Hurricane Helene", "Helene 2024"),
    ("Horseshoe Beach", "32648", 2024, "Hurricane Helene", "Helene 2024"),
    ("Fort Myers Beach", "33931", 2022, "Hurricane Ian", "Ian 2022"),
]
KEEP = ["reportedZipCode", "dateOfLoss", "yearOfLoss", "floodEvent", "occupancyType", "amountPaidOnBuildingClaim",
        "buildingDamageAmount", "buildingPropertyValue", "totalBuildingInsuranceCoverage", "waterDepth",
        "numberOfFloorsInTheInsuredBuilding", "elevatedBuildingIndicator", "ratedFloodZone"]
NFIP_CAP = 250_000  # NFIP building coverage limit for a home (residential)


def fetch() -> pd.DataFrame:
    rows = []
    for _town, z, y, _ev, _s in TOWNS:
        q = urllib.parse.urlencode({"$filter": f"reportedZipCode eq '{z}' and yearOfLoss eq {y}", "$top": 10000})
        with urllib.request.urlopen(f"{API}?{q}", timeout=120) as r:
            rows += json.load(r)["NfipClaims"]
    d = pd.DataFrame(rows)[KEEP]
    d["dateOfLoss"] = d["dateOfLoss"].str[:10]
    d.to_csv(CLAIMS, index=False)
    return d


def building(r) -> dict:
    return {"foundation": r["foundation"] if isinstance(r["foundation"], str) else None, "stories": int(r["stories"] or 1),
            "flood_zone": r["flood_zone"] if isinstance(r["flood_zone"], str) else None,
            "year_built": int(r["year_built"]) if r["year_built"] == r["year_built"] else None}


def score(claims: pd.DataFrame, bs: pd.DataFrame, calibrated: bool) -> dict:
    """calibrated: the fit to other storms' claims (scripts/build_water_cal.py: surge raises the curve, the
    inventory value is raised to full rebuild cost); otherwise the plain FIA curve on the inventory value."""
    hazards.USE_WATER_CAL = calibrated
    k = hazards.rebuild_factor()
    out = {"towns": []}
    for town, z, _y, ev, sev in TOWNS:
        c = claims[(claims["reportedZipCode"] == z) & (claims["floodEvent"] == ev)]
        paid = c[c["amountPaidOnBuildingClaim"] > 0]
        g = bs[(bs["town"] == town) & (bs["event"] == sev) & bs["water_ft"].notna() & (bs["value"] > 0)]
        app_s = app_d = app_w = app_dc = known_d = known_dc = known_w = 0.0
        n_known = 0
        for _i, r in g.iterrows():
            b = building(r)
            x = float(r["water_ft"])
            val = r["value"] * k
            wet = hazards.flood_at([x], b, surge=True)[3] if x > 0 else 0.0
            share = hazards.water_repair_share([x], b, surge=calibrated)
            app_w += wet
            app_d += share * val
            app_s += share
            app_dc += hazards.water_repair_share([x], b, cap=NFIP_CAP / val, surge=calibrated) * val  # each outcome at most the NFIP limit
            if r["first_floor_navd_ft"] == r["first_floor_navd_ft"]:
                above = r["water_surface_ft"] - r["first_floor_navd_ft"]
                n_known += 1
                if above > 0:
                    s2 = hazards.water_repair_at_floor(above, b, x if calibrated else None)
                    known_w += 1
                    known_d += s2 * val
                    known_dc += min(s2 * val, NFIP_CAP)
        per_claim = float(paid["amountPaidOnBuildingClaim"].mean()) if len(paid) else None
        per_wet = app_dc / app_w if app_w else None
        res = {
            "town": town, "zip": z, "storm": ev,
            "surveyed_buildings_with_value": int(len(g)),
            "median_rebuild_value": round(float(g["value"].median() * k)),
            "predicted_wet_buildings": round(app_w, 1),
            "predicted_water_repair_dollars": round(app_d),
            "predicted_water_repair_dollars_capped": round(app_dc),
            "predicted_per_wet_building": round(app_d / app_w) if app_w else None,
            "predicted_per_wet_building_capped": round(per_wet) if per_wet else None,
            "floor_known_buildings": n_known,
            "floor_known_wet": int(known_w),
            "floor_known_per_wet_building_capped": round(known_dc / known_w) if known_w else None,
            "nfip_claims": int(len(c)),
            "nfip_paid_claims": int(len(paid)),
            "nfip_building_paid_total": round(float(paid["amountPaidOnBuildingClaim"].sum())),
            "nfip_mean_paid_per_claim": round(per_claim) if per_claim else None,
            "nfip_median_paid_per_claim": round(float(paid["amountPaidOnBuildingClaim"].median())) if len(paid) else None,
            "nfip_mean_damage_assessed": round(float(paid["buildingDamageAmount"].mean())) if len(paid) else None,
            "nfip_share_at_250k_or_more": round(float((paid["amountPaidOnBuildingClaim"] >= 249_000).mean()), 2) if len(paid) else None,
            "nfip_median_damage_share_of_property_value": round(float((paid["buildingDamageAmount"] / paid["buildingPropertyValue"]).where(paid["buildingPropertyValue"] > 0).median()), 2) if len(paid) else None,
        }
        # after the fact, not part of the bar: single-family claims only (OpenFEMA occupancy 1 or 11), which drops
        # condominium and business buildings whose policies go up to $500,000 or $250,000 per unit
        sf = paid[paid["occupancyType"].isin([1, 11])]
        res["nfip_single_family_paid_claims"] = int(len(sf))
        res["nfip_single_family_mean_paid"] = round(float(sf["amountPaidOnBuildingClaim"].mean())) if len(sf) else None
        res["nfip_single_family_median_property_value"] = round(float(sf["buildingPropertyValue"].median())) if len(sf) else None
        res["ratio_predicted_to_single_family"] = round(per_wet / res["nfip_single_family_mean_paid"], 2) if per_wet and len(sf) else None
        # repair share of value, which doesn't depend on whose value is right
        res["predicted_mean_share_if_wet"] = round(app_s / app_w, 2) if app_w else None
        ok = sf[sf["buildingPropertyValue"] > 0]
        res["nfip_single_family_mean_damage_share"] = round(float((ok["buildingDamageAmount"] / ok["buildingPropertyValue"]).clip(upper=1).mean()), 2) if len(ok) else None
        res["ratio_predicted_to_nfip"] = round(per_wet / per_claim, 2) if per_wet and per_claim else None
        res["within_factor_2"] = bool(res["ratio_predicted_to_nfip"] and 0.5 <= res["ratio_predicted_to_nfip"] <= 2)
        res["ratio_floor_known_to_nfip"] = (round(res["floor_known_per_wet_building_capped"] / per_claim, 2)
                                            if res["floor_known_per_wet_building_capped"] and per_claim else None)
        # second bar (set Dec 17 before the calibrated numbers were run): repair dollars, not payments. Predicted
        # per wet building, uncapped, against the adjusters' mean assessed building damage on single-family
        # claims (before the deductible and the coverage limit), within 0.67 to 1.5 in at least 2 of 3 towns
        sfd = float(sf["buildingDamageAmount"].mean()) if len(sf) else None
        res["nfip_single_family_mean_damage_assessed"] = round(sfd) if sfd else None
        res["ratio_predicted_uncapped_to_single_family_damage"] = round(app_d / app_w / sfd, 2) if app_w and sfd else None
        res["within_1_5"] = bool(res["ratio_predicted_uncapped_to_single_family_damage"] and 1 / 1.5 <= res["ratio_predicted_uncapped_to_single_family_damage"] <= 1.5)
        out["towns"].append(res)
    hits = sum(t["within_factor_2"] for t in out["towns"])
    out["towns_within_factor_2"] = hits
    out["verdict"] = "supported" if hits >= 2 else "rough"
    out["towns_within_1_5_of_assessed"] = sum(t["within_1_5"] for t in out["towns"])
    out["verdict_assessed"] = "supported" if out["towns_within_1_5_of_assessed"] >= 2 else "rough"
    hazards.USE_WATER_CAL = True
    return out


def main() -> dict:
    claims = pd.read_csv(CLAIMS, dtype={"reportedZipCode": str}) if CLAIMS.exists() else fetch()
    bs = pd.read_csv(ROOT / "eval" / "research" / "buildings.csv")
    out = {"source_claims": f"OpenFEMA NfipClaims v3 ({API}), fetched into {CLAIMS.relative_to(ROOT)}",
           "curve": hazards.WATER_REPAIR_SOURCE,
           "bar": "per-building mean within a factor of 2 (0.5 to 2) of the mean paid claim in at least 2 of 3 towns = supported, else rough",
           "bar_assessed": "uncapped per wet building within 0.67 to 1.5 of the mean assessed single-family building damage in at least 2 of 3 towns",
           "calibration": "scripts/build_water_cal.py, fit on Florida claims from storms other than Helene and Ian and zips other than these three",
           "before": score(claims, bs, calibrated=False), "after": score(claims, bs, calibrated=True)}
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    return out


if __name__ == "__main__":
    r = main()
    for k in ("before", "after"):
        for t in r[k]["towns"]:
            print(k, t["town"], "per wet", t["predicted_per_wet_building_capped"], "paid", t["nfip_mean_paid_per_claim"], "ratio", t["ratio_predicted_to_nfip"],
                  "| uncapped", t["predicted_per_wet_building"], "SF assessed", t["nfip_single_family_mean_damage_assessed"], "ratio", t["ratio_predicted_uncapped_to_single_family_damage"],
                  "| floor known", t["ratio_floor_known_to_nfip"], "| town total", t["predicted_water_repair_dollars_capped"], "paid total", t["nfip_building_paid_total"])
        print(k, r[k]["towns_within_factor_2"], r[k]["verdict"], r[k]["towns_within_1_5_of_assessed"], r[k]["verdict_assessed"])
