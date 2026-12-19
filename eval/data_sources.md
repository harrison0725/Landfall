# Where Landfall's numbers come from

A check of every dataset and every fixed number Landfall uses to predict damage (November 27, 2026).
Each one is either **sourced** (it comes from a published dataset, standard or study), **measured**
(Landfall fit it to field surveys), or a **guess**, which comes with the scientific reason for it.
Guesses that didn't hold up were replaced. They are listed at the end under "Fixed in this check".

**The complete list, checked by a test, is `landfall/numbers.py`** (Dec 18): every fixed number in the
estimate code with its value, kind (published, measured, setting, assumption) and source.
`tests/test_numbers.py` fails if a number there stops matching the code, if a "measured" number has no
script, or if a new number appears in the estimate modules without an entry. The app shows the list at
`/static/numbers.html` (linked from each square's "Where these numbers come from").

## 1. Buildings

| What | Where it comes from | Kind |
|---|---|---|
| Where buildings are, walls, foundation, stories, value | USACE National Structure Inventory (NSI). NSI itself fills in walls and foundation from regional patterns where county records lack them | sourced |
| Year built, living area, value (Florida) | Florida Department of Revenue statewide tax roll | sourced |
| Year built (LA fires) | CAL FIRE damage inspections (DINS), from the county assessor | sourced |
| Walls and stories seen from the street | Mapillary street photos, read by the AI | measured (78% agreement with the Helene survey) |
| Outlines | Microsoft building footprints | sourced |
| Northwest Gainesville survey area: year built, effective year, outside walls, roofing, stories, heated area, re-roof permits since 2010 | Alachua County Property Appraiser bulk CAMA download + public parcels; City of Gainesville re-roof permits (dataGNV) as a cross-check (`scripts/build_survey.py`, `landfall/survey.py`) | sourced (Dec 2026) |
| Flood zone, base flood elevation | FEMA National Flood Hazard Layer | sourced |
| When homes were built, by state (for buildings with no year built) | US Census ACS 2019-2023, table B25034 (`scripts/build_housing_age.py`) | sourced (new) |
| Unknown walls taken as wood frame | Census Survey of Construction: about 93-95% of new US single-family homes are wood. Rarely used, because NSI almost always has walls. In Florida, where concrete block is common, this guess would be wrong, so it only covers the few buildings NSI misses | guess, reasoned |
| Floors from building height: 3.2 m per story | Typical floor-to-floor height (2.7-3.0 m ceiling plus the floor), as used in global building-height datasets | guess, reasoned |
| First floor 1-3 ft above ground (old houses outside flood zones, X zones) | Hazus default first-floor heights for slab and crawlspace | sourced |
| Old (pre-1975) houses in A and V zones: 0.4-6.8 ft above ground | Middle half of 2,004 such houses surveyed after Helene and Ian; only 16% were 1-3 ft, because many were raised later (`scripts/first_floors.py`) | measured (new) |
| Houses from 1985 on: floor 2-5 ft above the base flood elevation | Middle half of 35 FEMA elevation certificates in Fort Myers Beach (median 3.9 ft above), not at it | measured (new) |
| Which years count as built to the flood map: 1985 on yes, before 1975 no | NFIP rules: buildings from before December 31, 1974 (or before the town's first flood map) are "pre-FIRM". Most towns got their first map between 1974 and the mid-1980s, so 1975-1984 is left unknown | sourced rule, reasoned cutoff |

## 2. How strong the disaster is

| What | Where it comes from | Kind |
|---|---|---|
| Hurricane categories (middle of each Saffir-Simpson band) | NHC Saffir-Simpson scale | sourced |
| 3-second gust from 1-minute wind, x1.22 | ASCE 7 Durst curve ratio (1.52 / 1.24) | sourced |
| Wind weakening inland | Kaplan and DeMaria (1995) decay model (26.7 kt floor, 0.9 reduction, 0.095 per hour) | sourced |
| How fast storms move inland: 13.6 mph, range 6.3-28.4 mph | Median and 10th/90th percentile of 174 US hurricane landfalls since 1950 in HURDAT2 (`scripts/forward_speed.py`). The code used 14, 6 and 28 until Dec 18 | measured |
| Storm surge depth | NHC Storm Surge Risk Maps (SLOSH maximum of maximums) | sourced |
| Design wind speed | ASCE 7-16 hazard tool at the location | sourced |
| Design wind speed when ASCE's tool is down and the place is over 150 miles inland | 115 mph, the ASCE 7-10 interior speed for homes | sourced (new) |
| Tornado categories, wind ranges | Enhanced Fujita scale (SPC) | sourced |
| Tornado history | SPC tornado database, 1995 on | sourced |
| How much of a tornado's path gets each EF level | NWS damage survey maps of 876 tornadoes | measured |
| Earthquake shaking (MMI to PGA) | Worden et al. (2012), as USGS ShakeMap uses | sourced |
| Seismic design level | ASCE 7-16 design maps at the location (USGS), grouped as FEMA P-749 section 4 does; state lists only if USGS is down | sourced (new) |
| Past hurricanes | NHC HURDAT2, 1950 on | sourced |
| Wind over land, x0.81 | NIST/ARA measured gusts in six storms vs the vortex model | measured |
| 2050 sea level | 2022 Interagency Sea Level Rise Report, Intermediate, at the nearest tide gauge | sourced |
| 2050 winds +3% | Knutson et al. (2020), scaled to 2041-2060 as IPCC AR6 does | sourced |
| Sea temperature | NOAA ERSST v5; 2050 from 41 CMIP6 models (SSP2-4.5) | sourced |

## 3. Damage

| What | Where it comes from | Kind |
|---|---|---|
| Wind damage | Hazus Hurricane v5.1 curves (NHERI SimCenter library), building details from the SimCenter rulesets | sourced |
| Wind damage adjusted to what surveys found | Fit to field surveys of 7 places, 7,431 buildings | measured |
| Calibration fades out below 100 mph, gone at 70 | The surveys' lowest wind band (80-90 mph) found 0-3% of roofs damaged, below the fitted curve | measured |
| Roof shape: gable or hip by year built (69% gable before 1976, 56% 1976-2001, 47% 2002 on) | 2,551 houses whose roof shape field surveys recorded (WiSPD, PRJ-4186; `scripts/roof_shapes.py`). Hip roofs had 0.66 times the odds of roof damage at the same wind (0.54-0.81), as Hazus expects | measured (new) |
| Water damage | Helene survey (DesignSafe PRJ-6245) and two more surveyed towns, by water above the floor | measured |
| Water damage for river floods | Measured on the coast (A zones, where waves were small). River floods are slower and carry no salt, so this probably runs a little high for them | measured elsewhere, noted |
| Repair cost from water | FEMA FIA depth-damage curves; for surge raised by the water's depth outside (about 1.0x with 1 ft, 1.3x at 4 ft, 1.6x at 12 ft), fit to 9,044 Florida single-family NFIP claims with tidal water inside from storms other than Helene and Ian (`scripts/build_water_cal.py`) | sourced, calibrated (new Dec 17) |
| Wind + water combined | Hazus combination table | sourced |
| Roof cover, where known (tile 0.28x, metal 0.68x, 3-tab shingles 1.49x the odds of damage of laminated shingles) | 2,804 houses in the WiSPD surveys, same wind, era and storm (`scripts/roof_cover.py`). Used for "damaged" only: held out by storm it improved log loss (0.635 to 0.620) but not for bad damage | measured (new) |
| Garage: the ruleset's standard garage | Surveyed: 41% of homes to 1976 have one, 57% 1977-2000, 73% after. But homes with garages had less damage (odds 0.53), the opposite of Hazus, and mixing the shares in scored worse, so the default stays | measured, default kept |
| Tornado damage | Enhanced Fujita damage indicators 2 and 3 (homes and manufactured homes) | sourced |
| Earthquake damage | Hazus Earthquake v6.1 curves | sourced |
| Wildfire, Helene-like surge | Share of look-alike buildings damaged in the LA 2025 fires and Cedar Key | measured |
| Flooding alone is not damage | Harry's decision (Nov 18) | project rule |
| Major = water over 18 inches in a living space | FEMA Preliminary Damage Assessment Guide (2021) | sourced (citation checked) |

## 4. Repair cost

| What | Where it comes from | Kind |
|---|---|---|
| Building value (US) | NSI structure value x 1.25: NSI gives a depreciated value in its base-year dollars; NFIP replacement costs ran 1.25x NSI values at 2024 prices in 30 Florida zips (5% a year; zips spread 0.93-1.79). Or the Florida tax roll | sourced, calibrated (new Dec 17) |
| Building value (outside the US) | JRC global damage database (Huizinga et al. 2017), national averages in 2010 prices, not adjusted for inflation (the output says so) | sourced, dated |
| Cost by water above the floor | FEMA P-784 (Substantial Damage Estimator) bands | sourced |
| Cost by damage category | Hazus repair cost per damage state for homes: 2%, 10%, 44.7%, 100% | sourced (new) |

## 5. "What if they were built differently?" switches (square panel)

| Switch | What changes | Where it comes from | Kind |
|---|---|---|---|
| Hip roofs | Chance of damage x odds 0.66 against gable, relative to the era's surveyed gable/hip mix | 2,551 surveyed houses (WiSPD, `scripts/roof_shapes.py`) | measured |
| Metal roofs | Chance of damage x odds 0.68 against laminated shingles, relative to the era's cover mix | 2,804 surveyed houses (WiSPD, `scripts/roof_cover.py`) | measured |
| Storm shutters | The Hazus wind model of the same house with shutters (and a braced garage door, as the SimCenter rulesets pair them) | Hazus Hurricane v5.1 | sourced, not field-checked (no survey recorded shutters) |
| Floors 3 ft higher | Every surveyed first-floor height + 3 ft in the water damage model | Helene/Ian water damage fit | measured model, what-if input |
| Built to today's code | Year built set to this year, so the Hazus code-era details and the surveyed build-era effects apply | Hazus rulesets + calibration (2002 on: roof odds 0.58, less water damage) | sourced + measured |

Roof switches change "damaged" only (like roof cover); repair cost follows the new chance. Results are the
square's totals for every mix of switches (`hazards.what_if`), shown as the change from the buildings as they are.

## 6. "Make a disaster" (your own hurricane, tornado, earthquake or flood)

The user draws the disaster; each building then gets the same damage curves as sections 3 and 4.
Code: `landfall/simulate.py`, map panel `app/sim.js`.

| What | Number | Source |
|---|---|---|
| Hurricane wind at a building | modified Rankine vortex, half the forward speed added on the right side, gust 1.22 x 1-minute wind, x0.81 over land | as "Over the years" (`landfall/climate.py`): Willoughby and Rahn (2004) radius of strongest wind; 0.81 fit to NIST/ARA measured winds of six storms |
| Hurricane strength between the user's points | changes in a straight line with distance along the path | the user sets it |
| Storm size | 0.51x / 1x / 2.09x the usual radius of strongest wind | Willoughby and Rahn (2004) for "average"; small and large are the 10th and 90th percentiles, around their median, of the best-track radius of maximum wind at 140 US hurricane landfalls (HURDAT2 carries it from 2021, and for earlier US hurricanes since Feb 2024; `scripts/storm_size.py`). Were 0.6x / 1.6x round numbers until Dec 18 |
| Storm surge | share of the NHC Category 1 worst case in the square = 0.042 + 0.00015 x (strongest 12-hour mean of the wind blowing in off the water at the building, kt²) + 0.0019 x (strongest wind there, kt), from the run's own wind field | fit at ten Gulf tide gauges, 92 storm-gauge pairs since 2004 (scripts/research_surge_big.py): 1.41 ft miss with each gauge left out (old rule 1.61); Helene at Cedar Key 7.8 ft vs 9.3 measured. Gauges got their open-water direction by hand; buildings use the nearest coast. "Over the years" keeps the older Cedar Key fit on the storm's top wind |
| Tornado wind across the path | top wind on the center line, each EF level's lowest wind where NWS survey maps show that level ends, below EF0 at the edge | NWS damage survey maps of 876 tornadoes (`landfall/history/tornado_wind.json`) |
| Earthquake shaking | peak ground acceleration from Boore, Stewart, Seyhan and Atkinson (2014), NGA-West2, unspecified faulting, California attenuation; distance to the line the user draws | Earthquake Spectra 30(3); coefficients as in OpenQuake's `boore_2014.py` (PGA row) |
| Ground (Vs30) | rock 760, firm soil 400, soft soil 250 m/s | NEHRP site classes B/C, C/D, D/E boundaries, rounded |
| Flood water at a building | water surface = ground where the user put the water + the depth set there; depth = surface - ground at the building, within the reach the user sets | ground from USGS 3DEP lidar (elevation.nationalmap.gov `getSamples`); a "bathtub" fill with no levees or flow |
| One-point flood on a river | the river near the click is found on 3DEP lidar (30 m, priority-flood flow directions as in drainage.py: the click walks downhill up to 1 km to ground with 2 km² or more draining to it, then follows the river 4 miles downstream); a straight line fit to the river's lidar height (worst-fitting fifth dropped) sets its slope; the water surface runs parallel to it, ground behind the click placed back along the river's direction | checked on 125 USGS high-water marks, Guadalupe River July 2025 (scripts/research_river_slope.py): typical miss within 2 miles 3.0 ft (flat 5.5 ft; corrected Dec 14 after a height-image stretch fix); heights from the USGS image service, or the AWS open terrain tiles (same 3DEP heights) when it times out; no river found within 1 km or a line rising downstream: the water stays flat |

Not field-checked as a whole: no survey has been compared against a user-drawn disaster. The pieces are
the same ones checked in sections 2-4 (hurricanes against seven surveyed places), except the earthquake
shaking model and the flood fill, which are new.

Added Dec 4 (ideas from a "time machine" map of a Dutch island):

| Piece | What it uses | Source / reason |
|---|---|---|
| Town over time | buildings standing by a year = year built <= that year; colored 2002+ / 1976-2001 / before 1976 | year built from the national structure inventory (NSI); buildings torn down earlier are missing, so past towns are undercounted |
| 3D rising water | ground every ~20 m from USGS 3DEP lidar (`exportImage`, ft NAVD88); each building a house-wide block as tall as its NSI floors (about 10 ft each); water fills every cell below the level | simple fill, no levees, flow or waves; depth at the ground, not above the floor |
| Surge and wind direction | wind at each building turns counterclockwise around the eye, 20 degrees in toward it; push on the water = the wind there x how straight it blows in off the water (its onshore part); seaward side from the Natural Earth coastline (land on the left) | inflow angle 22.6 degrees, the mean from 1,600+ dropsondes in 18 hurricanes (Zhang and Uhlhorn 2012, Monthly Weather Review 140); was 20 until Dec 18, and the surge rule was refit with 22.6 (gauge-out miss 1.44 ft, was 1.41; Helene at Cedar Key 7.5 ft, was 7.8); the onshore part feeds the gauge-fit surge rule above. Replaces "right side of the track" |
| Predicted strength along a drawn path | hurricane: holds over water; at landfall x0.9, then Kaplan & DeMaria (1995) inland decay with time over land (26.7 kt floor, alpha 0.095 per hour) at the chosen forward speed; land from the Natural Earth coastline. Tornado: holds, then loses up to 35% over the last fifth of the path | the same decay the app uses for real storms inland; it does not know warm water, dry air or wind shear, so the panel says so and lets the user set any point |
| Squares in a storm's range | land square miles whose middle is within hurricane-force reach of the drawn track (radius of strongest wind from Willoughby and Rahn 2004, wind falling as 1/sqrt(distance), 64 kt sustained), or within a tornado's half-width + 0.7 mi; land from the Natural Earth coastline; tried in 4 rings out from the track, both sides, from landfall inland; first 20 with buildings (National Structure Inventory) are used | the same wind profile the run uses; a sample of the range, not every building in it (a big hurricane covers thousands of square miles) |
| One building moment by moment (tap a dot) | the run's own wind and surge model at that building at each step of the track (hurricane, every half mile, 120 moments shown) or each ~50 ft of a tornado's path; chance of damage so far = the same Hazus/EF curves on the strongest wind and deepest water up to then | assumption: damage done stays done, and the chance at the end equals the run's; earthquakes and floods reach each building at once, so the card shows before and after only |
| One building on its own ("One building" test) | tapped building from the National Structure Inventory, with the buildings within about a quarter mile of it (0.006 degrees square) setting the local storm surge level; built differently = the same switches and code eras as the squares test, on that building only | assumption: the quarter mile around it stands in for its square mile when it isn't in a picked square, so its surge level can differ a little from a full run |
| Hurricane rain at a building | NHC R-CLIPER (Tuleya, DeMaria and Kuligowski 2007, Weather and Forecasting 22:56-70, Table 2 "NHC" constants, checked against the paper): average rain rate by distance from the center (to 500 km) and top wind, added up along the track at the storm's forward speed | checked against measured rain (scripts/check_rain.py -> eval/rain_check.csv): R-CLIPER on HURDAT2 best tracks vs NOAA ACIS daily gauge totals at Florida airports, 50 station-storms in 15 storms 2004-2024. Measured/R-CLIPER: 25th 0.97, median 1.25, 75th 2.31, 90th 3.07, 95th 4.09 (all gauges together 1.45). So Typical = x1.25, Very wet = x2.3 (wetter than 3 storms in 4; Ian at Orlando 13.2 in measured, NCEI, is 2.2x), Record = x4.1 (1 in 20; Milton at St. Petersburg 18.9 in, NWS Tampa Bay, is ~4.7x). Was x1/x2.4/x4.3 from two storms only. |
| Rain water at a building (hurricanes) | runoff by NRCS TR-55 Table 2-2a urban curve numbers (1-acre lots for mostly trees, 1/4-acre lots for lawns, commercial for little green) on the square's soil groups from USDA NRCS SSURGO (Soil Data Access, area-weighted by map unit and component). Where it goes (landfall/drainage.py, on USGS 3DEP heights at 30 m over ~10 km around the square): priority-flood depression filling (Barnes et al. 2014) finds closed dips and which way water runs; a dip fills with the runoff beyond what the drains carry (NOAA Atlas 14 5-year 24-hour rain; FDOT Drainage Manual 2024 Table 3.1) from all the ground draining into it, never past where it spills; the rest runs to creeks (0.5 km2 or more drained). A creek's flow is the runoff from everything upstream over the time it takes to get there (0.3 m/s shallow flow); its rise comes from a synthetic rating curve, Manning's equation on height-above-nearest-drainage (HAND) geometry per ~300 m stretch, n = 0.05 (Zheng et al. 2018; NOAA OWP SRC; NWM-HAND). The building's water is the deeper of its dip's pond and its creek's rise above it | checked against USGS creek gauges (scripts/check_drainage.py -> eval/drainage_check.csv): 184 storm rises at 29 small Florida creeks (0.3-12 sq mi) in 8 storms 2017-2024, rain from PRISM via NOAA ACIS. The raw rating put rises at 0.46x measured (median); refit leaving out each storm, 1.8-2.3x, so rises are doubled (drainage.STAGE_FACTOR). After that: median error about -0.3 ft, mean miss 2.1 ft, correlation 0.4 (any one creek can be off about 2 ft). Rerun Dec 14 after fixing stretched USGS height images (adjustAspectRatio=false): 203 rises at 31 creeks; raw rating 0.34x measured, leave-one-storm-out factor 2.8-3.0, but the factor is kept at 2 because it gives the smallest miss (doubled: median error -0.6 ft, mean miss 2.0 ft, correlation 0.53; at 2.75 the median error is 0 but the mean miss is 2.4 ft). Assumptions: dual soil groups (A/D) count as undrained (D); urban-land soil components left out; no soil data -> group C; creek water at 0.3 m/s; lidar shows a creek's normal water surface, not its bed, so rises are above normal water; creeks that drain ground beyond the ~10 km map are flagged (their water may run deeper); no pumps, no tides backing up creeks, no fast-draining sinkholes. Replaces the first version's quarter-mile fill, which had no outflow and put 8.7 ft in a Gainesville creek valley under Record rain. |
| Helene replay: water and wind | NOAA CO-OPS gauge 8727520, 6-minute verified water level (peak 10.84 ft NAVD88, Sep 27 04:42 UTC), tide predictions, wind (gust 84 mph) | `scripts/build_helene_replay.py` -> `landfall/history/helene_replay.json` |
| Helene replay: track | NHC best track AL092024 (HURDAT2), landfall 03:10 UTC Sep 27 at 140 mph | already in `hurricane_tracks.json` |
| Helene replay: buildings | 771 buildings rated after the storm (DesignSafe PRJ-6245, overall damage 0-6; damaged = 2+, badly = 4+), ground and first-floor heights | the survey gives the end state only; the replay shows damage when the gauge tops the building's floor (or at the strongest gust if never), which is our assumption. Ground below the highest normal tide (1.46 ft) counts as wet only above that tide |

## 7. Disaster timeline for a country

Pick a country: which disasters hit it, what they cost each year, and how long the lights took to
come back. Code: `landfall/timeline.py`, panel `app/timeline.js`, data built by
`scripts/build_timeline.py` and `scripts/build_recovery.py` into `landfall/history/timeline/`.
Check: `eval/timeline_check.md`.

| What | Number | Source / reason |
|---|---|---|
| Which disasters | every GDACS orange or red alert since 2000 (cyclones, earthquakes, floods, volcanoes, droughts, wildfires), newer alerts fetched live | GDACS (UN OCHA / EU JRC) `geteventlist` API. Green alerts and small local events are left out. 20 alerts list no country; those get the countries under their hardest-hit zone |
| US disasters and cost per event | 403 events 1980-2024, CPI-adjusted cost, deaths | NOAA NCEI billion-dollar disasters (`events-US-1980-2024.csv`). NOAA stopped the list in May 2025; Climate Central carries it on, 2025+ not included |
| Losses per year | damages (constant 2025 US$) and deaths by type, per country | EM-DAT (CRED / UCLouvain, 2026) via Our World in Data indicators. EM-DAT's event table needs an account, so losses are by year. Many events have no loss figure |
| Recovery | days from the darkest night until 80% of the outage is gone (dark share under normal + 20% of the outage, and under normal + 35% at the next look) | NASA Black Marble VNP46A2 (gap-filled, BRDF/moonlight-corrected), read from NASA GIBS WMS. No login needed |
| A lit place | 500 m pixel at least 3 nW/cm2/sr in the median of 8 nights 7-40 days before | our cut; GIBS colors stop at 38.2 nW, so bright city cores are capped (they still count as dark when they fall under half) |
| Gone dark | under half its before light | our cut; adding up all light instead hid outages, because other places brighten (rescue lights, generators) |
| Hardest-hit area | GDACS red wind zone (cyclones), USGS shaking intensity VIII+ (or VII+, VI+) from GDACS (earthquakes), else 40 km around the GDACS point; only the chosen country's land (Natural Earth 1:50m) | GDACS `getgeometry` |
| Rough | fewer than 250 lit places | a few clouds or lamps swing the share; shown faded and labeled |
| Looks after the worst night | 3, 7, 10, 14, 21, 28, 35, 42, 56, 70, 90, 120, 150, 180, 240, 300, 365, 450, 540, 730 days, each the median of 3 nights | single nights right after a storm can be filled in with an older clear night (gap filling) and look normal, so only three-night looks can confirm "back" |

## Fixed in this check

1. **Buildings with no year built were treated as old.** The survey calibration and the water damage
   took an unknown year as pre-1976, and earthquakes took it as 1960. Now they are averaged over the
   state's homes by when they were built (Census ACS). In Florida that is 28% before 1976, 45%
   1976-2001 and 27% 2002 on. Effect: a Florida house with no year built, 120 mph gust and 3 ft of
   surge now has a 17% chance of bad damage, down from 26%.
2. **The unknown-year mix in the wind curves was even thirds** (1960, 1990, 2010). Now each code
   cutoff year is weighted by the state's Census shares.
3. **Storm speed inland was 12 mph (range 8-24) with no source.** Now 13.6 mph (6.3-28.4), measured
   from 174 US landfalls.
4. **Seismic design level came from a state list** (all of Nevada "high", all of Tennessee
   "moderate"). Now from the USGS design maps at the place: Memphis and Charleston come out high,
   Billings low.
5. **Repair cost by damage category used round numbers with no source** (Affected 0-10%, Minor
   10-25%, Major 25-75%, Destroyed 75-100%). Now the ranges sit between Hazus's repair cost ratios:
   Affected 0-4.5%, Minor 4.5-21%, Major 21-67%, Destroyed 67-100%.
6. **No rule for design wind far inland when ASCE's tool fails.** Now 115 mph, ASCE 7-10's interior
   value.
7. **The year was fixed at 2026 in the code.** Now it reads today's date.
8. **Roof shape was half gable, half hip.** Now the shares surveyed on 2,551 houses, by year built. The calibration was refit: Hazus alone now gets counts closer (median count error 29% to 26%); the calibrated model is unchanged (log loss 0.632).
9. **The 18-inch flood line cited state guides "to be checked".** Checked against FEMA's 2021 PDA
   Guide and cited directly.

## Also learned from the surveys (Nov 27)

- **FEMA's own ratings count water.** Lee County's FEMA inspections after Ian rated 98% of 2,973 Fort
  Myers Beach buildings Minor or worse and 71% Major or worse, while the survey's structural damage
  states found 48% damaged. Most of the gap is water inside, which Landfall states as flooding, not
  damage. Landfall's chance of damage still ranks the buildings FEMA called Destroyed well (AUC 0.76).
- **Walls and windows:** in the wind-only surveys, 85% of damaged houses had roof damage; 10% had only
  wall or window damage, which the wind ratings Landfall is calibrated to already include.
- **Wildfire:** in the LA fires, homes built before 1990 burned more in Eaton (53% destroyed vs 23-26%
  for newer). Landfall already matches on age. Vents, eaves and siding are in CAL FIRE's data, but
  Landfall can't know them for a new place without reading street photos.

## Fixed Dec 18 (every number traced)

1. Forward speed in the code was rounded (14, 6, 28 mph) while the measurement is 13.6, 6.3, 28.4. Now exact.
2. Storm sizes "small" and "large" were round numbers. Now measured from 140 US landfalls' best-track radius.
3. Surface inflow angle 20 degrees had no citation. Now 22.6 (Zhang and Uhlhorn 2012); surge rule refit.
4. "Farther than 50 miles from the coast the surge maps have no surge" was wrong: Category 5 worst-case water
   reaches 65.7 miles from the coastline (bays the coastline leaves out). Now 66 (`scripts/surge_reach.py`).
5. Tree wind ramp (45-60 mph) and tree repair (5%) were assumptions. Now the EF scale and FEMA repairs.
6. Two assumptions remain, each with its reason on the page: the eye 40+ miles inland pushes no surge, and
   3.2 m of building height per story where no record gives stories (outside the US).

## Still open

- Roof deck nails and the rulesets' other hidden details can't be seen or found in any survey.
- Roof cover is used only where it is known; nothing reads it yet. Aerial or street photos could.
- Roof shapes come from Gulf Coast surveys (FL, TX, LA); Louisiana's houses had far more hip roofs (35% gable).
- NSI fills in walls and foundation from regional patterns where it has no record; Landfall can't
  tell which ones those are.
- JRC values outside the US are in 2010 prices.

## Fallen trees (Dec 17)

- Fallen-tree risk at 48-100 mph (`hazards.tree_chance`): logit = -4.45 + 1.64 x tree cover share +
  0.87 x mobile home, full weight 61-70 mph, rising from 0 at 48 mph and fading to 0 at 100 mph.
  48 and 61 mph are the lowest gusts of the Enhanced Fujita scale's tree indicator (DI 27, hardwood
  trees) for small limbs broken and large branches broken (was 45 and 60, an assumption, until Dec 18).
  Tree damage alone costs 8.7% of rebuild value: the mean FEMA-verified repair of 481 Florida homes
  inspected at 60-80 mph after Idalia that reached the FEMA floor (OpenFEMA IHP; was 5%, an assumption). Fit on Lowndes County GA damage assessments after Idalia (ArcGIS "Lowndes
  Damage Assessments view": 257 rated of 11,770 nearby homes) with USFS/NLCD tree canopy 2022; tested
  on FEMA's Idalia inspections in Florida and the surveyed houses (`scripts/research_tree_risk.py`).
- Florida level (Dec 18, `hazards.TREE_LEVEL_SHIFT` = -0.5 on the log odds, odds x 0.61): the Valdosta fit counted
  only homes near a rated home, so it ran high in Florida. In each Florida county, Landfall's damaged homes should
  stay under OIR residential claims plus FEMA-verified uninsured homes (`scripts/research_low_wind_count.py`,
  `eval/research/low_wind_count.md`). The claims would cut to -1.5, but at -1.0 Idalia's 70-80 mph homes fall under
  FEMA's verified floor, so the cut is -0.5, the largest that keeps every FEMA band. Low-wind counties (median gust
  under 75 mph) over their claims: Idalia 2 -> 1 of 17, Helene 10 -> 9 of 15, Ian 6 -> 3 of 14, Milton 0 of 16.
  Homes damaged at 50-70 mph in Helene: 68,808 -> 42,091.
- Tree cover at each building (`landfall/trees.py`): percent of the 30 m cell under tree crowns,
  newest year, from the USFS/NLCD tree canopy map (imagery.geoplatform.gov ImageServer getSamples).

## Storm debris to clear (Dec 18)

The square panel's "If it hits" tab gives, for a hurricane, the cubic yards of debris crews would haul away
from the square's homes (`landfall/debris.py`). It is the US Army Corps of Engineers Hurricane Debris
Estimating Model, Q = H x C x V x B x S, as state debris plans give it (New Jersey DEP, South Dakota DPS):

| Factor | Values | Where Landfall gets it |
|---|---|---|
| H households | | Structure inventory use code (RES1/RES2 one home; RES3 the middle of the Hazus unit range, or the Florida tax roll's unit count) |
| C cubic yards per household | Cat 1-5: 2, 8, 26, 50, 80 | The storm's gust at the square (after inland decay) as a 1-minute wind, Saffir-Simpson |
| V tree cover | light 1.1, medium 1.3, heavy 1.5 | USFS/NLCD canopy, median of the homes; cut at thirds (**assumption**: the Corps defines the classes in words) |
| B businesses | light 1.0, medium 1.2, heavy 1.3 | Share of buildings that aren't homes, cut at 10% and 25% (**assumption**, same reason) |
| S rain | dry 1.0, wet 1.3 | Both shown |

The Corps says +/-30%. Checked on three past storms (`scripts/check_debris.py`, `eval/debris_check.md`):
Michael 2018 in Bay County came out about half of what was reported, Irma 2017 in Lee County close, and
Ian 2022 in Lee County about 1.7 to 3.4 times what was reported, outside the reported range. The bar set before
running (all three overlap) **failed** on Ian. Reported debris came to 0.29 to 3.33 times Landfall's number, so
the panel labels the figure "Rough" and shows that spread as its range, not the Corps' 30%.

## Wind repair dollars (Dec 18)

Until Dec 18 a wind-damaged home carried Hazus's whole repair cost at the gust where Hazus gives the same chance of
damage, about 39% of its rebuild cost per damaged home. FEMA's verified repairs (8.7% at 60-80 mph after Idalia,
`tree_risk.json`) and Florida's insured dollars per residential claim ($7,900 Helene, $13,300 Milton) put it far lower.
Now `hazards.state_loss` costs each home by damage state with Hazus's single-family ratios (`cost.HAZUS_DS_RATIO`:
damaged but not badly 10%, badly damaged 44.7%), the same ratios the drafted FEMA categories use.

Checked on whole storms (`scripts/research_wind_dollars.py`, `eval/research/wind_dollars.md`): 263,047 sampled
Florida homes scaled to Census ACS 2022 home counts by county (B25024), Landfall's own storm model, against Florida OIR insured residential losses plus FEMA's repairs for
uninsured owners (low) and that plus deductibles and uninsured homes (high).

| Storm | Real | Before Dec 18 | Damage states | + Florida tree level |
|---|---|---|---|---|
| Idalia 2023 | $229M-$692M | $350M | $217M | $187M (0.82x low) |
| Helene 2024 | $615M-$1.89B | $5.31B | $4.00B | $3.16B (5.1x low) |
| Ian 2022 | $16.1B-$46.9B | $52.3B | $29.4B | $28.4B (in range) |
| Milton 2024 | $4.19B-$11.3B | $21.9B | $13.5B | $13.0B (1.15x high) |

Not fitted: four costing forms were compared on these same storms (Hazus alone, damage states, damage states with
Hazus's severe cost), so this is a choice made on them, not a held-out test. **Helene stays high** because Landfall
counts about 69,000 homes damaged at 50-70 mph gusts across the peninsula; that count, not the cost per home, is
the next thing to check. Badly damaged homes at Category 5 winds are costed at 44.7%, not 100% for those destroyed;
no storm here reached that wind over many homes.

## Homes people can't live in (Dec 18)

The square panel's "If it hits" tab gives, for a hurricane, how many homes would be too damaged to live in
(`landfall/displaced.py`): Hazus's uninhabitable-unit function as fit by Shakya, Bhowmik, Pang et al. (Clemson University,
"A Framework for Estimating Hurricane-Induced Housing Demand", eq. 5; par.nsf.gov/servlets/purl/10648061):
share = 2x^1.6 / (1 + x^2.6) for houses and 2x^1.3 / (1 + x^2.2) for apartments, x = the square's mean repair share.
Checked on four Florida storms (`scripts/research_uninhabitable.py`, `eval/research/uninhabitable.md`) against homeowners
FEMA inspected and found unlivable (rental help or destroyed, no flood; OpenFEMA IHP): Landfall gives 2.3x (Helene),
4.9x (Ian) and 2.8x (Milton) FEMA's count, which is a floor (only owners who applied), and under the homes damaged.
Idalia fails: 176 vs FEMA's 2,064, mostly inland mobile homes where Landfall's winds run low (`station_gusts.md`).
The panel labels it "Rough" and says so.

## Homes losing power (Dec 19)

For a hurricane, the square panel's "If it hits" tab gives the share of homes that lose power and how long they
typically wait (`landfall/power.py`, `landfall/history/power.json`). Fit by `scripts/research_power.py` on Oak Ridge
National Laboratory's EAGLE-I archive (customers out per county every 15 minutes, figshare 24237376) for 11 Florida
hurricanes 2016-2024, against each county's median home gust from Landfall's storm model: share out = most customers
out at once / customers (one-hour running median drops doubled snapshots); hours out = customer-hours / most out at once.
Left out one storm at a time, the statewide count lands within half to twice the real one for 5 of 11 (bar was 9):
high for the weaker storms (Michael, Nicole, Debby about 3x), low for Irma (0.37x). By gust band the share matches
within 11 points (`eval/research/power.md`). Labeled "Rough"; outside Florida also "Florida fit".
