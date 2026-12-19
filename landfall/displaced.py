"""Homes people can't live in after a storm, from the area's repair share.

Hazus counts a home as uninhabitable by how badly the buildings around it are damaged. Its function, as fit by
Shakya, Bhowmik, Pang et al. (Clemson University, "A Framework for Estimating Hurricane-Induced Housing Demand",
eq. 5; NSF Public Access Repository par.nsf.gov/servlets/purl/10648061) for single-family homes: the share of homes
that can't be lived in is F(x) = 2 x^1.6 / (1 + x^2.6), x = the area's mean repair cost as a share of rebuild cost.
F(0.05) = 1.7%, F(0.1) = 5%, F(0.2) = 15%, F(0.5) = 57%, F(1) = 100%.
Checked on four Florida hurricanes (scripts/research_uninhabitable.py, eval/research/uninhabitable.md).
"""

from __future__ import annotations

import numpy as np

MULTI_POWER, MULTI_POWER_DEN = 1.3, 2.2  # apartments: F(x) = 2 x^1.3 / (1 + x^2.2), same paper
# What the check found (scripts/research_uninhabitable.py): FEMA's count of owners' homes it inspected and found
# unlivable (no flood) is a floor, since only owners who applied are in it.
CHECKED = ("Checked on four Florida hurricanes with Landfall's own winds: after Helene, Ian and Milton this gives 2.3 to 4.9 "
           "times the owners' homes FEMA inspected and found unlivable (a floor: only owners who applied), as it should. "
           "After Idalia it gave 12 times fewer: inland, where winds and fallen trees hit mobile homes, it runs low.")
SOURCE = ("Hazus uninhabitable-unit function for single-family homes, as fit by Shakya, Bhowmik, Pang et al., Clemson "
          "University (NSF Public Access Repository, par.nsf.gov/servlets/purl/10648061), eq. 5")
POWER, POWER_DEN = 1.6, 2.6  # F(x) = 2 x^1.6 / (1 + x^2.6)


def share_apartments(x):
    """Share of apartment units that can't be lived in, for a mean repair share x (0 to 1)."""
    x = np.clip(np.asarray(x, dtype=float), 0.0, 1.0)
    return 2 * x ** MULTI_POWER / (1 + x ** MULTI_POWER_DEN)


def rule() -> dict:
    """What the app needs to work it out for any disaster category it shows."""
    return {"houses": [POWER, POWER_DEN], "apartments": [MULTI_POWER, MULTI_POWER_DEN], "source": SOURCE, "checked": CHECKED}


def share(x):
    """Share of homes that can't be lived in, for a mean repair share x (0 to 1)."""
    x = np.clip(np.asarray(x, dtype=float), 0.0, 1.0)
    return 2 * x ** POWER / (1 + x ** POWER_DEN)
