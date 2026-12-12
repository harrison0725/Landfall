# Make a disaster, checked as a whole against Hurricane Helene

December 12, 2026. Step 2 of the December plan: every piece of the simulator had been checked on its own, but no drawn storm had been compared with a field survey as a whole.

**How.** `scripts/sim_helene_check.py` draws Helene the way a user would: the NHC best track from 24 hours before landfall to 12 hours after (9 points, 86 to 138 mph), a forward speed of 27 mph (from the track's last 12 hours before landfall), typical rain. It runs the simulator over the one-mile squares that hold the surveyed buildings of Cedar Key and Horseshoe Beach, exactly as the website does (buildings from the national building database). Each surveyed building is matched to the nearest simulator building within 30 m, and only matched buildings are compared with the engineers' survey (DesignSafe PRJ-6245). Results: `eval/sim_helene_check.json`.

Helene was a very large storm, so a user would set it to "large". "Average" is shown to see how much that one choice matters.

| Storm size | Town | Matched buildings | Found damaged | Predicted (90% range) | Inside? | Badly damaged: found / predicted (range) | Gust: simulator / measured | Water at buildings: simulator / measured |
|---|---|---|---|---|---|---|---|---|
| large | Cedar Key | 695 | 118 | 133 (70 to 254) | yes | 70 / 61 (31 to 118), yes | 100 / 85 mph | 0.0 / 4.3 ft |
| large | Horseshoe Beach | 304 | 220 | 155 (82 to 294) | yes | 161 / 64 (33 to 124), **no** | 122 / 99 mph | 0.8 / 10.0 ft |
| average | Cedar Key | 695 | 118 | 43 (22 to 85) | **no** | 70 / 25 (12 to 51), **no** | 82 / 85 mph | 0.0 / 4.3 ft |
| average | Horseshoe Beach | 304 | 220 | 84 (44 to 162) | **no** | 161 / 25 (12 to 51), **no** | 100 / 99 mph | 0.8 / 10.0 ft |

(Measured gust: the NIST/ARA wind field at each building. Measured water: depth above the ground from the gauge and high-water marks, as in `eval/research`. Medians over the matched buildings.)

**What this means.**

* **The plan's test passes, but for the wrong reason.** With the storm set to "large", the real count of damaged buildings is inside the 90% range at both towns. But the wind is 15 to 23 mph too strong and the water is far too low. The two errors cancel. Badly damaged buildings at Horseshoe Beach, which surge wrecked, come out at 64 against 161 found.
* **With the right wind, the water's absence shows.** Set to "average", the simulator's gusts match the measured ones within 3 mph at both towns, and the counts fall to 0.37 times the real ones, outside the range.
* **The surge rule is the problem.** The simulator puts Helene's water at about 6.6 ft above high tide at Cedar Key; the tide gauge measured 9.3 ft. At Horseshoe Beach it gives under 1 ft at the buildings, where about 10 ft was measured. The rule takes a share of the National Hurricane Center's worst-case Category 1 water at the square, by the storm's strongest onshore wind. It was fit to one tide gauge (Cedar Key, 35 storms) and doesn't know storm size (this was already listed as a limit in `eval/climate_check.md`).
* **Storm size probably matters.** For the 12 storms since 2004 that passed on the Gulf side of the Cedar Key gauge and have wind radii in HURDAT2, the rule's miss grows with the storm's size (the average 34-kt wind radius): correlation 0.66, and on average it is 1.0 ft too low. Helene, the largest (200 nm), was 2.7 ft too low. Twelve storms at one gauge are too few to fit a size term safely. Fixing it needs more gauges along the Gulf coast, so it joins step 4 of the plan (why water damage is off by town).

Next: fit the surge level to several Gulf tide gauges with storm size and onshore wind in it, then run this check again. Done when Helene's damaged and badly damaged counts both fall inside the range with the storm set to "large" **and** the water within about 2 ft of what was measured.
