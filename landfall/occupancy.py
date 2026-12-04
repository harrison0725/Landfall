"""Who uses a home: owner lives there, vacation rental, second home or
rental, or possibly vacant.

No source has everyone's utility bills or rental status, and Zillow's data
can't be used this way (no public API; its terms forbid automated use). These
free official records get most of the way in Florida:

* Homestead exemption (county tax roll, statewide cadastral JV_HMSTD > 0):
  the owner swears it's their permanent home.
* Vacation rental licenses (Florida DBPR Division of Hotels and Restaurants,
  public lodging extracts, license types 2006 resort condominium and 2007
  resort dwelling): every short-term rental must be licensed, with its
  street address. Refreshed weekly by DBPR; kept here for 7 days.
* Street-photo upkeep (landfall/upkeep.py): a non-homestead, unlicensed home
  that looks run-down or empty is "possibly vacant".

* Apartments (tax-roll land use 003 multi-family 10+ units, 008 two to nine
  units not owner-lived, or shops with apartments above, with the roll's unit
  count; the structure inventory's RES3 elsewhere): renters' year-round homes.

Long-term rentals in houses and condos have no public registry, so they share a
label with second homes. In Cedar Key after Helene, homes labelled possibly vacant were badly
damaged six times as often as homes the owner lives in (33% vs 5%), with a
similar share in the surge zone (eval/vacancy_check.md). Both the homestead
list and the license list are today's, not the year of a past storm.
"""

from __future__ import annotations

import csv
import io
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

DBPR = "https://www2.myfloridalicense.com/sto/file_download/extracts/hrlodge{}.csv"
DISTRICTS = range(1, 8)
RENTAL_TYPES = {"2006", "2007"}  # resort condominium, resort dwelling: vacation rentals
CACHE = Path(os.environ.get("LANDFALL_DATA", "data")) / "cache" / "dbpr"
MAX_AGE_S = 7 * 24 * 3600
RESIDENTIAL = {f"00{i}" for i in range(1, 10)}  # DOR land use codes 001-009
MULTI_FAMILY = {"003", "008"}  # 10 or more units; 2 to 9 units
MIXED_USE = {"011", "012"}  # stores, or stores and offices, often with apartments above
_lock = threading.Lock()

LABELS = {
    "owner": "Owner lives here",
    "apartments": "Apartment building",
    "rental": "Vacation rental",
    "other": "Second home or rental",
    "vacant": "Possibly vacant",
}
MEANS = {
    "owner": "The owner claims it as their main home (homestead exemption on the tax roll).",
    "apartments": "Renters live here year-round: the tax roll lists it as apartments (multi-family) with its number of units.",
    "rental": "Licensed by the state as a vacation rental, so it's kept up for guests but often empty between stays.",
    "other": "Not the owner's main home and not a licensed vacation rental: a second home, a long-term rental, or empty.",
    "vacant": "Not the owner's main home, not a licensed rental, and the street photo shows neglect or no signs of use.",
}

_ORD = {"FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5", "SIXTH": "6", "SEVENTH": "7", "EIGHTH": "8", "NINTH": "9", "TENTH": "10"}
_TYPES = {"STREET": "ST", "ST": "ST", "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE", "ROAD": "RD", "RD": "RD", "DRIVE": "DR", "DR": "DR",
          "LANE": "LN", "LN": "LN", "COURT": "CT", "CT": "CT", "BOULEVARD": "BLVD", "BLVD": "BLVD", "HIGHWAY": "HWY", "HWY": "HWY",
          "PLACE": "PL", "PL": "PL", "CIRCLE": "CIR", "CIR": "CIR", "WAY": "WAY", "TERRACE": "TER", "TER": "TER", "TRAIL": "TRL",
          "TRL": "TRL", "LOOP": "LOOP", "PATH": "PATH", "PARKWAY": "PKWY", "PKWY": "PKWY"}


def norm(addr: str | None) -> str:
    """House number and street, the same way in the tax roll and DBPR's list:
    '211 Second Street Unit 4' and '211 2 ST' are both '211 2 ST'."""
    a = re.sub(r"[.,#]", " ", (addr or "").upper()).replace("STATE ROAD", "SR").replace("STATE RD", "SR")
    out: list[str] = []
    for t in a.split():
        t = _ORD.get(t, t)
        if out:
            t = re.sub(r"^(\d+)(ST|ND|RD|TH)$", r"\1", t)
            if t in _TYPES:
                out.append(_TYPES[t])
                break
        out.append(t)
    return " ".join(out) if out and out[0][:1].isdigit() else ""


def _district(d: int) -> bytes:
    import requests

    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"hrlodge{d}.csv"
    if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE_S:
        return path.read_bytes()
    try:
        r = requests.get(DBPR.format(d), timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
        return r.content
    except Exception:  # noqa: BLE001  (an old copy beats none)
        return path.read_bytes() if path.exists() else b""


@lru_cache(maxsize=1)
def _rentals(day: int) -> dict[str, dict[str, int]]:
    """{city: {normalized street address: licensed units}} for every licensed
    vacation rental. `day` keys the cache."""
    units: dict[tuple[str, str], set[str]] = {}
    for d in DISTRICTS:
        text = _district(d).decode("latin-1")
        for row in csv.DictReader(io.StringIO(text)):
            if row.get("License Type Code") in RENTAL_TYPES:
                street = row.get("Location Street Address") or ""
                k = norm(street)
                if k:
                    unit = " ".join([street.upper().split(k.split()[-1], 1)[-1] if k.split()[-1] in street.upper() else "", row.get("Location Address Line 2") or ""])
                    city = (row.get("Location City") or "").strip().upper()
                    units.setdefault((city, k), set()).add(re.sub(r"[^0-9A-Z]", "", unit.upper().split("/")[0].replace("UNIT", "")) or row.get("License Number", ""))
    out: dict[str, dict[str, int]] = {}
    for (city, k), us in units.items():
        out.setdefault(city, {})[k] = len(us)
    return out


def rentals() -> dict[str, dict[str, int]]:
    with _lock:
        return _rentals(int(time.time() // 86400))


def display_address(addr: str | None, city: str | None, building: bool = False) -> str | None:
    """'211 Second St, Cedar Key' from the tax roll's PHY_ADDR1 and PHY_CITY. For a
    condo building (many units on one footprint) the unit number is left off."""
    words = (addr or "").split()
    if not words or not words[0][:1].isdigit():
        return None
    if building:
        for i, w in enumerate(words[1:], 1):
            if w.upper() in _TYPES:
                words = words[: i + 1]
                break
    dirs = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
    street = " ".join(w.upper() if w.upper() in dirs else w if any(c.isdigit() for c in w) and not re.fullmatch(r"\d+(ST|ND|RD|TH)", w.upper()) else w.capitalize() for w in words)
    street = re.sub(r"\b(\d+)(St|Nd|Rd|Th)\b", lambda m: m.group(1) + m.group(2).lower(), street)
    return f"{street}, {city.strip().title()}" if city and city.strip() else street


def mark(rows: list[dict]) -> None:
    """Set r["vacation_rental"] from the tax-roll address each building got
    (r["_addr"], r["_city"]), and the address to show on the building's card."""
    try:
        lic = rentals() if any(r.get("_addr") for r in rows) else {}
    except Exception:  # noqa: BLE001
        lic = {}
    # condo buildings: many units share one street address, and one licensed unit
    # shouldn't make the whole building a rental, so go by the share of its units
    for r in rows:
        addr, city = r.pop("_addr", None), (r.pop("_city", None) or "").strip().upper()
        n_units, hmst_units = r.pop("_units", 1), r.pop("_hmst_units", None)
        shown = display_address(addr, city, building=r.get("land_use") == "004" and n_units > 1)
        if shown:
            r["address"] = shown
        if addr is None or not lic:
            continue
        licensed = lic.get(city, {}).get(norm(addr), 0)
        if r.get("land_use") == "004" and n_units > 1:
            r["vacation_rental"] = licensed / n_units >= 0.5
            r["units"], r["units_licensed"] = n_units, min(licensed, n_units)
            if hmst_units is not None:
                r["homestead"] = hmst_units / n_units >= 0.5
        else:
            r["vacation_rental"] = licensed > 0


def label(r: dict) -> str | None:
    """owner / apartments / rental / other / vacant, or None when it isn't a
    home or there's no tax-roll record for it."""
    lu, units = r.get("land_use"), r.get("res_units") or 0
    occtype = (r.get("occtype") or "").upper()
    if r.get("homestead") is None:
        # no Florida tax roll: the structure inventory still knows apartment buildings
        return "apartments" if occtype.startswith("RES3") else None
    # apartments: a whole building of renters' year-round homes, never "second home" or
    # "vacant" from one street photo. Duplexes to 9 units the owner lives in stay "owner".
    if lu == "003" or (lu in MIXED_USE and units >= 2) or (lu == "008" and not r["homestead"] and not r.get("vacation_rental")):
        return "apartments"
    if lu not in RESIDENTIAL:
        return "apartments" if occtype.startswith("RES3") and lu != "004" else None
    if r.get("vacation_rental"):
        return "rental"
    if r["homestead"]:
        return "owner"
    u = r.get("upkeep") or {}
    if u.get("looks_vacant") == "yes" or u.get("condition") in ("poor", "derelict") or (u.get("points") or 0) >= 3:
        return "vacant"
    return "other"
