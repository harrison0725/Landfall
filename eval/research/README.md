# Testing Landfall's damage odds on storms it never saw

November 2026, Seokhwan Jang. Research with Prof. David Prevatt (University of Florida).

Landfall predicts how many buildings a disaster will damage. It works from how and when each building was built, plus the storm's wind and water. Until now, every check used one storm in one town: Hurricane Helene at Cedar Key. This folder tests Landfall on 7,431 surveyed buildings from six hurricanes in seven places. It also calibrates Landfall's damage odds against those surveys and puts 90% ranges on the counts. Then it asks two questions: does knowing how and when a building was built help, and how good is the AI at reading buildings?

Reproduce:

```
pip install -e .[dev,research]
python scripts/research_data.py   # downloads ~30 MB to data/research_raw/, writes buildings.csv
python scripts/research_eval.py   # results.json, predictions.csv, landfall/history/calibration.json
python scripts/research_ai.py     # ai_accuracy.json
```

## Data

| Place | Storm | Buildings | Survey | What "damaged" means |
|---|---|---|---|---|
| Cedar Key, FL | Helene 2024 | 771 | Anton et al., DesignSafe PRJ-6245 ([doi](https://doi.org/10.17603/ds2-q4n1-rf48)) | roof, walls/floors or foundation at damage state 2+ (DS4+ = badly) |
| Horseshoe Beach, FL | Helene 2024 | 313 | same | same |
| Fort Myers Beach, FL | Ian 2022 | 3,407 | Figueira et al., PRJ-5700 ([doi](https://doi.org/10.17603/ds2-c1g8-qy41)) | same scale and method |
| Panhandle, FL | Michael 2018 | 547 | WiSPD v1.0, Roueche, Nakayama, Kijewski-Correa, Prevatt, PRJ-4186 ([doi](https://doi.org/10.17603/ds2-ety5-qv78)) | StEER wind rating 2+ (3+ = badly) |
| Lake Charles area, LA | Laura 2020 | 424 | same | same |
| Florida Keys and SW FL | Irma 2017 | 836 | same | same |
| Rockport area, TX | Harvey 2017 | 1,133 | same | same |

All surveys are Open Data Commons Attribution. For each building, the table keeps only what Landfall could know before a storm:

* walls, foundation and stories from the National Structure Inventory fields;
* year built from the county tax roll;
* the FEMA flood zone;
* the ASCE 7-10 design wind speed;
* distance to the coast.

The storm's hazard at each building:

* **Wind:** the NIST/ARA wind fields (3-second peak gust at 10 m over open ground, fit to each storm's station data). For WiSPD, the per-house gusts that come with the data. At Cedar Key the NIST/ARA field gives 85 mph; NOAA station CKYF1 measured 84 mph.
* **Water:**
  * Cedar Key: 10.9 ft NAVD88, from a USGS high-water mark and NOAA gauge 8727520.
  * Fort Myers Beach: the survey's own fit to USGS and StEER high-water marks.
  * Horseshoe Beach: no USGS mark exists. We used NHC's report of 8 to 12 ft above the ground, which makes Horseshoe Beach the least certain place.

**Year built for destroyed houses (the missing 2024 tax roll).** The 2026 Levy County roll dropped 89 Cedar Key buildings, and 37 of them were badly damaged. The 2024 roll isn't online: the Florida Department of Revenue's data portal needs a login, and the historical parcel services only cover Collier County. Two other sources filled 33 of the 89:

* the county's effective year built from the survey's property records (17 buildings; 10 more said year 0 and are left unknown);
* the University of Florida Envision Heritage survey of Cedar Key, done in 2021 before the storm (16 more).

With these, Cedar Key has a year for 93% of buildings (was 88%), including 73% of the badly damaged ones. The remaining 56 need a records request to the Levy County Property Appraiser for the 2024 roll.

## 1. Unseen storms: Landfall today vs learned from other storms

There are two versions:

* **v1** is Landfall as it was: raw Hazus wind odds, plus water-damage rates and first-floor heights measured only at Cedar Key.
* **v2** learns from the other places in two ways:
  * The Hazus wind odds are recalibrated against roof damage on buildings that only saw wind: `logit p = a + b·logit(Hazus) + c·[built 2002+] + d·[built 1976-2001]`.
  * Water damage becomes a logistic model in five things: water depth above the first floor, water depth above the ground (deeper water carries bigger waves), V zone, and build era (2002 or later; 1976-2001). First-floor heights are pooled from all surveyed towns.

**Every place is predicted with v2 numbers fit without that place.** Cedar Key in v1 uses its own survey split in two halves.

**Damaged buildings (found vs predicted)**

| Place | Buildings | Gust mph | Water ft | Found | v1 | v2 | Log loss v1 → v2 | AUC v1 → v2 |
|---|---|---|---|---|---|---|---|---|
| Horseshoe Beach (Helene) | 313 | 99 | 10.0 | 226 | 92 | 163 | 1.08 → 0.62 | 0.46 → 0.73 |
| Cedar Key (Helene) | 771 | 85 | 4.5 | 139 | 135 | 243 | 0.46 → 0.50 | 0.69 → 0.71 |
| Fort Myers Beach (Ian) | 3,407 | 101 | 8.9 | 1,652 | 1,070 | 2,321 | 0.73 → 0.74 | 0.64 → 0.68 |
| Harvey | 1,133 | 131 | – | 538 | 403 | 468 | 0.73 → 0.63 | 0.72 → 0.70 |
| Irma | 836 | 111 | – | 297 | 86 | 290 | 0.97 → 0.63 | 0.69 → 0.67 |
| Michael | 547 | 132 | – | 300 | 310 | 300 | 0.90 → 0.69 | 0.57 → 0.59 |
| Laura | 424 | 133 | – | 136 | 133 | 192 | 0.55 → 0.61 | 0.78 → 0.78 |

Lower log loss is better. AUC is how well a version ranks the buildings that were damaged above the ones that weren't: 0.5 is a coin flip, 1.0 is perfect.

* **Overall: v2 is better calibrated.** Mean log loss over the seven places went from 0.77 to 0.63. v1 did worse than giving every building the same rate (0.70); v2 does better than that rate.
* **Ranking improved a little.** AUC within places went from 0.66 to 0.685, mostly at Horseshoe Beach (0.46 to 0.73), once water damage knew when each building was built.
* **Wind was the biggest error in v1.** Below about 120 mph gusts, Hazus gives almost no roof damage, but surveys found 10-45% of roofs damaged at 70-120 mph. At 140+ mph, Hazus is too sure (80-90% vs 29-64% found). Irma shows it best: v1 predicted 86 damaged where 297 were found; v2 predicts 290.
* **Water damage does not travel well between towns.** At the same water depth above the floor, Horseshoe Beach (near Helene's landfall) was damaged far more often than Cedar Key or Fort Myers Beach. Cedar Key and Fort Myers Beach agree with each other, which is notable because they are different storms. As a result, v2 overshoots Cedar Key and Fort Myers Beach and undershoots Horseshoe Beach. Water depth above the ground matters beyond depth above the floor: about +0.26 log-odds per foot, as waves suggest. Horseshoe Beach's water level is also the least certain.
* **Newer buildings came through the same water far better.** At the same water depth, buildings from 2002 or later had 0.24 times the odds of wall, floor or foundation damage of those built before 1976 (95% CI 0.12-0.46, standard errors clustered by town), and 1976-2001 buildings 0.46 times (0.38-0.55). The effect points the same way inside each of the three towns (weakest at Cedar Key). Adding it lowered held-out water log loss from 0.669 to 0.657, but did not fix the town-to-town miss in counts.
* **Badly damaged:** v1 found 48 of 165 at Horseshoe Beach, 545 of 1,089 at Fort Myers Beach and 14 of 105 for Irma. v2 gives 98, 1,664 and 105.

## 2. Wind (roof) calibration

This step uses only roof damage, on 3,992 buildings that saw wind alone: WiSPD houses with no surge, plus surveyed buildings whose first floor stayed dry. Fit on everything:

* damaged: a = 0.18, b = 0.32 (Hazus is far too steep), c = −0.37 (built 2002+), d = +0.21 (built 1976-2001);
* badly damaged: a = −0.29, b = 0.25, c = −1.61, d = −0.32.

In the app, the calibration fades to raw Hazus below 70 mph, because no surveyed storm had lower gusts.

* **Repair cost follows the calibrated odds.** For each building, Landfall finds the gust at which raw Hazus gives the calibrated chance of damage, and uses Hazus's repair cost at that gust. Where surveys found more damage than Hazus (below about 130 mph), repair cost goes up; at the top end, where Hazus was too sure, it goes down. Water repair cost is still the FIA depth curve. No survey here has repair dollars, so this is not checked against real costs.
* **App numbers in a Category 3:** Gainesville (wind only) goes from 87 to 447 damaged and from $25M to $116M in repairs. Cedar Key (mostly surge) goes from 371 to 578 damaged and from $64M to $69M.
* **Cedar Key's own dry roofs are a known miss.** 9 of 342 had roof damage, while v2 says about 42. Other storms found 10-20% of roofs damaged at 70-100 mph; Cedar Key found 3%.

## 3. Ranges

The ranges combine two sources of uncertainty:

* Model spread: how far off v2 was at the *other* places, as the root-mean-square of log(predicted / found) = 0.31. Six or seven places give only a rough spread, so ranges treat a new place as a Student's t prediction (sd × √(1 + 1/n), t with n degrees of freedom) instead of a normal one. That widens them by about a third.
* The wind field's uncertainty (±10% gust), each survey's water uncertainty, and building-to-building chance.

**The 90% ranges now hold the true count in all 7 places.** Before the small-sample correction, Cedar Key was a miss (148 to 348 predicted, 139 found). It is still the place v2 is most off (1.75 times too many), so the ranges are wide rather than the prediction good.

| Place | Predicted | 90% range | Found |
|---|---|---|---|
| Horseshoe Beach | 163 | 84-275 | 226 |
| Cedar Key | 243 | 131-454 | 139 |
| Fort Myers Beach | 2,321 | 1,180-3,381 | 1,652 |
| Harvey | 468 | 211-846 | 538 |
| Irma | 290 | 102-608 | 297 |
| Michael | 300 | 127-512 | 300 |
| Laura | 192 | 88-372 | 136 |

The app now says, for example: "about 578 (likely between 308 and 688) of the 688 buildings will likely be damaged." Its range uses a model spread of 0.38 (0.31 widened the same way for seven places, so that its ±1.645 spread is a t 90% range) plus chance. A chosen scenario has no hazard uncertainty, because the category is given. Other disasters (tornado, earthquake, flood) are untested, so their ranges use a wider 0.5.

## 4. Does how and when a building was built matter?

**Baselines and models with one fact hidden.** Every model and baseline is fit without the place it's scored on.

| Model | AUC within place | Mean log loss |
|---|---|---|
| Landfall v2 | **0.685** | **0.632** |
| v2 without year built | 0.662 | 0.667 |
| v2 without flood zone | 0.655 | 0.634 |
| v2 without walls | 0.684 | 0.633 |
| v2, nothing known about the building | 0.615 | 0.657 |
| Landfall v1 | 0.660 | 0.774 |
| Same rate for all | 0.500 | 0.696 |
| Year built only | 0.495 | 0.705 |
| Distance to coast only | 0.543 | 0.688 |
| Wind and water only | 0.623 | 0.656 |
| Boosted trees, everything | 0.638 | 0.703 |

Without any building facts, ranking falls from 0.685 to 0.615. Year built carries the most (0.685 to 0.662), then flood zone. Year built alone ranks no better than chance: it matters through how it changes the effect of wind and water, not by itself. Hiding foundation or stories changes almost nothing, partly because the National Structure Inventory's foundation is wrong most of the time (see section 5).

In a data-driven model, shuffling **year built drops AUC by 0.065, more than shuffling wind (0.051)**. Next come flood zone (0.020) and walls (0.010).

**Year built at the same wind.** This uses roof damage on wind-only buildings, with storm and place held fixed (3,952 buildings).

| Wind | Built before 1976 | 1976-2001 | 2002 or later (Florida Building Code era) |
|---|---|---|---|
| 70-100 mph | 10% | 19% | 8% |
| 100-120 mph | 26% | 37% | 17% |
| 120-140 mph | 58% | 62% | 42% |
| 140-175 mph | – | 64% | 29% |

Compared with houses built before 1976, houses built in 2002 or later had **0.58 times the odds of roof damage (95% CI 0.34-0.99, p = 0.045**, standard errors clustered by place). The result holds when any one place is dropped (0.48-0.72). It is strong within Fort Myers Beach (0.18) and Harvey (0.64), but absent within Irma (1.2) and Michael (0.9).

Houses built from 1976 to 2001 did no better than older ones. Beyond what Hazus already assumes, they did *worse* (odds ratio 2.0, CI 1.3-3.2). That would fit the known weak 1980s-90s roof practice before Hurricane Andrew's code changes took hold. This is worth asking Prof. Prevatt about.

## 5. How well the AI reads buildings, and what aerial photos miss

Cedar Key, the 122 buildings matched to the survey. Accuracy is shown with its 95% interval; kappa is agreement beyond chance (0 = chance, 1 = perfect).

| What | Street-photo AI vs assessors | vs UF 2021 (independent, before the storm) | Structure inventory vs assessors |
|---|---|---|---|
| Walls | 86% (78-91), kappa 0.57 | 89% (82-94), kappa 0.69 | 16% (11-24), kappa −0.06 |
| Foundation height (at grade / short / tall) | 57% (48-66), kappa 0.30 | 60% (50-69), kappa 0.32 | 32% (24-41), kappa 0.00 |
| Stories | 84% (76-90), kappa 0.54 | 90% (82-94), kappa 0.65 | 73% (64-80), kappa 0.27 |

First-floor height read from street photos was a median 0.9 ft off from the survey (70% within 1 ft) and 1.0 ft off from UF's laser-scanned floors.

The structure inventory calls most wooden Cedar Key houses masonry. Its foundation is no better than chance.

**Hidden from above:** these damaged buildings had an intact roof, so aerial photos cannot show the damage.

| Town | Share of damaged buildings | Share of badly damaged |
|---|---|---|
| Cedar Key | 58% (80 of 138) | 46% |
| Horseshoe Beach | 29% | 14% |
| Fort Myers Beach | 24% | 16% |

The agent's own aerial-only drafts caught 3 of 8 damaged buildings whose roofs were damaged, but only 1 of 5 whose roofs were intact. These samples are small.

## 6. Do better building facts make the predictions better? (December 12)

Section 5 shows the AI reads walls far better than the national building database. The obvious next question: if the predictions get the AI's facts instead, do they get better? `scripts/research_street_facts.py` and `scripts/research_facts_test.py` answer it. Results: `street_facts.csv`, `live_nsi.csv`, `facts_test.json`.

**Photos from before the storm.** For every surveyed building, Mapillary photos taken in the five years before landfall, within 35 m, looking toward it. Using only pre-storm photos means destroyed houses can still be read, and nothing about the damage leaks into the facts. The AI (Muse Spark, falling back to Muse Spark Open) read walls, foundation, stories and first-floor height. Before-storm photos are common only in the two Helene towns:

| Place | Buildings | Read by the AI |
|---|---|---|
| Cedar Key | 771 | 400 |
| Horseshoe Beach | 313 | 226 |
| Fort Myers Beach | 3,407 | 43 |
| Irma | 836 | 41 |
| Laura | 424 | 38 |
| Michael | 547 | 29 |
| Harvey | 1,133 | 0 (no photos before 2017) |

**The facts themselves.** Against the inspectors, on 626 Helene buildings the AI read:

| Fact | AI | Live database (what the website uses) | The survey files' own database columns |
|---|---|---|---|
| Walls | 78% | 42% | 83% |
| Foundation height (at grade / short / tall) | 62% | 41% | 48% |
| First-floor height | median off by 1.0 ft, 69% within 2 ft, reads 1.3 ft low on average | | |

A catch found on the way: the walls and foundation in `buildings.csv` came with the survey files, and they agree with the inspectors far more often than the live database API that the website reads (83% vs 42% for walls). So the earlier tests in this folder ran on better facts than the website has. The test below adds the live database as its own source.

**The test.** The same leave-one-place-out v2 predictions as section 1, run with five sources of walls, foundation and stories. Scored on the 777 buildings the AI read:

| Source | Log loss (lower is better) | AUC | Predicted damaged (351 found) |
|---|---|---|---|
| Live database (website today) | 0.527 | 0.829 | 296 |
| Survey files' database columns | 0.533 | 0.824 | 307 |
| AI | 0.533 | 0.824 | 307 |
| AI + its first-floor height | 0.533 | 0.824 | 309 |
| Inspectors' own facts (Helene towns; elsewhere the survey files' columns) | 0.533 | 0.824 | 305 |

Every difference is within ±0.015 in log loss and ±0.01 in AUC at the big places, inside the bootstrap noise (`facts_test.json` has each place with 90% intervals of the change). The same holds on all 1,084 Helene buildings.

**What this means.** The plan's test (lower error and better ranking with the AI's facts) is **not met**, and the reason is a useful finding: **with the current model, even perfect walls and foundation facts don't change the predictions.** Wind, water depth and build year carry the prediction. A direct check agrees: in the two Helene towns, at the same wind, water and build era, walls add nothing (likelihood-ratio p = 0.49, `facts_test.json` "signal_check"). Foundation height adds a little (p = 0.008; tall foundations had lower odds), but the model already gets most of that through water depth. So the AI's better facts have nowhere to go yet. To make them count, the model has to learn from walls and foundation where they matter: wind damage to manufactured homes and older wood frames, and wave damage to buildings on short foundations. That needs more surveyed buildings with good facts than two towns. Until then, the website keeps using the database's facts for predictions, and the AI's reads stay where they help today: describing buildings and grading damage after a storm.

## 7. Can the AI see damage below the roof in street photos? (December 12)

From the air, the AI found only 4 of 16 damaged buildings in the Cedar Key sample, because most damaged buildings there still had a whole roof (section 5). `scripts/research_street_damage.py` asks the AI about every surveyed Helene building from Mapillary photos taken in the 120 days after landfall (Cedar Key: 572 of 771 buildings have one, 478 clear enough to judge; Horseshoe Beach: 291 of 313, 226 clear). Two ways, on the same photos: a plain "grade the damage", and a checklist first (walls, windows and doors, foundation, stairs/porch/deck, debris, roof, waterline), then a grade. Results: `street_damage.csv`, `street_damage.json`. "Damaged" = DS2+ on roof, walls/floors or foundation, as elsewhere in this folder.

| Rule (street photos only) | Cedar Key: damaged found | Cedar Key: undamaged called damaged | Horseshoe Beach: found | Horseshoe Beach: false alarms |
|---|---|---|---|---|
| Plain grade, Minor or worse | 53 of 96 (55%) | 53 of 382 (14%) | 104 of 154 (68%) | 14 of 72 (19%) |
| Checklist grade, Minor or worse | 51 of 96 (53%) | 49 of 382 (13%) | 96 of 154 (62%) | 16 of 72 (22%) |
| Checklist: "yes" on walls or foundation | 28 of 97 (29%) | 7 of 394 (2%) | 69 of 159 (43%) | 3 of 75 (4%) |
| Checklist grade, Major or worse | 25 of 97 (26%) | 4 of 394 (1%) | 57 of 159 (36%) | 2 of 75 (3%) |

Of the damaged buildings whose roof was whole (invisible from the air), the checklist grade found 33 of 65 in Cedar Key and 34 of 56 in Horseshoe Beach.

On the aerial agent's Cedar Key sample (the buildings with a street photo: 11 damaged, 100 not), the aerial calls found 3 with 2 false alarms; the strict street rule ("yes" on walls or foundation) found 4 with 1; either one found 5 with 3; aerial or the street Minor-or-worse grade found 8 with 12.

**What this means.**

* **Street photos see what the air can't.** They find about half of all damaged buildings at Minor or worse, and half of those with a whole roof. The air alone found a quarter.
* **The cost is false alarms at the light end.** At Minor or worse, about 1 undamaged building in 7 is called damaged. Most of those were rated DS1 ("affected": cosmetic) by the inspectors, a line people also find hard to draw.
* **The checklist didn't help.** Asking item by item first gave the same answers as the plain question. Its use is the strict rule: when the AI says yes to walls torn open or a house off its foundation, it is right 4 times in 5 or more, with almost no false alarms.
* **The plan's test is not quite met.** On the sample, the best mix (aerial, plus the strict street rule) finds 5 of 11 (target: more than 4) with 3 false alarms (target: 2 or fewer). It carried over to Horseshoe Beach without changes: it found more there, with similar false alarm rates.
* **A blind spot:** 28 of the buildings the inspectors rated destroyed (DS6) in Horseshoe Beach were called "none". The photo shows an empty lot where a house was washed away, and the AI grades what it sees. Street photos need the before photo or the building's outline to say "something was here".

**Done (same day): the agent now answers the walls and foundation items.** The after-disaster agent's street note asks for `street_walls` and `street_foundation` ("yes", "no" or "can't see"). The rule checker (`fema.verify`) objects when either is "yes" and the call is below Minor. An empty lot, bare slab or bare pilings where the before photo shows a building is called destroyed. The building card shows "Seen from the street". Re-grading the 150 Cedar Key demo buildings with their street photos: found 4 of 16 damaged, exact match 81% (was 80%), no new false alarms. Only 2 buildings got a "yes" (b094 destroyed, b106 major), and both were already called damaged. On the 12 misses, the agent looked at the street photos and described intact walls and foundations: what the inspectors rated (often from later photos or other sides of the house) isn't visible in these photos. So the rule is a safety net, not a fix for Cedar Key. The demo's saved grades are unchanged, because a re-run only reshuffled 4 calls among none, affected and minor.

Earlier note: Next: have the after-disaster agent answer the walls and foundation items with its grade. Let the rule checker (plain code) raise a "none" or "affected" to at least Minor when the street photo shows walls broken open or a house off its foundation. And tell the agent that an empty lot where a building stood is destroyed.

## 8. Why does water damage run high in one town and low in another? (December 12)

Held out town by town, the water damage model's counts were off in opposite
directions (Cedar Key too many, Horseshoe Beach too few). Two ideas were
tested, and the simulator's water step was fixed along the way.

**Distance to open water** (`scripts/shore_exposure.py`, `scripts/research_shore_test.py`,
`shore.csv`, `shore_test.json`). For 3,943 surveyed buildings in the three towns
with measured water, USGS 3DEP ground heights at 10 m give the distance to
open water (median 40-57 m in all three towns), the open water upwind (most
reach the 5 km cap) and the share of water within 500 m. Added to the water
damage model and tested with each town held out (water damage only, DS2+):

| Model | Cedar Key | Horseshoe Beach | Fort Myers Beach |
|---|---|---|---|
| As now | 1.19x | 0.58x | 1.56x |
| + distance to shore | 1.05x | 0.57x | 1.56x |
| + open water upwind | 1.29x | 0.58x | 1.56x |
| + all three | 1.23x | 0.57x | 1.58x |

The terms are clearly real inside the data (AIC 4,359 to 4,198), but they
don't close the gap between towns: Horseshoe Beach stays near 0.6x and Fort
Myers Beach near 1.6x, and held-out log loss gets better in one town and
worse in another. So shore exposure is not the answer, and the website's
water model is unchanged. The likelier cause is the water itself: Horseshoe
Beach has no USGS high-water marks, so its water comes from NHC's 8-12 ft
estimate, while the other two towns have measured marks.

**Storm size in the surge rule** (`scripts/surge_gauges.py`, `eval/surge_gauges.csv/json`).
The simulator's surge rule was fit at one gauge (Cedar Key). Refit at 10 NOAA
Gulf tide gauges over 44 storms since 2004 (91 storm-gauge peaks), held out
gauge by gauge: wind alone 1.72 ft error, wind + storm size (34-kt radius)
1.78 ft. Size adds nothing, and the current rule (1.64 ft) stays. Helene at
Cedar Key is one of its biggest misses (9.3 ft measured, 7.3 ft predicted).

**Fixed: from water level to water at each building.** The simulator turned a
storm's water level into depth at a building through that building's own NHC
Category 1 depth, which comes in whole feet on a 160 m grid and scatters by
feet from building to building. Now the water is one flat surface over each
one-mile square, and a building gets that surface minus its ground height
(from the national structure inventory, within 0.3 ft of the surveyors' at
1,057 buildings). With Helene's real water level, against the survey's
measured water: Cedar Key typical error 1.75 ft to 0.39 ft (correlation 0.37
to 0.76), Horseshoe Beach 2.84 to 2.58 ft (0.26 to 0.58). This changes the
simulator and the Over the years panel. Rerunning the Helene check
(`eval/sim_helene_check.json`): Horseshoe Beach simulated water 0.8 to 1.6 ft,
Cedar Key counts 133 to 139 (still inside the range); the water level the
rule gives for Helene is still too low (6.6 ft at Cedar Key vs 9.3 measured),
which is the remaining gap.

## 9. Is the upkeep effect real, or are run-down houses just closer to the water? (December 12)

`scripts/research_upkeep_shore.py` (results in `upkeep_shore.json`) and
`scripts/research_upkeep_hb.py` (Horseshoe Beach reads, `eval/field/horseshoe_beach_condition_2023.csv`).

The first upkeep check (eval/vacancy_check.md) held flood zone, first floor and
build era fixed, but not distance to the shore. Homes only, Helene, odds of
damage per neglect point seen in street photos 13 months before (Aug 29, 2023):

| Held fixed | Cedar Key DS2+ | Cedar Key DS4+ | Horseshoe Beach DS2+ | Horseshoe Beach DS4+ |
|---|---|---|---|---|
| flood zone, first floor, era (as before) | 1.32x (1.07-1.63) | 1.46x (1.14-1.88) | 1.44x (0.90-2.31) | 0.79x (0.53-1.18) |
| + distance to open water | 1.37x (1.10-1.70) | 1.53x (1.17-2.00) | 1.44x (0.89-2.31) | 0.81x (0.54-1.22) |
| + the water that came | 1.31x (1.06-1.62) | 1.46x (1.12-1.90) | 1.45x (0.90-2.33) | 0.88x (0.58-1.34) |
| + all of these | 1.37x (1.10-1.72) | 1.56x (1.17-2.09) | 1.38x (0.85-2.25) | 0.86x (0.55-1.35) |

308 Cedar Key homes, 214 Horseshoe Beach homes. In Cedar Key the effect is not
the shore: run-down homes stood a little *farther* from open water (median 76 m
at 4 points vs 36 m at 0), and holding it fixed makes the effect slightly
stronger. Horseshoe Beach (same camera team, the evening of Aug 29, 2023, hours
before Idalia) does not repeat it clearly: water there stood about 10 ft above
the ground at nearly every home and most were damaged whatever their upkeep.
The website keeps the first study's numbers (1.26x, 1.30x) and its note now
says the effect is a one-town finding. The plan's 50 hand ratings to check the
AI's reads still need a person.

## 10. A second kind of disaster: the 2025 Los Angeles fires (December 12)

`scripts/research_fire_test.py` (results in `fire_test.json`). Each fire is
predicted from the other one only (30,467 inspected structures, CAL FIRE).
Ranges are the website's 90% ranges for counts.

| Method | Eaton damaged (found 9,636) | Palisades damaged (found 7,087) | ranking (AUC) Eaton / Palisades |
|---|---|---|---|
| Website before: look-alikes by building-rules era | 10,848 (4,718-24,941) inside | 6,252 (2,707-14,434) inside | 0.50 / 0.51 |
| + distance to the next building (now on the website) | 11,576 (5,040-26,583) inside | 6,137 (2,657-14,174) inside | 0.55 / 0.64 |
| Facts known before any fire (type, era, spacing, neighbors within 50 m) | 12,330 inside | 5,262 inside | 0.59 / 0.69 |
| Inspectors' details (roof, eaves, vents, siding, windows, decks), details known only | 3,925 of 2,015 inside | 874 of 1,768 inside | 0.66 / 0.68 |

The plan's test passes: the real count is inside the range for both fires,
damaged and destroyed, in every version. But the ranges are wide (about 2.3x
each way), and the website's old method could not tell one building from
another at all (AUC 0.50): every building got the same ~60%. The one fact the
website can measure anywhere that helps is spacing: buildings 20 m or more
from the next one were damaged 44% of the time, closer ones 62%. Spacing is
measured without sheds and garages, as in the national structure inventory
(median nearest building 16.0 m in the inspections without them, 16.1 m in the
inventory, Altadena). Wildfire look-alikes now match on it, and the building
card shows it. Even the inspectors' building details rank only modestly
(0.66-0.68): where the fire went matters far more than how a house was built,
and the inspectors mark most details "Unknown" for houses that burned down,
so those had to be left out of that test.

## 11. Can the AI read roof shape and covering from street photos? (December 12)

`scripts/research_roof_reads.py` (per house `roof_reads.csv`, summary `roof_reads.json`).
Field engineers recorded roof shape and covering for 2,940 WiSPD houses
(Harvey, Irma, Michael, Laura). Mapillary had street photos of 596 of them
(none for Harvey), from 5 years before to 3 years after landfall, pre-storm
photos first; the AI saw the roof clearly on 546.

* **Covering: agrees 96%** (512 houses: shingles, metal, tile). When the AI
  says metal the engineers agree 78% of the time; tile 8 of 9. On pre-storm
  photos only (72 houses) 86%.
* **Shape: where both call it hip or gable, 87% agree** (227 houses). The AI
  often calls a mixed hip-and-gable roof plain hip (62% of its "hip" calls are
  pure hip in the survey).
* **In the predictions** (roof damage, v2 wind odds held out by place, then
  the roof adjustments already in the code): log loss 0.628 with no roof
  known, 0.619 with the engineers' roofs, 0.620 with the AI's reads; ranking
  (AUC) slightly lower with either (0.696, 0.685, 0.673). The AI's reads do
  what the engineers' records do, and both help only a little. The roof odds
  ratios were fit on these same surveys.

On the website, the street-photo upkeep read now also reads the roof. Hip or
gable, and metal or tile, feed the hurricane odds; shingles stay unknown,
since 3-tab and laminated (1.49x apart) look alike in a photo. The building
card shows a "Roof" row.

## 12. Do slow-to-return lights go with damaged buildings? (December 12)

`scripts/research_recovery.py` (towns `recovery_towns.csv`, 500 m spots
`recovery.csv`, summary `recovery.json`). For every surveyed storm since the
night-lights satellite started (Harvey, Irma, Michael, Laura, Ian, Helene):
NASA Black Marble nights from 40 days before to a year after landfall, over
each surveyed town (20+ buildings), measured the way the Compare tab measures
recovery (lights "back" when 80% of the outage is gone and stays gone).

* **Town by town (24 towns with enough lights): harder-hit towns took
  longer.** Rank correlation with the share badly damaged 0.77 (any damage
  0.73); comparing only towns hit by the same storm, 0.67 (p < 0.001), so it
  isn't just that some storms were worse. Fort Myers Beach (32% badly
  damaged) was still below normal a year after Ian; Cudjoe and Ramrod Keys
  (20 to 38%) took about 5 months; Sinton, Refugio and Cedar Key about a week.
* **Spot by spot (153 night-lights pixels with 5+ surveyed buildings):**
  correlation 0.53 (0.36 within storm). Spots where half or more buildings
  were badly damaged took a median 49 days and 31% were back within a month;
  the rest 21 days and 60%. Strong for Harvey and Irma (0.57, 0.65), weak for
  Ian and Michael (0.22, 0.13, not clear), none for Laura (few badly
  damaged buildings in its survey).
* **Limits:** small towns have only a handful of lit pixels (Cedar Key 3;
  Horseshoe Beach and 7 others too dark to measure). Lights also go out with
  power cuts and no damage (Laura's Lake Charles came back in 3 days with 41%
  damaged), so the wait measures how long normal life stopped, not damage.

On the website, the Compare tab's recovery view says what this check found.

## 13. Do the simulator's earthquake shaking and flood depth match real events? (December 12)

`scripts/research_sim_checks.py` (stations `sim_quake.csv`, marks
`sim_flood.csv`, summary `sim_checks.json`).

**Earthquake.** The simulator's shaking (Boore and others 2014, from the
distance to the break the user draws, on rock, firm or soft ground) against
peak ground acceleration recorded at seismic stations within 200 km
(USGS ShakeMap station lists), with each station on the ground choice
closest to its own Vs30:

* **Ridgecrest 2019 (M7.1, break drawn as a 3-point line along the surface
  rupture), 259 stations:** real shaking was 1.13 times the simulator's
  (median), and 79% of stations were within twice or half. About 0.2 on the
  intensity (MMI) scale.
* **South Napa 2014 (M6.0, one point), 552 stations:** stronger than the
  simulator within 20 km (1.7 times), but beyond 20 km about a third of it
  (0.33 to 0.34 times); only 28% within twice or half, about 1.7 MMI too high
  on average. The model's own numbers check out (M6 at 30 km on rock 0.06 g),
  so this is that quake's shaking dying off faster than the average
  California quake, plus the soft-ground boost the simulator adds.

**Flood.** The simulator's fill (ground plus depth where the user puts it,
carried along the user's line; USGS 3DEP lidar ground) against 127 USGS
high-water marks on the Guadalupe River after the July 2025 Texas Hill
Country flood (STN event 357), each with its surveyed height of water above
the ground. Lidar ground agrees with the surveyed ground within 1.2 ft
(median).

* **The water slopes:** about 17 ft per mile downstream. A one-point flood
  is a flat surface, so it is within 2 ft half the time within a quarter
  mile of the click, and typically off by 6.5 to 8 ft from half a mile out.
* **Depths every other mark along the river** (about every 200 m): median
  error 0.3 ft, median miss 2.6 ft, 71% within 5 ft. Three points over the
  whole 30-mile reach are not enough (median 19 ft too deep).

On the website, the simulator's earthquake and flood notes now say what these
checks found, and the flood note asks for depths at several points along a
river.

## 14. Where do building facts matter? (December 13)

`scripts/research_facts_matter.py` (summary `facts_matter.json`).

Section 6 found that better wall and foundation facts changed
nothing, because the model barely used them. This gives the model a few
terms where engineering says facts should matter, then fits every survey
leaving one place out (v3):

* **Wind:** v2 (Hazus recalibrated by build era) plus wood frames built before
  1976. Manufactured homes were left out of the wind part: only 10 are in the
  wind-only set, all undamaged.
* **Water:** v2's terms plus manufactured home, wood frame, short foundation
  (crawlspace, piers) and at-grade foundation (slab, fill), with a light
  ridge penalty so a rare fact can't run off in one fold.

Fit on all places, the facts point the way engineering expects. With water
over the ground, a manufactured home has 4.6 times the odds of damage, a short
foundation 1.4 times and an at-grade one 1.3 times; wood frames barely differ
(0.94). Old wood frames have 1.25 times the odds of wind damage.

Scores are log loss (lower is better), leaving each place out:

| Facts from | 777 buildings the AI read, v2 | same, v3 | all 7,431 buildings, v2 | all, v3 |
|---|---|---|---|---|
| Property database (what the surveys used) | 0.533 | 0.551 | 0.670 | 0.667 |
| AI street-photo reads | 0.533 | 0.541 | 0.669 | **0.661** |
| Live NSI database (what the website uses) | **0.527** | 0.528 | 0.671 | 0.675 |
| Inspectors' own notes | 0.533 | 0.548 | 0.676 | 0.666 |

* **The plan's test passes, narrowly.** With v3, the AI's facts beat the
  database's on all buildings (0.661 vs 0.667, 90% range of the difference
  -0.009 to -0.005). On the 777 buildings the AI read it is -0.011, but the
  90% range just touches zero (-0.021 to +0.001).
* **Most of the gain is in Horseshoe Beach** (0.591 vs 0.626), where many
  homes are manufactured or on short piers and the database often doesn't say
  so. Cedar Key is even (0.511 vs 0.509).
* **But v3 isn't better than v2 where the AI read buildings** (0.541 vs 0.533),
  and with the live NSI facts the website uses, v3 is no better than v2.
  Extra terms cost more in the places that don't have those buildings than
  they win in the places that do.

**What changes:** nothing on the website. The odds keep v2. The result says
where facts pay off (manufactured homes and short foundations in surge), so
those are the facts to ask the AI for, and to check first in the Gainesville
street survey.
## 15. Surge level for big, fast storms (December 13)

`scripts/research_surge_big.py` (per gauge and storm `surge_big.csv`, summary
`surge_big.json`).

The simulator set a storm's water level from the storm's strongest wind
while it was close enough to push water at a place. At ten Gulf tide gauges
(92 storm and gauge pairs, 48 storms since 2004), that rule misses by
1.64 ft. With Cedar Key's own gauge left out of the fit, it puts Helene at
Cedar Key at 6.3 ft, against 9.3 ft measured. Adding the storm's size didn't
help (section 8).

The new rule uses the wind at the place itself, from the simulator's own wind
field on the real track, with the storm drawn at its measured size:

* the strongest 12 hours of wind blowing in off the water (the mean of its
  square, because water piles up over hours and the wind's push goes with its
  square), and
* the strongest wind there.

Water level = Category 1 worst-case level x (0.042 + 0.00015 x 12-hour onshore
wind² + 0.0019 x strongest wind).

| Rule | Miss, each gauge left out (ft) | Each storm left out (ft) | Peaks over 4 ft (ft) | Helene, Cedar Key (measured 9.3 ft) |
|---|---|---|---|---|
| Storm's top wind nearby (old rule, refit) | 1.61 | 1.56 | 2.41 | 6.3 |
| Local wind only | 1.61 | 1.59 | 2.57 | 5.5 |
| 12-hour onshore wind² | 1.42 | 1.40 | 2.12 | 7.8 |
| **12-hour onshore wind² + local wind (new)** | **1.41** | **1.40** | **2.01** | **7.8** |
| Same, plus storm size | 1.40 | 1.38 | 1.95 | 7.6 |
| New rule, with the simulator's nearest-coast direction | 1.49 | 1.45 | 2.37 | 7.8 |

* **The first test passes:** the miss is 1.41 ft with each gauge left out,
  below the 1.6 ft target.
* **The second test doesn't:** Helene at Cedar Key comes out at 7.8 ft, 1.5 ft
  short (the target was within 1 ft). The old rule was 3.0 ft short.
* **What gets better:** Ian at Fort Myers (7.2 ft measured; old 2.9, new 6.9)
  and Milton at Fort Myers (5.2; old 2.1, new 4.1). **What gets worse:**
  Michael at Apalachicola (7.6; old 6.3, new 5.6) and Katrina at Grand Isle
  (4.1; old 5.1, new 2.1).
* **Which way the open water lies matters.** Tide gauges sit in bays and river
  mouths, where the nearest coastline faces the wrong way, so each gauge gets
  its direction to the open Gulf by hand. With the simulator's own
  nearest-coast direction, the miss is 1.49 ft.

**What changes on the website:** the "Make a disaster" simulator uses the new
rule. In Cedar Key's downtown square, a "large" Helene now raises the water to
8.2 ft above high tide (was 6.6 ft), and buildings there average 2.2 ft of
water above the ground (was 1.3). In Horseshoe Beach the water reaches 9.4 ft
(was 7.6), and buildings average 2.9 ft (was 1.5; the survey's estimate is
about 10 ft). "Over the years" keeps the old rule for now: its storm records
have no size.

## 16. River floods follow the slope (December 13)

`scripts/research_river_slope.py` (pairs `river_slope.csv`, summary
`river_slope.json`).

Section 13 found that a one-point flood (the ground at the click plus a depth,
carried flat) works only near the click. On the Guadalupe in July 2025 the
water fell about 17 ft a mile. Now a one-point flood finds the river near the
click on the lidar and slopes the water along it (`landfall/river.py`):

1. Water runs to the lowest neighbor, as in the rain model. From the click it
   walks downhill (up to 1 km) to ground with at least 2 km² draining to it.
2. It follows that river 4 miles downstream and fits a straight line to the
   river's lidar height, dropping the worst-fitting fifth (bridges, banks).
3. The water surface runs parallel to that line. Ground upstream of the click
   is placed back along the river's own direction.

The test: each of the 125 high-water marks in turn is the click, with its own
measured depth, and every other mark within 2 miles is predicted.

| Distance from the click | Flat: typical miss | Sloped: typical miss | Sloped: within 2 ft |
|---|---|---|---|
| 0 to 1/4 mile | 2.1 ft | 1.5 ft | 57% |
| 1/4 to 1/2 mile | 4.5 ft | 3.0 ft | 37% |
| 1/2 to 1 mile | 6.6 ft | 3.3 ft | 37% |
| 1 to 2 miles | 7.0 ft | 3.5 ft | 41% |
| **All within 2 miles** | **5.5 ft** | **3.0 ft** | 42% |

* **The plan's test is right at its line:** the typical miss within 2 miles is
  3.0 ft (target under 3 ft), against 5.5 ft for a flat surface. A river was
  found for all 125 clicks, with a median slope of 13.2 ft a mile; the marks
  themselves fall 16.7 ft a mile.
* **Corrected December 14:** the first run read 2.9 ft (river found for 118),
  but the USGS height images it used were stretched north to south: the
  service widens the box to keep its cells square unless told not to
  (`adjustAspectRatio=false`), so the heights sat up to a few hundred metres
  from where the code put them. With the heights in the right place the
  result is the table above.
* **About 1 ft of every miss is the ground itself.** Lidar ground and the
  surveyed ground at the marks differ by 1.2 ft (median).
* **How it was chosen:** we tried a few versions on these same marks, and
  they scored between 2.5 and 3.3 ft within 2 miles:
  * following the biggest branch upstream versus carrying the downstream
    slope back;
  * the size of ground that counts as a river;
  * measuring from the river cell nearest the click versus from the click
    itself.

  We kept the one that holds up where the river comes in from off the map
  (only downstream, measured from the click). With one river and the choice
  made on its own marks, 3.0 ft is optimistic; a second river is the next
  check.

**What changes on the website:** a one-point flood in "Make a disaster" now
slopes along the river and says how steep it is. When no river is found within
1 km of the click, the water stays flat as before. Floods drawn with several
points keep their own depths.

## 17. Spotting washed-away houses (December 13)

`scripts/research_washed_away.py` (per building `washed_away.csv`, summary
`washed_away.json`).

In step 3 (section 7), 27 of the Horseshoe Beach houses the inspectors rated
destroyed (DS6), and that had a before photo, were called "none" from street
photos. The AI's own notes show why: the house was gone, so it graded the
intact house behind the empty lot. Here the AI gets the before street photo
(Mapillary, up to 5 years before Helene) beside the after photos, and the
distance to the spot. It answers one question: is the building from the
before photo still standing there, or gone (empty lot, bare slab, bare
pilings, rubble)?

There are 245 Horseshoe Beach buildings with both photos:

| | One look | With a second look (is the building in the before photo a house?) | Step 3 |
|---|---|---|---|
| Step 3's misses found (DS6 called "none") | **19 of 27** | 16 of 27 | 0 of 27 |
| All destroyed (DS6) called gone | 90 of 106 | 73 of 106 | n/a |
| False alarms (worst rating below DS5 called gone, or destroyed in step 3) | 15 of 123 | 10 of 123 | 4 of 123 |

* **Most of the missed houses are found:** 19 of 27 with one look.
* **But there are new false alarms:** 15 of the 123 buildings the inspectors
  rated below DS5 were called gone, against 4 called destroyed in step 3. So
  the "no new false alarms" target isn't met.
* **About half of those false alarms look like the photos lined up on the
  wrong structure.** The building in the middle of the before photo was a
  shed, garage, carport or a different lot, which then really was gone
  (H161: "the light-blue garage marked 102 ... is now an empty concrete
  slab"). One was rebuilt in a new style. The second look drops a "gone" when
  the before photo shows no house. It cuts the false alarms to 10, but also
  drops 17 truly destroyed houses.
* **Where the after photos look right past an empty lot,** the distance plus
  the before photo fixes the mix-up the step 3 notes showed.

**What changes on the website:** nothing yet. Graded this way, about 8 to 12%
of standing buildings would be called destroyed, too many to apply on its
own. The next step is to pair it with the building's outline on the after
aerial photo (a roof still there or not), and only call "gone" when both
agree.

**Paired with aerial photos (December 14).** For each of the 245 buildings,
the AI also saw two straight-down photos about 85 m across, with the spot
circled: NAIP before (2021) and NOAA's flight after Helene (Oct 2, 2024).
It answered standing, gone or can't tell (`research_washed_away.py aerial`;
the `aerial` column of `washed_away.csv`).

| Rule | Step 3's misses found (of 27) | Destroyed called gone (of 106) | False alarms (of 123 standing) |
|---|---|---|---|
| Street photos alone | 19 | 90 | 15 |
| Street, second look | 16 | 73 | 10 |
| Aerial photos alone | 17 | 76 | 3 |
| **Street and aerial both say gone** | **15** | **71** | **1** |
| Street or aerial | 21 | 95 | 17 |

* **Both together nearly meets the plan:** they find 15 of the 27 houses step
  3 called "none" (more than half), with 1 new false alarm (the marina, H87,
  where a connector between two roofs is gone). Step 3 had 4 false alarms of
  its own, none of them repeated here.
* **The aerial look fixes the street look's mix-ups:** the house in H116 is
  plainly still there from above (the street look had matched the wrong lot),
  and sheds and garages that really were gone no longer count on their own.
* **What it can't see:** houses under trees, and dark or blurred spots. 10
  of the destroyed houses got "can't tell" from above.
* The 2021 NAIP photos predate Idalia (August 2023), so a few houses lost then
  could look present in BEFORE; this would only make the aerial look miss a
  loss, not invent one.

**What changes on the website (December 14):** the damage agent already sees
the aerial pair next to the street photos. Its street-photo rule ("an empty
lot or bare slab means destroyed") now holds only when the aerial pair agrees
that the roof is gone; if the after aerial photo still shows the roof, it goes
by the aerial pair, and a shed, garage or carport that is gone is not the
house (`landfall/agent.py`, STREET_NOTE). This copies the rule tested above
into the agent's instructions.

**The full agent at Horseshoe Beach (December 17).** The whole pipeline (NOAA
flight 20241002c-rgb after, NAIP 2021-11-16 before, Segment Anything, 579
Mapillary street photos for 289 of 300 buildings, then the agent) ran on the
300 buildings nearest the middle of town, and `scripts/score_field.py --area
horseshoe_beach` scored it against the survey (`eval/field/
HxHelene_VDA_HorseshoeBeach.csv`). 195 outlines hold a surveyed building; 76
of them were washed away (DS6). There are no high-water marks here, so the
flood stage gave no depth.

| Run | Washed away called destroyed (of 76) | Destroyed calls the survey disagrees with | Severe (Major+) found (of 100) | Weighted kappa |
|---|---|---|---|---|
| Rule above, as shipped | 48 | 1 | 63 | 0.45 |
| With the surge wording below | 62 | 2 | 74 | 0.57 |

* The rule above did what it was meant to: one false Destroyed in the first
  run (a roofless shell of columns on its slab, which the survey rates DS5).
* The misses were a different problem. Of the 19 washed-away houses called
  "no damage", most showed an empty lot in both the aerial and the street
  photos, and the agent said the lot had been cleared before the storm,
  because it saw no wreckage. Its hurricane instructions said a storm leaves
  wreckage and that grass or bare ground with none means demolition, and
  they still said the before photo was from February 2023 (a Cedar Key
  fact). At Horseshoe Beach the surge carried whole houses off and scoured
  the lots to clean sand.
* **Surge wording:** the before photo can be a year or more older; storm
  surge can carry a house away and leave clean sand, a bare slab or bare
  pilings, with the wreckage swept off; on a waterfront lot that is
  destroyed, sent for review when the before photo is old. Clearance is
  grass or weeds grown over the footprint, new pavement or a construction
  site. The same line goes into the note for old before photos.
* The second false Destroyed (b211) is an outline placed from its
  neighbours that missed its roof; the survey rates the house intact.
* 105 outlines hold no surveyed building; the agent calls 32 of them
  destroyed (27 in the first run). They can't be checked.
* 9 washed-away houses are still called "no damage" or Affected. 6 sit
  under an outline placed from neighbours where the agent saw a roof
  (probably a neighbour's house); at the other 3 the survey notes say a
  carport or a pile of remnants stayed, and the agent took its roof for the
  house.
* Per building: `hb_full_agent.csv` (survey rating, both runs, evidence).
* **Cedar Key, rerun from scratch with the surge wording** (150 buildings,
  149 with street photos): 122 surveyed, exact 97 (80%, as shipped 80%),
  destroyed 3 of 3 with no false Destroyed, as before. One more building is
  called destroyed: b023, an empty dirt lot between two standing houses, one
  of the five destroyed houses picked out by eye in October; the survey has
  no point on it.

**What changes on the website:** the agent's hurricane instructions
(`landfall/agent.py`). Areas already graded keep their saved grades until
regraded.

## 18. Cedar Key roofs, and 50 upkeep ratings by a person (December 13)

**Roofs.** Cedar Key's upkeep reads (`landfall/history/upkeep_cedar_key.json`)
were made before the upkeep read also read the roof (section 11), so Cedar Key
cards had no Roof row. `scripts/reread_ck_roofs.py` goes back to the same photo
each read used and asks only the roof part of the upkeep prompt. All 404 reads
with a visible building got a roof:

* shape: gable 175, hip 69, flat 39, hip and gable 32, complex 2, can't see 87;
* covering: metal 259, asphalt shingles 28, can't see 117.

The upkeep scores themselves are unchanged. Hip or gable and metal now feed
Cedar Key's hurricane odds the same way as elsewhere.

**Hand ratings.** The AI's upkeep scores had never been checked by a person.
50 Cedar Key buildings were drawn at random across the AI's neglect points:

| AI's neglect points | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| Buildings | 12 | 12 | 10 | 8 | 8 |

They are listed in `upkeep_hand_sample.csv`, with the AI's scores. A rating
page shows the same photo, cut the same way, with the same five signs to rate
0 to 3, without the AI's answers. Seokhwan rated all 50 on December 13
(`upkeep_hand_ratings.csv`). For 10 he could not see the building well
enough; the AI had scored those 0 to 4, so it scores some photos a person
would leave out. On the other 40, the person's points are summed the same way
as the AI's (five signs, capped at 4):

| | Result |
|---|---|
| Same points exactly | 17 of 40 (43%) |
| Within 1 point | 34 of 40 (85%) |
| Run-down (2+ points) or not, same call | 32 of 40 (80%); AI 19 run-down, person 15, both 13 |
| Rank agreement (Spearman) | 0.71 |
| Weighted kappa (quadratic) | 0.75 |
| Average points | AI 1.6, person 1.4 |

| AI \ person | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| 0 | 9 | 2 | 0 | 0 | 0 |
| 1 | 6 | 2 | 2 | 0 | 0 |
| 2 | 3 | 1 | 1 | 2 | 1 |
| 3 | 1 | 1 | 1 | 0 | 2 |
| 4 | 0 | 0 | 0 | 1 | 5 |

* **They agree on most:** the same run-down call on 4 of 5 buildings, and
  within a point on 85%. The plan's test ("a person and the AI agree on most
  of the 50") passes for the run-down call and within a point; exact points
  match less than half the time.
* **The ends agree best:** both call 9 buildings 0, and 5 of the 6 the AI scored 4
  get a 4 from the person too. Disagreement sits in the middle (1 to 3).
* **The AI scores a little higher**, mostly by calling light wear a point the
  person doesn't.
* **The AI never flags worn walls:** the person marked walls 2+ on 6
  buildings, the AI on none. Overgrowth (agree 92%), roof (98%), sagging (95%)
  and yard junk (90%) line up well.
* **Limits:** one rater and 40 buildings. The
  1.26x-per-point effect was measured with the AI's points, so the site keeps
  it as is.

**A sharper question (December 14).** The upkeep question
(`landfall/upkeep.PROMPT`) now lists more kinds of wall wear: faded or chalky
paint, stains, gray weathered bare wood, patched panels. It also says what 1,
2 and 3 mean, and to give 0 when a sign can't be seen clearly.
`scripts/research_upkeep_prompt.py` read the 40 rated photos twice with each
question (`upkeep_prompt.json`):

| Against the person (40 buildings) | Old question | New question |
|---|---|---|
| Same points exactly | 44-49% | 54-59% |
| Within 1 point | 82% | 85-89% |
| Same run-down call | 82-85% | 84-87% |
| Weighted kappa | 0.70-0.73 | 0.79-0.81 |
| Worn walls flagged (person: 5) | 0 | 2-4 |

The new wording was written after looking at these same 40 photos, so these
gains are an upper bound. As a check that doesn't use the person's ratings,
every Cedar Key building in the Helene study was read again with the new
question (`eval/field/cedar_key_condition_2023_v2.csv`), and the damage
effect was refit (`upkeep_shore_v2.json`). It holds at the same size: each
neglect point raises a home's odds of damage 1.34x (95% CI 1.09-1.65; old
reads 1.32x), and of bad damage 1.49x (1.16-1.93; old 1.46x), with flood
zone, first floor and era held fixed. Holding distance to water and the
water that came as well gives 1.38x and 1.57x.

**What changes on the website:** new upkeep reads use the new question.
Cedar Key's shipped reads (`history/upkeep_cedar_key.json`) carry the new
scores (404 buildings; roof reads kept), with an average of 1.07 points
against 1.05 before. The odds per point stay at 1.26x and 1.30x.

## Validation notes (checked before sharing)

* **Joins:** Helene FIDs match the Cedar Key table 1:1 (771 of 771 by coordinates and roof rating). No duplicate buildings. WiSPD has 2,940 rated hurricane houses, all kept.
* **No peeking:** every v2 score, baseline and range is fit without the place it scores.
* **The damage scales differ by survey:** the virtual surveys use Tomiczek DS0-6, WiSPD uses StEER 0-4, and Hazus uses DS1-4. Lining up "damaged" as roof DS2+, StEER 2+ and Hazus DS2+ is our assumption.
* **Missing build years skew toward destroyed houses.** The year-built effect could be biased if those houses were mostly old ones.
* **Seven places is few:** cluster-robust intervals with 7 clusters are rough, so we also report each place's own estimate and the drop-one-place spread.
* **"Wind only" uses the survey's own record of surge (WiSPD)** or a dry first floor (virtual surveys). Both could mislabel some houses.
* **Horseshoe Beach's water level is an estimate:** NHC's 8-12 ft above ground.
* **13 appraiser records said year built 0.** They are now treated as unknown. Before that fix, "year built only" looked like it ranked buildings (0.61); it does not (0.50).

## Next steps

1. Request the 2024 Levy County roll for the 56 Cedar Key buildings still missing a build year.
2. Check repair costs against real claim or permit dollars (for example NFIP claims or county permit values).
3. Add a wave-exposure measure (distance to open water, or wave height from a surge model such as ADCIRC/CERA) so water damage carries over between towns.
4. Ask Prof. Prevatt whether lining up roof DS2+ with Hazus DS2 is right, and about the 1976-2001 result.
5. Add Idalia 2023 when a building-level survey is published. Only StEER's preliminary report is on DesignSafe so far.

## Proof tab: found vs expected, by wind and by distance from the track (Dec 16)

`python scripts/build_evidence.py` writes `landfall/history/evidence.json` (served at `/api/evidence`, shown in the square panel's "Proof" tab) and `app/img/survey-map.png`. It takes the 3,992 houses whose roof rating reflects wind alone (same rule as `research_eval.wind_only`), scores each with the site's odds as they run today and with plain Hazus, and measures each house's closest distance to its storm's HURDAT2 track.

* **Near the center line, houses were not spared.** Within 5 miles of the track: 423 of 1,027 damaged, Landfall expected 440 (distances to the track corrected Dec 17: they were measured to 13 sampled points per 6-hour piece of the track, which put about 120 houses up to 2 miles too far out). At every distance band, found and expected agree within about 10% (40+ miles: 22 found, 23 expected). The calm eye keeps moving, so houses near the path still get the eye wall.
* **By gust:** from 90 mph up Landfall is close (e.g. 110-120 mph: 175 found, 172 expected), while Hazus alone is far too low below 130 mph (57 expected there). Weak spots: 60-80 mph, 12 of 50 damaged against under 1 expected (mostly Irma on Florida's Atlantic coast, ~87 miles from the track: Ponte Vedra Beach 6 of 25, St. Augustine 3 of 4); 80-90 mph runs high (9 found, 20 expected); 140+ mph runs high (76 found, 103 expected).
* Caveat: the survey correction behind today's odds was fit on these same houses, so this is a check of fit, not a fair test. The fair test (leave one place out) is above.

## Wind odds at the two ends of the wind range: checked, not changed (Dec 16)

The Proof tab shows the site's wind odds running high at 80-90 mph and 140+ mph and far low at 60-80 mph. `python scripts/research_wind_cal.py` (writes `wind_cal.json`) checks why, and tests 22 other forms of the survey correction against today's.

**The 60-80 mph houses (12 of 50 damaged, under 1 expected).** Most of the damage there was not from the hurricane's wind field:

* **Rockledge (2 of 5 damaged)** are on Rockledge Drive. NWS Melbourne's storm survey found an EF1 tornado there (95-105 mph, 11 Sep 01:14 UTC, 28.28 -80.69), with "approximately six homes" with roof damage and a metal roof peeled back. One of the two damaged houses has a standing-seam metal roof.
* **"St. Augustine" (3 of 4 damaged)** is Jimmy Mark Place in Crescent Beach. NWS Jacksonville found an EF2 tornado (110-130 mph, 11 Sep 04:15 UTC) from 1 SE to 3 SSW of Crescent Beach, which runs across the street.
* The ARA wind fields come from a parametric hurricane model, and the WiSPD paper says they "do not capture wind field perturbations due to local convective storms". The houses are labeled "Wind" in the survey, so the rule for picking houses with wind damage only cannot screen these out.
* **Ponte Vedra Beach (6 of 25 damaged)**, all on S Ponte Vedra Blvd by the ocean. The map gives 63 mph. Nearby stations measured more: a mesonet station at the houses (30.02 -81.32) recorded 69 mph before it stopped at 03:08 UTC, ahead of the peak elsewhere; St. Augustine airport (KSGJ, 3 miles away) recorded 71 mph; WeatherFlow Lewis (7 miles away) recorded 75 mph. The map looks 10-20% low there, and similarly at Rockledge (78 mph on the map; 83 and 94 mph at the nearest WeatherFlow stations). Even with gusts 19% higher, the site's odds expect 0.4 damaged houses of 25, not 6. Four of the six are rating 2 with 20% roof-cover loss, mostly on old 3-tab shingles, just over the 15% line between "minor" and "moderate". One was destroyed.
* **Sampling:** WiSPD sampled every second or third house within clusters chosen "across the hazard gradient", and 7 of the 25 Ponte Vedra houses had no damage at all. The houses were not cherry-picked within a cluster. Where to put a cluster was guided by reports of damage, though, which explains why a 63-78 mph street was surveyed at all. The tornado streets fit that pattern.
* **Verdict:** 5 of the 12 are tornado damage. The wind map is 10-20% low on this coast, but that explains less than one house. The rest (6 at Ponte Vedra, 1 at Port O'Connor) looks like real light roof-cover damage at the threshold, on a street that was probably picked because it had damage. This is not a reason to raise the odds below 80 mph.

**Both ends are one place each.** 80-90 mph is Cedar Key: 342 of 386 houses, 9 found, 21.9 expected when Cedar Key is left out. The other place in that band is Harvey, with 0 of 42 found. 140-170 mph is Michael: 139 of 154 houses, 62 found, 94 expected. Harvey's 15 houses at 140+ mph go the other way, with 14 damaged. The WiSPD paper says Michael's eyewall field had few stations to fit, and one failed.

**The test.** Every form was scored leaving one place out, on the 3,992 wind-only houses. The bar was set before scoring. A form must:

* not worsen held-out log loss, both pooled and as the mean of the 7 places;
* move both the 80-90 and the 140-170 count ratios closer to 1;
* not push any band more than 10% further from 1.

Ratio below is expected / found, held out.

| Form | Log loss (pooled / mean of places) | AUC (within place) | 60-80 | 80-90 | 90-100 | 100-110 | 110-120 | 120-130 | 130-140 | 140-170 | Passes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Today (fade 70-100 mph) | 0.5876 / 0.5603 | 0.668 | 0.03 | 2.70 | 0.76 | 1.10 | 0.99 | 1.05 | 0.87 | 1.36 | – |
| + log(gust) | 0.5893 / 0.5625 | 0.670 | 0.03 | 2.71 | 0.75 | 1.08 | 0.97 | 1.05 | 0.88 | 1.39 | no |
| No fade | 0.5768 / 0.5556 | 0.669 | 0.29 | 5.26 | 0.81 | 1.10 | 0.99 | 1.05 | 0.87 | 1.36 | no: 80-90 doubles |
| Fade 80-100 | 0.5894 / 0.5606 | 0.667 | 0.00 | 1.41 | 0.73 | 1.10 | 0.99 | 1.05 | 0.87 | 1.36 | no: log loss |
| Fade 80-110 | 0.5974 / 0.5723 | 0.668 | 0.00 | 0.96 | 0.50 | 0.90 | 0.99 | 1.05 | 0.87 | 1.36 | no: log loss, 90-100 |
| Band terms <90, ≥140 | 0.6154 / 0.5953 | 0.662 | 0.01 | 3.17 | 0.79 | 1.18 | 1.06 | 1.08 | 0.92 | 1.78 | no |
| Hinge above 130 mph | 0.6369 / 0.6224 | 0.664 | 0.03 | 2.41 | 0.72 | 1.10 | 1.05 | 1.03 | 0.91 | 1.86 | no |
| Cap at 0.60 | 0.5880 / 0.5603 | 0.667 | 0.03 | 2.70 | 0.76 | 1.10 | 0.99 | 1.04 | 0.86 | 1.17 | no: log loss, 80-90 |
| Separate Hazus slope at 130+ mph | 0.5873 / 0.5603 | 0.670 | 0.03 | 2.55 | 0.73 | 1.09 | 1.02 | 1.06 | 0.91 | 1.28 | on the letter of the bar |

All 23 forms are in `wind_cal.json`.

**One form passes, and we did not adopt it.** "Separate Hazus slope at 130+ mph" meets the bar on the letter, but:

* its log-loss gain (0.0003) is far inside the noise. Resampling the 7 places gives a 90% range of −0.0024 to +0.0017;
* it puts a step in the curve at 130 mph, so the chance of damage falls as the wind rises. A house with Hazus odds of 0.80 goes from 0.72 just below 130 mph to 0.66 at 130 mph;
* it fails the bar with the 9 tornado houses left out, because the 60-80 band moves 12% further from 1;
* it was 1 of 23 tries.

Smooth versions of the same idea did worse on log loss: a hinge in gust above 130 mph, or a bend in the Hazus slope.

**Why nothing fixes both ends.** Each end is one place pulling against the others. Lowering 80-90 mph (a later fade, or terms for low bands) costs log loss elsewhere and at 90-100 mph. Lowering 140+ mph (caps, hinges) costs log loss, because Harvey's 140+ mph houses and the 130-140 mph band need the odds high. The site's wind odds and `calibration.json` are unchanged. A storm with a building survey at 80-90 mph and 140+ mph (Idalia 2023, once published) is the way to settle both ends.

## Strengthen first: do the retrofits do what the model says? (Dec 17)

The map's "Strengthen first" tab ranks a square's quarter-mile blocks by the repair dollars a retrofit would save for each building changed (`landfall/strengthen.py`). It ranks only by changes the evidence backs, so two of them were checked against the surveys (`python scripts/strengthen_check.py`, `strengthen_check.json`). Houses whose roof damage came from wind alone (`wind_only`) were compared within the same storm and 10 mph gust band (Mantel-Haenszel odds ratio, 90% range):

| Change | Houses | Odds of roof damage, surveyed | Model | Fewer damaged roofs, surveyed vs model |
|---|---|---|---|---|
| Hip roof instead of gable (wood or masonry houses, WiSPD) | 1,675 (693 hip) | **0.71** (0.59-0.85) | 0.66 | 64 vs 61 |
| Built 2002 or later instead of before | 3,756 (1,386 newer) | **0.44** (0.38-0.50) | 0.41 | 208 vs 243 |

* **Hip roofs:** at the same gust, hip-roof houses really had fewer damaged roofs, by about what the model's 0.66 says. Storm by storm: Harvey 0.76 (0.58-1.00), Irma 0.58 (0.40-0.82), Laura 0.44 (0.22-0.86), but Michael 0.98 (0.64-1.50), where it showed no effect. The 0.66 was fit on these same four storms, so this is a re-check with a different method, not an independent test.
* **Today's code:** newer houses had far fewer damaged roofs at the same gust in all six storms (0.25 in Ian to 0.63 in Michael). The model's effect of rebuilding an older house to today's code is close (0.41) and a little stronger than found (243 roofs spared against 208). Newer houses also differ in size, place and upkeep, so part of the gap may not be the code itself.
* **Floors 3 ft higher** acts only on water, and no survey compared a raised house with the same house unraised, so it rests on FEMA's flood depth-damage curves and the Helene water-damage rates. The tab labels it so.
* **Storm shutters:** no survey recorded them. The tab shows their Hazus effect labelled "model only" and never ranks by it.

Neither check contradicts the model, so both stay in the ranking; the test `tests/test_strengthen.py` fails if a rerun of the check stops agreeing while that retrofit is still ranked.

## Idalia 2023: a storm the wind odds never saw, checked against FEMA home inspections (Dec 17)

The plan above was to settle the 80-90 mph and 140+ mph ends with an Idalia building survey. **No house-by-house survey of Idalia has been published:** StEER's Idalia project ([DesignSafe PRJ-4123](https://www.designsafe-ci.org/data/browser/public/designsafe.storage.published/PRJ-4123)) holds only a desk report (PVRR) and a photo list, and a DesignSafe search for Idalia finds only buoy, surge-model and evacuation datasets. The NIST/ARA Idalia wind map (DesignSafe Recon Portal, release 1) also peaks at **102 mph**, so Idalia can never check 140+ mph.

What Idalia does have is FEMA's own inspections of the homes whose owners asked for help (OpenFEMA `IndividualsAndHouseholdsProgramValidRegistrations` v2, DR-4734: 37,248 owners of houses, townhouses and mobile homes; 15,609 inspected with no flood damage; median verified repair $2,138). `python scripts/build_idalia_check.py` turns them into a **floor** by gust band (`idalia_fema.csv`, one row per census block group; `idalia_check.json`, copied into `evidence.json` and the Proof tab):

* homes: owner-occupied 1-unit houses + mobile homes per Florida block group (Census ACS 2018-2022, B25032);
* gust: NIST/ARA map at the block group's interior point (4-point inverse-distance, as for the surveys). Measured gusts: Perry-Foley 85 mph (map 84), Mayo 86 (map 93), Madison County EOC 64 (map 74), so the map does not run low where the damage is;
* damaged: inspected, no flood, no water inside, FEMA verified repairs at least 4.5% of the block group's median owner home value (ACS B25077), the slight/moderate line on `landfall/cost.py`'s repair scale. Also at 10% (Hazus moderate);
* it is a floor because owners who didn't ask, insured owners FEMA left to their insurer and rentals count as undamaged, FEMA pays to make a home livable (not full repair), and the median value includes land;
* expected: `hazards.wind` for a one-story home with walls, year and design wind unknown (house or mobile home), times the homes. The survey correction never saw Idalia, so this is held out by construction.

| Gust (mph) | Owner homes | Asked FEMA | Damaged, at least (4.5% line) | Stricter (10% line) | Landfall expects |
|---|---|---|---|---|---|
| 60-70 | 70,134 | 2,477 | 94 | 14 | under 1 |
| 70-80 | 33,553 | 9,891 | 649 | 146 | 338 |
| 80-90 | 15,368 | 8,899 | 519 | 94 | 806 |
| 90-100 | 4,532 | 3,155 | 148 | 21 | 562 |

* **80-100 mph: Landfall stays above the floor** (806 vs at least 519; 562 vs at least 148), as it should. This doesn't show whether the surveys' 80-90 mph overcount (24 expected vs 9 found) is real, because a floor can only catch odds that are too low.
* **60-80 mph: Landfall is under the floor**, 338 expected vs at least 743 (most in Taylor and Madison counties: 517 of the 743). That points the same way as the 60-80 mph surveyed houses (12 of 50 vs under 1 expected). Evidence against: with the 10% line the floor falls to 160 and the gap goes away; 58% of the floor is mobile homes; FEMA's repairs include trees blown onto homes, which the surveys' roof ratings and Hazus don't cover.
* **Odds unchanged.** The gap depends on where "damaged" is drawn, so it doesn't clearly support raising the odds below 80 mph. To confirm: a survey of Taylor County houses, or FEMA's damage-level field (not published by owner) for these block groups.

Tests: `tests/test_evidence.py` (the bands add up and match the block-group table; the wind map doesn't run low at the stations) and `tests/test_proof_text.py` (the tab's sentences come from the data).

## AI roof reads from the air at 60-100 mph: too noisy to check the wind odds (Dec 17)

Question: no one surveyed houses house by house at 60-90 mph after Idalia, so can
Landfall's AI read roof damage from NOAA's after-storm aerial photos instead?
Perry (Idalia, about 85 mph) was the first choice, but no after-storm aerial photos of it
exist: NOAA flew only the coast (up to latitude 30.01), Maxar's
after-storm scenes cover Crystal River only, and Esri's archive has nothing over Perry
between 2019 and Helene. So the check uses places NOAA did photograph.

Script: `scripts/research_aerial_wind.py` (stages calib, targets, read, score). Each house
gets a NAIP before photo and a NOAA after photo, about 55 m across, and Muse Spark reads
the roof as none, minor, damaged or can't tell.

1. **How well the AI reads roofs from the air** (`aerial_wind_calib.csv`): 223 readable
   wind-only houses that engineers surveyed after Michael 2018, Helene 2024 and Ian 2022
   (up to 40 damaged and 40 undamaged a storm). The AI called 51% of the surveyed
   damaged roofs damaged, and 13% of the undamaged ones (false alarms). Counting only
   the reads it called sure (0.8 or more): 37% found, 5% false alarms. On Michael,
   the damaged roofs it missed had nearly as much cover loss (median 30%) as the ones it
   found (40%), so the misses come from the photos (NAIP at 0.6-1 m, trees, shadow),
   not from small damage.
2. **The photographed homes** (`aerial_wind.csv`, `aerial_wind.json`): 587 NSI houses and
   mobile homes with both photos, on ground above the storm's water (Ian 6 ft, Idalia
   12 ft): Daytona to Ormond Beach and Port Orange to New Smyrna Beach (Ian, 65-68 mph),
   Sarasota (Ian, 84-93 mph), Steinhatchee/Jena and Keaton/Dekle Beach (Idalia,
   89-97 mph). Suwannee had no houses above 12 ft. 149 were "can't tell" (mostly trees).

| Gust (mph) | Houses read | AI says damaged | After false alarms | Landfall expects |
|---|---|---|---|---|
| 60-70 | 204 | 14% | 3% (0-15%) | 0% |
| 80-90 | 68 | 12% | 0% (0-18%) | 5% |
| 90-100 | 166 | 13% | 0% (0-12%) | 14% |

"After false alarms" is the Rogan-Gladen correction (AI share minus the false-alarm rate,
over hit rate minus false-alarm rate), with a 90% range.

Result: the AI flags about the same share at 65 mph as at 95 mph, the same as its
false-alarm rate on undamaged surveyed houses. So the reads carry no signal at these
winds: the ranges hold everything from no damage to Landfall's share. At 90-100 mph
Landfall's 14% sits at the top of the range, which agrees with the Idalia FEMA check
(Landfall above the inspection floor at 90-100 mph), but it is not evidence on its own.
**Wind odds unchanged; nothing added to the Proof tab.** Aerial photos at NOAA and NAIP
sharpness can't measure roof damage shares of a few percent; street photos or a field
survey would be needed.

## Idalia 2023 wind repair dollars against what was really paid (Dec 17)

Question: are Landfall's wind repair dollars (Hazus loss share x structure value x 1.25) about
right? The 1.25 rebuild factor was measured on flood insurance claims, so it had never been
checked for wind. `scripts/research_idalia_dollars.py` -> `idalia_dollars.json`,
`idalia_dollars_county.csv`.

Real dollars, 7 inland counties (Suwannee, Taylor, Madison, Hamilton, Columbia, Lafayette,
Dixie), where homeowners claims are wind because policies exclude flood:

* Florida OIR Idalia data call (floir.gov/home/idalia, Nov 16 2023): $309.5M insured losses, all
  lines, statewide; 25,047 claims, 17,005 residential; claim counts by county, no dollars by county.
* FEMA verified repairs for uninsured owners, inspected, no flooding (DR-4734): $15.8M over 3,532
  homes with a repair amount.
* Bracket: low = OIR dollars shared out by claim count and residential share ($89.4M) + FEMA
  ($15.8M) = **$105.2M**; high = all of OIR statewide + FEMA = **$325.3M**.
* Bar set before running: Landfall at least half the low end and at most twice the high end.

Landfall: 79,579 houses and mobile homes (NSI RES1/RES2), gust at each house from the NIST/ARA
Idalia map. Expected **$301.7M** repairs ($241.4M without the 1.25 factor), 3,488 homes at
moderate damage or worse.

| | Landfall | Real |
|---|---|---|
| Repair dollars | $301.7M | $105M (likely) to $325M (all of Florida's losses) |
| Homes damaged | 3,488 (moderate+) | 7,235 residential claims (about 40% closed unpaid) + 3,532 FEMA uninsured |

Result: **passes the bar** (0.93x the high end, 2.87x the low end), but against the likely number
Landfall runs **about 2 to 3 times high**, and it does so while expecting **fewer** damaged homes than
filed. So the excess is dollars per home, not the odds: $86k per moderate+ home in Landfall vs about
$21k per paid residential claim (OIR) and $4.5k per FEMA-paid uninsured home.

By county (Landfall / likely real): Madison 0.6x, Taylor 1.3x, Hamilton 1.4x, Dixie 3.7x,
Suwannee 4.4x, Columbia 5.2x, Lafayette 7.2x. Columbia (median gust 74 mph, 24,606 homes) shows
where the money comes from: only 226 expected damaged homes but $43.5M, because a loss share of
about 1% of value is spread over every home at 70-80 mph.

Why this does not change the dollars yet:
* Insured losses leave out deductibles (Florida hurricane deductibles are 2% or more of coverage),
  so a 1% loss on every home never shows up in OIR; FEMA pays only to make a home livable. Both
  real numbers are low by an unknown amount, most at low winds.
* OIR has no dollars by county; the low end assumes the same dollars per claim everywhere.
* The 70-80 mph band is also where the wind map's ends are least certain (see the Idalia check above).

Odds and dollars unchanged. Next: a like-for-like check needs per-house repair costs including
the deductible (insurer claim files or a county permit-value list), not totals.

## House by house at 60-90 mph: Idalia damage levels from emergency teams (Dec 17)

Goal 2 from the Dec 17 report. No street photos were taken after Idalia in the inland towns:
Mapillary has no pictures from Aug 30 2023 to Mar 1 2024 around Perry, Mayo, Madison, Live Oak,
Cross City, Greenville, Steinhatchee or Keaton Beach. Instead this uses FEMA-scale damage levels
(affected, minor, major, destroyed) that teams gave single homes. `scripts/research_idalia_houses.py`
-> `idalia_houses.json`, `idalia_houses.csv`.

* Lowndes County, Georgia (Valdosta), county teams on Aug 31 2023: 445 rated homes; Idalia gusts
  56-71 mph (5th-95th percentile, NIST/ARA map), 39,112 houses and mobile homes.
* Florida state teams (FDEM): Lafayette 44, Madison 17, Taylor 8 rated homes.

Only damaged homes were written down, so (bars set before running):
1. **Floor**: Landfall's expected moderate+ homes in the county >= homes rated major or destroyed.
2. **Ranking**: within 400 m of a rated home, the area under the curve (AUC) for Landfall's chance
   at telling rated minor+ homes from the rest >= 0.60. Tree cover at the home (NLCD tree canopy
   2022, 30 m) ranked the same way.

| County | Gust (mph) | Landfall moderate+ | Rated major+ | Floor | Homes visited | Rated minor+ | AUC Landfall (90%) | AUC tree cover (90%) |
|---|---|---|---|---|---|---|---|---|
| Lowndes GA | 56-71 | 10.9 | 115 | **fails** | 11,770 | 257 | 0.54 (0.51-0.56) | **0.60** (0.57-0.63) |
| Madison FL | 63-83 | 84.7 | 11 | passes | 497 | 14 | 0.41 (0.28-0.53) | 0.63 (0.50-0.73) |
| Taylor FL | 69-94 | 665.7 | 8 | passes | 371 | 6 | 0.72 (0.54-0.87) | 0.58 (0.38-0.79) |
| Lafayette FL | 79-97 | 472.5 | 18 | passes | 566 | 21 | 0.62 (0.53-0.71) | 0.43 (0.31-0.56) |

Result: at **60-70 mph Landfall misses** the damage (Lowndes: 11 expected against at least 115 major
or destroyed, 10x under), and its per-home chance barely ranks which homes were hit (AUC 0.54).
Tree cover ranks them better (0.60; rated homes had 39% canopy around them vs 31%), so at these
winds the damage follows falling trees, not how the home was built. Mobile homes alone: 0.53. This
is the same gap the surveyed houses and the FEMA floor showed at 60-80 mph, now at single homes.
At 80-95 mph (Taylor, Lafayette) Landfall ranks better than trees (0.72, 0.62), on few homes.

The Florida floors pass only because teams rated few homes there; they say little. Odds unchanged:
a tree-fall risk would be a separate piece (canopy at the home x gust), not a change to the
building odds, and needs a second storm to fit it on.

## River slope rule on three rivers it was not chosen on (Dec 17)

Goal 3 from the Dec 17 report. Section 16 picked the one-point flood's sloped water on the
Guadalupe's own high-water marks (3.0 ft typical miss within 2 miles), so that number was
optimistic. `scripts/research_river_slope_more.py` runs exactly what the website runs
(`simulate.river_slope` on a map around the click) on other rivers ->
`river_slope_more.json`, `river_slope_more.csv`.

Rivers picked by most usable USGS high-water marks (NAVD88, quality poor or better, height above
ground) before any were run: the **Amite River, Louisiana, Aug 2016** (the test: most marks, and
flat country unlike the Guadalupe), the Greenbrier River, West Virginia, Jun 2016 (steep), and the
Saluda River, Helene 2024. Each mark in turn is the click with its own depth; every other mark
within 2 miles is predicted. Bar, set before running: typical miss under 3.5 ft on the Amite.

| River | Marks | River found | Rule's slope (ft/mi) | Flat: typical miss | Sloped: typical miss | Sloped: within 2 ft | Lidar vs surveyed ground |
|---|---|---|---|---|---|---|---|
| Amite LA 2016 (test) | 102 | 57% of clicks | 2.7 | 1.9 ft | **1.8 ft** | 53% | 0.4 ft |
| Greenbrier WV 2016 | 93 | 100% | 5.0 | 2.5 ft | **1.4 ft** | 65% | 0.8 ft |
| Saluda SC/NC 2024 | 59 | 100% | 2.9 | 3.4 ft | **3.3 ft** | 35% | 3.3 ft |
| Guadalupe TX 2025 (sec 16, chosen on) | 125 | 100% | 13.2 | 5.5 ft | 3.0 ft | 42% | 1.2 ft |

Result: **passes** (Amite 1.8 ft, bar 3.5). The slope only helps where the river is steep: on the
Greenbrier the miss 1 to 2 miles out drops from 4.4 ft flat to 1.5 ft; on the flat Amite flat
water was already about right (1.9 ft) and the rule finds a river for only 57% of clicks, so it
mostly stays flat. On the Saluda the lidar ground itself is 3.3 ft off the surveyed ground at the
marks (median), which sets the miss there whatever the water does. No change to the rule.

## Ranking houses better than Hazus (Dec 17)

Goal 4 from the Dec 17 report. In the Proof tab's fair test (leave one surveyed place out),
Landfall's wind odds rank damaged roofs with a held-out AUC of 0.714 against 0.721 for plain
Hazus: the survey correction fixes how many houses are damaged, not which. `scripts/research_rank.py`
adds facts about each house on top of the site's fair odds, each fit only on the other 6 places
and scored on the one left out -> `rank.json`. 3,992 wind-only houses, 1,364 damaged.

Bar, set before running: held-out AUC above 0.72 and above Hazus, log loss no worse than the
site's fair odds.

| Added | Held-out AUC | Log loss | AUC inside each place | Bar |
|---|---|---|---|---|
| Hazus alone | 0.721 | 0.812 | 0.657 | |
| Landfall fair (today) | 0.714 | 0.587 | 0.669 | |
| A. roof shape + cover (where surveyed) | **0.725** | **0.581** | **0.675** | passes |
| B. distance from the coast | 0.698 | 0.600 | 0.665 | fails |
| C. two stories or more | 0.714 | 0.588 | 0.669 | fails |
| D. value against the place's median | 0.707 | 0.592 | 0.669 | fails |
| E. all of A-D | 0.725 | 0.584 | 0.672 | passes |

Result: **passes on the letter, but the edge is small.** Knowing the roof's shape and cover lifts
held-out AUC to 0.725, past Hazus by 0.004, and the 90% range of that edge (resampling houses
inside each place) is -0.002 to +0.011, so it isn't settled. Five things were tried, which also
favors a small win by chance. Inside each place, where the storm is the same for every house,
Landfall already ranks better than Hazus (0.669 vs 0.657) and roof facts add a little (0.675). The
pooled AUC mostly measures which places were hit harder, where Hazus's gust curve is hard to beat.

Coast distance, stories and value don't help, and coast distance hurts (Laura's houses sit 27 miles
inland and it learns the wrong lesson from them). No change to the odds: the site already moves
the odds by roof shape and cover when they are known (the "What if" switches and the AI's roof
reads), with numbers from the same surveys.

## Fallen trees at 45-100 mph: added to the wind odds (Dec 17)

The single-home check above found Landfall about 10 times under at 60-70 mph near Valdosta, with
tree cover ranking the damaged homes better than the building odds. `scripts/research_tree_risk.py`
-> `tree_risk.json`, `landfall/history/tree_risk.json` (the numbers the site reads),
`survey_tree_cover.csv`.

**Fit (Lowndes County GA only):** 11,770 homes within 400 m of a rated home, 257 rated minor or
worse. logit(chance) = -4.45 + 1.64 x (tree cover share) + 0.87 x (mobile home); the tree term's
90% range is 1.21-2.07. Tree cover is the USFS/NLCD tree canopy map (30 m), 2022. A home under 70%
cover: 3.5% (mobile home 8%); under 5%: 1.3%. This is a floor (homes the teams missed count as
undamaged).

**How it joins:** chance damaged = 1 - (1 - wind) x (1 - weight x tree). The weight rises from 0 at
48 mph to 1 at 61 mph (Enhanced Fujita scale DI 27, hardwood trees: lowest gusts for small limbs and
for large branches broken; was 45-60, an assumption, until Dec 18), and fades from 70 to 100 mph like the survey correction,
because above 100 mph the corrected odds come from surveys that already include fallen trees.
Repairs for tree damage alone: 8.7% of rebuild value, the mean FEMA-verified repair (OpenFEMA IHP,
DR-4734) of 481 Florida homes inspected at 60-80 mph that reached the FEMA floor, over Landfall's own
rebuild value there (was 5%, an assumption, until Dec 18). IHP pays only to make a home safe and
livable, so this is low.

**Tests, bars set before running, none of these homes in the fit:**

| Test | Before | With trees | Bar | |
|---|---|---|---|---|
| Idalia FL, 60-70 mph (FEMA floor 94, owners who asked FEMA 2,477) | 0.2 | 1,553 | floor to asked | passes |
| Idalia FL, 70-80 mph (floor 649, asked 9,891) | 338 | 1,094 | floor to asked | passes |
| Idalia FL, 80-90 / 90-100 mph (asked 8,899 / 3,155) | 806 / 562 | 1,012 / 588 | under asked | passes |
| Surveyed houses 60-80 mph (Irma, Harvey; 12 of 50 damaged) | 0.4, log loss 1.88 | 1.0, log loss 0.98 | closer, better | passes |
| All 3,992 surveyed houses, log loss | 0.578 | 0.568 | no worse | passes |

(The Idalia rows use each home's own tree cover; the Proof tab uses each block group's median
cover on a typical house and shows 1,374 / 945 / 964 / 581.)

**What got worse:** surveyed houses at 80-90 mph were already over-expected (9 found; fair 24.3)
and now 27.4; the 40+ miles band in the Proof tab went from 27.2 to 30.8 expected against 22
found. Idalia is the same storm the fit came from (other state, other teams), and the 60-80 mph
surveyed houses still sit far above the odds (12 found, 1 expected), so the tree risk is a floor
and the low-wind end is still the weakest part of the odds.

**On the website:** every building in a square gets its tree cover from the USFS map (newest
year), and the hurricane odds, repair dollars, simulator and "Over the years" include it. The
building card shows a "Tree cover" line with what it means. Outside the US or if the map doesn't
answer, the typical cover from the fit (26%) is used.

## Wind repair dollars fixed, checked on whole Florida storms (Dec 18)

The Idalia check above found the excess was dollars per damaged home. `hazards.state_loss` now costs each home by
damage state with Hazus's single-family ratios (`cost.HAZUS_DS_RATIO`: moderate 10%, badly damaged 44.7% of rebuild
cost), instead of Hazus's whole repair cost at the gust with the same chance of damage (about 39% per damaged home).

`scripts/research_wind_dollars.py --forms` -> `wind_dollars.json`, `wind_dollars.md`: 263,047 Florida houses and
mobile homes (NSI sample, each for 25), gusts from Landfall's storm model, against Florida OIR insured residential
losses + FEMA uninsured repairs (low) and that + 2% deductibles + homes without insurance (high):

| Storm | Real | Before Dec 18 | Damage states | + Florida tree level |
|---|---|---|---|---|
| Idalia 2023 | $229M-$692M | $350M | $217M | $187M (0.82x low) |
| Helene 2024 | $615M-$1.89B | $5.31B | $4.00B | $3.16B (5.1x low, 1.7x high) |
| Ian 2022 | $16.1B-$46.9B | $52.3B | $29.4B | $28.4B (inside) |
| Milton 2024 | $4.19B-$11.3B | $21.9B | $13.5B | $13.0B (1.15x high) |

(Rerun Dec 18 with the sample scaled to Census ACS 2022 home counts by county, B25024; the first run's random tiles
over-counted some counties, e.g. Charlotte.)

The 7-county Idalia check (`idalia_dollars.json`, rerun) goes from 3.02x to **1.64x** the likely real total.
Four forms were compared on these same storms; nothing is fitted. Helene stays high from its damage count at 50-70 mph.

`scripts/research_low_wind_count.py` -> `low_wind_count.json`, `low_wind_count.md`, `oir_county_claims.csv`: per
Florida county, Landfall's damaged homes against OIR residential claims (county claims x the storm's residential
share) plus FEMA-verified uninsured homes. Low-wind counties came out over mostly from fallen trees, whose Valdosta
fit counted only homes near a rated home. The claims alone would cut the tree log odds by 1.5; FEMA's verified floor
in Idalia's 70-80 mph block groups (`tree_risk.json`) fails at -1.0, so `hazards.TREE_LEVEL_SHIFT` = -0.5. Low-wind
counties over: Idalia 2 -> 1 of 17, Helene 10 -> 9 of 15, Ian 6 -> 3 of 14, Milton 0 of 16; Helene homes damaged at
50-70 mph 68,808 -> 42,091. Left: counties over even without trees (Helene Leon; Helene, Ian and Milton high-wind
counties), a gust or survey-correction question, not trees.

## Storm gusts against Florida weather stations (Dec 18)

`scripts/research_station_gusts.py` -> `station_gusts.csv`, `station_gusts.json`, `station_gusts.md`: Landfall's gust
(`climate.pass_by`) against the measured peak gust at Florida ASOS airport stations (Iowa Environmental Mesonet
archive) in Idalia, Helene, Ian and Milton; 241 storm-station pairs where the station kept reporting through the
storm's closest pass. At 50-90 mph Landfall runs about 5-8% high on average (median ratio 0.92-0.95), but each storm
swings on its own (measured/Landfall: Helene 0.98, Ian 0.88, Idalia 1.18, Milton 1.15). One scale for all storms,
fit on three and tested on the fourth, cuts the miss in three but makes Milton worse (11.0 -> 14.6 mph): no change
to the winds. In Helene's counties over their claims, the measured gusts match or beat Landfall's in Duval, Lee,
Orange and Leon (the excess there is the damage odds, mostly fallen trees); Citrus, Marion and Columbia read 15-26 mph
too high.

## Refitting the fallen-tree odds on Florida claims (Dec 18)

`scripts/research_tree_florida.py` -> `tree_florida.json`, `tree_florida.md`: the tree odds' level and tree-cover slope
fit on Florida counties (OIR residential claims paid, now in `oir_county_claims.csv` with paid/unpaid columns, plus
FEMA-verified uninsured homes), each home's own 2022 tree cover (USFS/NLCD canopy), four storms, each held out in turn.
Bar failed: the fit does worse than the shipped odds on Helene (x2.2 -> x4.9) and Ian (x1.9 -> x2.5). The same gust gives
very different claims by storm (Orange County at about 60 mph: Helene ~300 homes paid, Ian ~16,000), because county
claims mix rain, tornadoes and surge with wind and trees. Tree odds unchanged.

## Homes losing power (Dec 19)

`scripts/research_power.py` -> `power.json`, `power.md` and `landfall/history/power.json`: share of customers out
(most out at once / customers) and hours out (customer-hours / most out at once) per Florida county for 11 hurricanes
2016-2024 from Oak Ridge EAGLE-I (15-minute county counts; one-hour running median drops doubled snapshots), against
Landfall's county gust. Logit share and log-linear hours, each storm held out in turn. Bar failed: 5 of 11 statewide
counts within half to twice (high for weaker storms, about 3x; Irma 0.37x). Gust bands match within 11 points.
Shipped as the "Homes losing power" tile, labeled rough.
