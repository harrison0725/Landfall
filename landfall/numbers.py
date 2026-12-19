"""Every fixed number Landfall's estimates use, with where it comes from.

Each entry names a constant in the code (module.NAME, or module.NAME[key]) and says what it is,
its value, and its kind:

* published: taken from a standard, an official dataset or a peer-reviewed paper (cited).
* measured: Landfall fit or counted it on trusted data (official records or field surveys); the
  script that does it is named, so anyone can run it again.
* setting: how far to look, how fine a grid, how many to show. It changes speed or detail, not
  what the evidence says; the reason is given.
* assumption: no source could be found. Each one says why it is reasonable and what it affects.

tests/test_numbers.py checks that every value here matches the code, that every script named
exists, and that no new number appears in the estimate modules without an entry. The app shows
this list on its "Where the numbers come from" page (/api/numbers).
Tables of fitted numbers in landfall/history are listed in TABLES with the script that makes them.
"""

from __future__ import annotations

KINDS = {
    "published": "From a standard, an official dataset or a peer-reviewed paper",
    "measured": "Fit or counted by Landfall on official records or field surveys (script named)",
    "setting": "How far to look or how fine to work; changes speed or detail, not the evidence",
    "assumption": "No source found; the reason it is reasonable is given",
}

HAZUS = "FEMA Hazus Hurricane Technical Manual v5.1 / Hazus Earthquake v6.1, via the NHERI SimCenter damage and loss model library"
HURDAT2 = "NOAA National Hurricane Center best tracks (HURDAT2, Atlantic, 1950 on)"
USACE_DEBRIS = ("US Army Corps of Engineers Hurricane Debris Estimating Model (Q = H x C x V x B x S), as given in the New Jersey DEP "
                "and South Dakota DPS debris management plans and the Emergency & Environmental Centre debris estimation summary")
USACE_URL = "https://archive.eecentre.org/resources.eecentre.org/wp-content/uploads/sites/6/2021/05/DebrisEstimation.pdf"
WISPD = "Wind-damaged single-family home surveys (WiSPD, DesignSafe PRJ-4186: Harvey, Irma, Michael, Laura)"

N = list[dict]


DISPLACED_URL = "https://par.nsf.gov/servlets/purl/10648061"


def _n(name, value, what, kind, source, script=None, url=None):
    d = {"name": name, "value": value, "what": what, "kind": kind, "source": source}
    if script:
        d["script"] = script
    if url:
        d["url"] = url
    return d


NUMBERS: N = [
    # ------------------------------------------------------------ hurricane wind
    _n("hazards.KD_VB_KT", 26.7, "Inland wind decay: wind a storm never drops below (kt)", "published",
       "Kaplan and DeMaria (1995), J. Applied Meteorology 34:2499-2512"),
    _n("hazards.KD_R", 0.9, "Inland wind decay: wind drop crossing the coast", "published", "Kaplan and DeMaria (1995)"),
    _n("hazards.KD_ALPHA", 0.095, "Inland wind decay rate (per hour over land)", "published", "Kaplan and DeMaria (1995)"),
    _n("hazards.FORWARD_MPH", 13.6, "How fast a hurricane moves inland (median)", "measured",
       "Median of 174 US hurricane landfalls since 1950, " + HURDAT2, "scripts/forward_speed.py"),
    _n("hazards.SLOW_MPH", 6.3, "Slow storm (10th percentile of landfalls)", "measured", "As above", "scripts/forward_speed.py"),
    _n("hazards.FAST_MPH", 28.4, "Fast storm (90th percentile of landfalls)", "measured", "As above", "scripts/forward_speed.py"),
    _n("hazards.MPH_PER_KT", 1.15078, "Miles per hour in a knot", "published", "Definition (1 international nautical mile = 1,852 m)"),
    _n("climate.MPH_PER_KT", 1.15078, "Miles per hour in a knot", "published", "Definition"),
    _n("climate.NM_PER_DEG", 60.0, "Nautical miles per degree of latitude", "published", "Definition of the nautical mile"),
    _n("climate.GUST", 1.22, "3-second gust from 1-minute wind over open water", "published",
       "ASCE 7 Durst curve ratio 1.52 / 1.24 (gust factor table, as used by NHC wind conversions)"),
    _n("climate.LAND", 0.81, "Measured gust over land / the storm model's gust", "measured",
       "NIST/ARA measured wind fields of six storms vs the vortex model", "scripts/climate_check.py"),
    _n("climate.LAND_SD_LOG", 0.17, "Spread of that ratio (log)", "measured", "As above", "scripts/climate_check.py"),
    _n("climate.CATS", [[64, 1], [83, 2], [96, 3], [113, 4], [137, 5]], "Lowest 1-minute wind of each Saffir-Simpson category (kt: category)", "published",
       "NOAA NHC Saffir-Simpson Hurricane Wind Scale", url="https://www.nhc.noaa.gov/aboutsshws.php"),
    _n("climate.WIND_2050", [1.0045, 1.0325, 1.09], "2050 change in storm winds (weak, average, strong storms)", "published",
       "Knutson et al. (2020), BAMS 101, projected intensity change at 2 C, scaled to 2041-2060 as IPCC AR6 WG1 ch.11 does"),
    _n("climate.HURRICANE_WATER_F", 80.0, "Sea temperature warm enough to feed a hurricane (F)", "published", "Gray (1968), 26.5 C"),
    _n("simulate.SIZE[small]", 0.51, "Small storm: radius of strongest wind x this", "measured",
       "10th percentile of 140 US landfalls' best-track radius of maximum wind around their median, " + HURDAT2, "scripts/storm_size.py"),
    _n("simulate.SIZE[average]", 1.0, "Average storm: the usual radius for its strength and latitude", "published",
       "Willoughby and Rahn (2004), Monthly Weather Review 132, radius of maximum wind fit to aircraft data"),
    _n("simulate.SIZE[large]", 2.09, "Large storm: radius of strongest wind x this", "measured",
       "90th percentile of the same 140 landfalls", "scripts/storm_size.py"),
    _n("simulate.INFLOW_DEG", 22.6, "How far surface winds turn in toward the eye (degrees)", "published",
       "Zhang and Uhlhorn (2012), Monthly Weather Review 140: 22.6 +/- 2.2 degrees from 1,600+ dropsondes in 18 hurricanes",
       url="https://doi.org/10.1175/MWR-D-11-00339.1"),
    _n("hazards.INLAND_DESIGN_MPH", 115, "Design wind for homes far inland when ASCE's tool is down", "published", "ASCE 7-10 interior design wind, Risk Category II"),
    _n("hazards.INLAND_DESIGN_MI", 150, "Only this far inland or more is the interior value used (mi)", "setting",
       "ASCE 7-10's Risk Category II map reaches its 115 mph interior value well inside this distance from the Gulf and Atlantic"),
    # ------------------------------------------------------------ storm surge
    _n("hazards.BAND_FT", {"1": [1, 3], "2": [3, 6], "3": [6, 9], "4": [9, 40]}, "Surge map bands (ft above ground)", "published",
       "NOAA NHC Storm Surge Risk Map legend; 'greater than 9 ft' kept within the depth data"),
    _n("hazards.SURGE_INLAND_MI", 66, "Farthest NHC's worst-case surge reaches from the coast (mi)", "measured",
       "Farthest wet cell of the Category 5 maximum-of-maximums map (65.7 mi), NOAA NHC Storm Surge Risk Maps", "scripts/surge_reach.py"),
    _n("climate.SURGE_SHARE", [0.05755, 0.00016, 0.00143], "Simulator surge: share of the Category 1 worst case from the wind blowing in", "measured",
       "Fit at ten NOAA tide gauges, 92 storm-gauge pairs since 2004 (1.44 ft miss with each gauge left out; Helene at Cedar Key 7.5 ft vs 9.3 measured)",
       "scripts/research_surge_big.py"),
    _n("climate.SURGE_A", -0.1216, "'Over the years' surge rule: intercept", "measured", "Fit at NOAA Cedar Key gauge 8727520, storms since 1950", "scripts/climate_check.py"),
    _n("climate.SURGE_B", 0.005, "'Over the years' surge rule: per kt of the strongest wind nearby", "measured", "As above", "scripts/climate_check.py"),
    _n("climate.SURGE_SD_FT", 1.39, "'Over the years' surge rule: typical miss (ft)", "measured", "As above", "scripts/climate_check.py"),
    _n("climate.CAT1_ABOVE_LOWEST_FT", 2.8, "Category 1 worst-case level above the deepest building's depth (ft)", "measured",
       "Fit to Helene's measured water at Cedar Key buildings (eval/climate_check.md)", "scripts/climate_check.py"),
    _n("simulate.COAST_SURGE_MI", 40, "An eye farther inland than this pushes no surge (mi)", "assumption",
       "None of the 92 gauge-storm pairs the surge rule was fit on had a peak with the eye this far inland; past it the rule has no evidence, so it gives none"),
    # ------------------------------------------------------------ damage
    _n("hazards.CAL_FROM_MPH", 100.0, "Survey correction to the wind curves applies fully above this gust", "measured",
       "The surveys' lowest band (80-90 mph) found 0-3% of roofs damaged, below the fitted curve; 23 forms tested", "scripts/research_wind_cal.py"),
    _n("hazards.CAL_ZERO_MPH", 70.0, "Survey correction is gone below this gust", "measured", "As above", "scripts/research_wind_cal.py"),
    _n("hazards.ROOF_GABLE_SHARE", [[1976, 0.691], [2000, 0.562], [9999, 0.469]], "Share of gable roofs by year built", "measured",
       "2,551 houses whose roof shape was recorded, " + WISPD, "scripts/roof_shapes.py"),
    _n("hazards.HIP_ODDS", 0.66, "Odds of roof damage, hip vs gable roof, same wind and era", "measured", "As above (0.54-0.81)", "scripts/roof_shapes.py"),
    _n("hazards.EF_DAMAGE[house]", {"damaged": [97, 81, 116], "severe": [122, 104, 142]}, "Tornado gust for house roof deck lifted / roof structure gone (expected, low, high mph)", "published",
       "Enhanced Fujita scale, DI 2 (one- and two-family homes), DOD 4 and 6; NOAA SPC / Texas Tech (2006)", url="https://www.spc.noaa.gov/efscale/"),
    _n("hazards.EF_DAMAGE[manufactured]", {"damaged": [87, 72, 103], "severe": [105, 87, 123]}, "Tornado wind for manufactured-home damage", "published",
       "Enhanced Fujita scale, DI 3 (single-wide manufactured homes)", url="https://www.spc.noaa.gov/efscale/"),
    _n("hazards.TREE_LEVEL_SHIFT", -0.5, "Fallen-tree odds level in Florida (log odds shift on the Valdosta fit)", "measured",
       "Largest cut (steps of 0.5) that keeps FEMA's verified damage floor in every Idalia gust band (OpenFEMA IHP, DR-4734); "
       "checked against OIR county claims + FEMA uninsured in Idalia, Helene, Ian, Milton: fewer low-wind counties over in each",
       "scripts/research_low_wind_count.py"),
    _n("hazards.TREE_REPAIR_SHARE_FALLBACK", 0.087, "Repair for fallen-tree damage, share of rebuild value", "measured",
       "Mean FEMA-verified repair of 481 Florida homes inspected at 60-80 mph after Idalia that reached the FEMA floor (OpenFEMA IHP, DR-4734); "
       "IHP pays only to make a home safe, so this is low. Read from tree_risk.json", "scripts/research_tree_risk.py"),
    _n("parcels.POST_FIRM_YEAR", 1985, "Homes built from this year count as built to the flood map", "published",
       "NFIP: pre-FIRM = before Dec 31 1974 or the town's first flood map; most towns had one by the mid-1980s (FEMA NFIP Flood Insurance Manual)"),
    _n("parcels.PRE_FIRM_YEAR", 1975, "Homes built before this year are pre-flood-map", "published", "NFIP pre-FIRM date, Dec 31 1974"),
    _n("parcels.LOW_FLOOR_FT", [1.0, 3.0], "First floor of an older home outside flood zones (ft above ground)", "published", "Hazus Flood default first-floor heights, slab to crawlspace"),
    _n("parcels.OLD_COASTAL_FLOOR_FT", [0.4, 6.8], "First floor of a pre-1975 home in an A or V zone (ft)", "measured",
       "Middle half of 2,004 such houses surveyed after Helene and Ian (DesignSafe PRJ-6245, PRJ-5700)", "scripts/first_floors.py"),
    _n("parcels.ABOVE_BFE_FT", [2.0, 5.2], "First floor of a 1985+ home above the base flood elevation (ft)", "measured",
       "Middle half of 35 FEMA elevation certificates in Fort Myers Beach", "scripts/first_floors.py"),
    _n("cost.SLAB_FT", 1.0, "First floor of a home built at grade (ft above ground)", "published", "Hazus Flood default first-floor height for slab foundations"),
    _n("priority.LIVING_MAJOR_FT", 1.5, "Water this deep in a living space makes damage Major (ft)", "published", "FEMA Preliminary Damage Assessment Guide (2021): 18 inches"),
    _n("upkeep.ODDS_DAMAGED", 1.26, "Odds of damage per 'neglect point' seen in street photos", "measured",
       "404 surveyed Cedar Key buildings after Helene, flood zone, floor height and era held fixed (DesignSafe PRJ-6245 + Mapillary photos)", "scripts/vacancy"),
    _n("upkeep.ODDS_SEVERE", 1.30, "Odds of bad damage per neglect point", "measured", "As above", "scripts/vacancy"),
    _n("upkeep.MEAN_POINTS", 1.0, "Average neglect points in that study (unread buildings get this)", "measured", "As above", "scripts/vacancy"),
    _n("upkeep.MAX_POINTS", 4, "Neglect points are capped at this", "measured", "Few study buildings scored above 4", "scripts/vacancy"),
    _n("odds.SPACING_M", 20.0, "Wildfire: buildings closer than this to the next building", "measured",
       "2025 Los Angeles fires: 44% damaged at 20 m or more vs 62% closer (CAL FIRE DINS inspections)", "scripts/research_fire_test.py"),
    _n("strengthen.NEW_CODE_FROM", 2002, "First year of the statewide Florida Building Code", "published", "Florida Building Code, effective March 1 2002"),
    _n("tornadoes.EF_MPH", [[65, 85], [86, 110], [111, 135], [136, 165], [166, 200], [201, 230]], "EF0-EF5 wind ranges (mph)", "published",
       "Enhanced Fujita scale, NOAA SPC", url="https://www.spc.noaa.gov/efscale/"),
    _n("tornadoes.FROM_YEAR", 1995, "First year of tornado history used", "published", "SPC tornado database: path widths are reported as maximum width from 1995 on"),
    # ------------------------------------------------------------ cost
    _n("cost.HAZUS_DS_RATIO", [0.02, 0.10, 0.447, 1.0], "Repair cost by damage state (slight, moderate, extensive, complete); also costs hurricane wind damage (hazards.state_loss), checked on 4 Florida storms' insured dollars (scripts/research_wind_dollars.py)", "published", HAZUS),
    _n("cost.EUR_USD_2010", 1.3257, "Euros to dollars for the 2010 JRC values", "published", "European Central Bank reference rate, 2010 average"),
    _n("simulate.KM_PER_MI", 1.609344, "Kilometers in a mile", "published", "Definition"),
    _n("simulate.MI_PER_DEG", 69.17, "Miles per degree of latitude", "published", "WGS84 mean, about 69.1 mi"),
    _n("tornadoes.MI_PER_DEG", 69.17, "Miles per degree of latitude", "published", "As above"),
    _n("structures.M_PER_DEG_LAT", 111320.0, "Meters per degree of latitude", "published", "WGS84 mean"),
    _n("cost.SQFT_PER_M2", 10.7639, "Square feet in a square meter", "published", "Definition"),
    _n("cost.STORY_M", 3.2, "Meters of building height per story (outside the US, from building heights)", "assumption",
       "A 2.7-3.0 m ceiling plus the floor; only used where no record gives stories, and capped at 4 stories"),
    # ------------------------------------------------------------ earthquakes
    _n("simulate.GROUND_VS30[rock]", 760.0, "Rock: shear-wave speed in the top 30 m (m/s)", "published", "NEHRP site class B/C boundary (ASCE 7-16 ch. 20)"),
    _n("simulate.GROUND_VS30[firm]", 400.0, "Firm soil (m/s)", "published", "Between NEHRP C/D (360) and C (760), rounded"),
    _n("simulate.GROUND_VS30[soft]", 250.0, "Soft soil (m/s)", "published", "Between NEHRP D/E (180) and C/D (360), rounded"),
    _n("simulate.QUAKE_KM_S", 3.5, "Shear-wave speed for the replay's waves (km/s)", "setting", "A typical crustal shear-wave speed; only times the animation"),
    _n("simulate.BSSA14_PGA", None, "Earthquake shaking (peak ground acceleration) coefficients", "published",
       "Boore, Stewart, Seyhan and Atkinson (2014), Earthquake Spectra 30(3), PGA row, as in OpenQuake boore_2014.py"),
    # ------------------------------------------------------------ rain and creeks
    _n("rain.WETNESS[typical]", 1.25, "Typical storm: measured rain / R-CLIPER", "measured",
       "Median of 50 station-storms in 15 Florida storms 2004-2024, NOAA ACIS gauge totals", "scripts/check_rain.py"),
    _n("rain.WETNESS[wet]", 2.3, "Very wet storm (75th percentile)", "measured", "As above", "scripts/check_rain.py"),
    _n("rain.WETNESS[record]", 4.1, "Record storm (95th percentile)", "measured", "As above", "scripts/check_rain.py"),
    _n("rain.A1", -1.10, "R-CLIPER rain constant", "published", "Tuleya, DeMaria and Kuligowski (2007), Weather and Forecasting 22:56-70, Table 2"),
    _n("rain.B1", 3.96, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.A2", -1.60, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.B2", 4.80, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.A3", 64.5, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.B3", -13.0, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.A4", 150.0, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.B4", -16.0, "R-CLIPER rain constant", "published", "As above"),
    _n("rain.CN", {"trees": [51, 68, 79, 84], "lawn": [61, 75, 83, 87], "paved": [89, 92, 94, 95]}, "Runoff curve numbers by soil group A-D", "published",
       "USDA NRCS TR-55 (1986) Table 2-2a"),
    _n("rain.DESIGN_ARI", 5, "Storm drains carry the 5-year rain", "published", "FDOT Drainage Manual (2024) Table 3.1"),
    _n("drainage.MANNING_N", 0.05, "Creek roughness", "published", "Zheng et al. (2018) and NOAA OWP synthetic rating curves (HAND)"),
    _n("drainage.FLOW_M_S", 0.3, "How fast water flows to the creek (m/s)", "published", "USDA NRCS TR-55 shallow concentrated flow, unpaved, ~0.5% slope"),
    _n("drainage.STAGE_FACTOR", 2.0, "Creek rise x this", "measured", "203 storm rises at 31 USGS creek gauges in 8 storms 2017-2024", "scripts/check_drainage.py"),
    _n("drainage.CHANNEL_KM2", 0.5, "A creek starts where this much ground drains (km2)", "setting", "Usual channel start on 30 m lidar for small Florida creeks; the gauge check above used it"),
    _n("drainage.REACH_M", 300.0, "Creeks are rated in stretches this long (m)", "setting", "As in NOAA OWP's HAND rating curves (reach-averaged geometry)"),
    _n("drainage.BASIN_DEG", 0.045, "Ground mapped around a square (degrees, ~5 km)", "setting", "Enough to hold the upstream ground of small creeks; bigger creeks are flagged"),
    _n("rain.WINDOW_M", 400.0, "Rain water gathers from this far around a building (m)", "setting", "A quarter mile, the size of a block in the panel"),
    # ------------------------------------------------------------ settings
    _n("climate.REACH_NM", 250, "Past storms that never came closer than this are skipped (nm)", "setting", "Beyond it no hurricane-force wind reaches the square"),
    _n("climate.SURGE_REACH_NM", 100, "Storms farther than this push no surge here (nm)", "setting", "As above, for surge"),
    _n("climate.SEA_LEVEL_REACH_MI", 200, "Use a tide gauge within this distance (mi)", "setting", "Else the national average rise"),
    _n("climate.SST_REACH_MI", 250, "Sea temperature averaged within this distance (mi)", "setting", "The water a storm crosses on its last day"),
    _n("climate.PERIODS", [10, 30, 50], "Years shown in 'Over the years'", "setting", "A mortgage-length range"),
    _n("tornadoes.REACH_MI", 50.0, "Tornado paths within this distance are dropped at random spots (mi)", "setting", "Enough paths for a steady count; back-test 5.0% predicted vs 5.1% seen"),
    _n("tornadoes.PERIODS", [10, 30, 50], "Years shown for tornadoes", "setting", "As above"),
    _n("odds.GREEN_RADIUS_M", 12.0, "Green around a building measured within this radius (m)", "setting", "About a house lot"),
    _n("odds.GREEN_ZOOM", 18, "Satellite zoom for the green read", "setting", "About half-meter pixels"),
    _n("odds.MIN_MATCH", 15, "Fewest look-alike buildings before a factor is dropped", "setting", "Below 15 a share swings too much"),
    _n("upkeep.RADIUS_M", 35, "Street photo must be within this distance (m)", "setting", "Far enough to see a house across a street"),
    _n("structures.MATCH_M", 15.0, "NSI point this close to an outline is that building (m)", "setting", "About half a house's width"),
    _n("simulate.TORNADO_MPH", 30.0, "Tornado speed in the replay (mph)", "setting", "Only times the animation"),
    _n("river.RIVER_KM2", 2.0, "A river drains at least this much (km2)", "setting", "Checked on 125 USGS high-water marks (Guadalupe 2025) and 3 more rivers", "scripts/research_river_slope.py"),
    _n("river.DOWNHILL_M", 1000.0, "Walk at most this far downhill to find the river (m)", "setting", "As above"),
    _n("river.MILES", 4.0, "Follow the river this far downstream (mi)", "setting", "As above"),
    _n("river.SNAP_M", 100.0, "Look this far from the click for the river (m)", "setting", "As above"),
    _n("timeline.LIT", 3.0, "A lit place in night lights (nW/cm2/sr)", "setting", "Above street-light background in NASA Black Marble"),
    _n("timeline.HALF", 0.5, "Gone dark = under half its light before", "setting", "Totals hide outages because other places brighten"),
    _n("timeline.MIN_LIT", 25, "Too few lit places to measure", "setting", "Night-light pixels are 500 m"),
    _n("timeline.ROUGH_LIT", 250, "Fewer lit places than this: shown as rough", "setting", "A few clouds swing the share"),
    _n("timeline.DIP_MARGIN", 0.08, "Lights barely went out within this share of normal", "setting", "Night-to-night noise in Black Marble"),
    _n("timeline.BACK_SHARE", 0.2, "Back = within this share of the outage", "setting", "80% recovered"),
    _n("timeline.STAY_SHARE", 0.35, "...and still back at the next look", "setting", "Stops one clear night counting as recovery"),
    # ------------------------------------------------------------ storm debris (debris.py)
    _n("displaced.POWER", 1.6, "Homes people can't live in: power of the repair share in F(x) = 2x^a / (1 + x^b), houses", "published",
       "Hazus uninhabitable-unit function as fit by Shakya, Bhowmik, Pang et al. (Clemson), eq. 5; checked on four Florida hurricanes "
       "against FEMA-inspected unlivable owners' homes", "scripts/research_uninhabitable.py", url=DISPLACED_URL),
    _n("displaced.POWER_DEN", 2.6, "Homes people can't live in: power in the denominator, houses", "published",
       "Same paper, eq. 5", url=DISPLACED_URL),
    _n("displaced.MULTI_POWER", 1.3, "Homes people can't live in: power of the repair share, apartments", "published",
       "Same paper, eq. 5", url=DISPLACED_URL),
    _n("displaced.MULTI_POWER_DEN", 2.2, "Homes people can't live in: power in the denominator, apartments", "published",
       "Same paper, eq. 5", url=DISPLACED_URL),
    _n("debris.CY_PER_HOUSEHOLD", {1: 2, 2: 8, 3: 26, 4: 50, 5: 80}, "Debris per household by hurricane category (cubic yards)", "published",
       USACE_DEBRIS, url=USACE_URL),
    _n("debris.VEGETATION", {"light": 1.1, "medium": 1.3, "heavy": 1.5}, "Debris multiplier for tree cover", "published", USACE_DEBRIS, url=USACE_URL),
    _n("debris.COMMERCIAL", {"light": 1.0, "medium": 1.2, "heavy": 1.3}, "Debris multiplier for businesses, schools and apartments", "published",
       USACE_DEBRIS, url=USACE_URL),
    _n("debris.RAIN", {"dry": 1.0, "wet": 1.3}, "Debris multiplier for a wet storm", "published", USACE_DEBRIS, url=USACE_URL),
    _n("debris.ACCURACY", 0.30, "The Corps' own stated accuracy of its debris model (+/-)", "published", USACE_DEBRIS, url=USACE_URL),
    _n("debris.CHECKED", [0.29, 3.33], "Debris reported after Michael 2018, Ian 2022 and Irma 2017, as a multiple of Landfall's number (the range shown)",
       "measured", "FEMA Bay County fact sheet and county officials (Michael); Lee County Solid Waste releases (Ian, Irma); "
       "households from Census ACS 5-year B11001; storm winds from " + HURDAT2 + "; Ian missed the reported range", "scripts/check_debris.py"),
    _n("debris.TREE_THIRDS", [100 / 3, 200 / 3], "Tree cover (% of ground under crowns) splitting light / medium / heavy", "assumption",
       "The Corps describes the classes in words only (light: more ground than trees; medium: an even mix; heavy: trees hide the ground), "
       "so thirds are the plainest reading; one class step changes the debris by about 15%"),
    _n("debris.NON_HOME_SHARE", [0.10, 0.25], "Share of buildings that aren't homes splitting light / medium / heavy business", "assumption",
       "The Corps gives the classes in words only (any shops, schools, apartments or light industry raise it); one class step changes "
       "the debris by 8 to 20%, well inside the checked range"),
    _n("debris.UNITS", {"RES1": 1, "RES2": 1, "RES3A": 2, "RES3B": 3.5, "RES3C": 7, "RES3D": 14.5, "RES3E": 34.5, "RES3F": 60},
       "Households per building by use code (middle of each class's unit range; 50+ counted as 60)", "published",
       "FEMA Hazus Inventory Technical Manual occupancy classes RES1-RES3F (unit ranges); the Florida tax roll's unit count is used where it has one"),
    _n("debris.GUST", 1.22, "3-second gust from 1-minute wind", "published", "As climate.GUST: ASCE 7 Durst curve ratio 1.52 / 1.24"),
    _n("debris.MPH_PER_KT", 1.15078, "Miles per hour in a knot", "published", "Definition"),
    _n("debris.CAT_KT", [[64, 1], [83, 2], [96, 3], [113, 4], [137, 5]], "Saffir-Simpson category floors (1-minute wind, kt)", "published",
       "NOAA National Hurricane Center, Saffir-Simpson Hurricane Wind Scale"),
]

# "As above" means the entry before's source: spelled out, so each entry stands alone on the page
for _i, _e in enumerate(NUMBERS):
    if _e["source"] == "As above" or _e["source"].startswith("As above "):
        _e["source"] = NUMBERS[_i - 1]["source"] + _e["source"][len("As above"):]

# Fitted tables in landfall/history: what they hold, where from, which script makes them
TABLES: N = [
    {"file": "calibration.json", "what": "Wind and water odds corrected to field surveys", "kind": "measured",
     "source": "7 surveyed places, 7,431 buildings (DesignSafe PRJ-6245, PRJ-5700, PRJ-4186)", "script": "scripts/research_eval.py"},
    {"file": "hazus_wind.json", "what": "Hazus hurricane damage curves", "kind": "published", "source": HAZUS, "script": "scripts/build_hazards.py"},
    {"file": "hazus_quake.json", "what": "Hazus earthquake damage curves", "kind": "published", "source": HAZUS, "script": "scripts/build_hazards.py"},
    {"file": "flood_floors.json", "what": "First floors and water damage by water above the floor", "kind": "measured",
     "source": "Helene survey (DesignSafe PRJ-6245) + Hazus FIA curves", "script": "scripts/build_hazards.py"},
    {"file": "water_cal.json", "what": "Water repair dollars corrected to flood insurance claims", "kind": "measured",
     "source": "9,044 Florida NFIP claims (OpenFEMA NfipClaims v3), Helene and Ian held out", "script": "scripts/build_water_cal.py"},
    {"file": "roof_cover.json", "what": "Roof cover odds", "kind": "measured", "source": "2,804 houses, " + WISPD, "script": "scripts/roof_cover.py"},
    {"file": "power.json", "what": "Homes losing power and how long, by gust", "kind": "measured",
     "source": "Oak Ridge National Laboratory EAGLE-I county outages, 11 Florida hurricanes 2016-2024 (rough: 5 of 11 storms within half to twice)",
     "script": "scripts/research_power.py"},
    {"file": "tree_risk.json", "what": "Fallen-tree risk and repair", "kind": "measured",
     "source": "Lowndes County GA damage assessments after Idalia + USFS/NLCD tree canopy; FEMA IHP repairs", "script": "scripts/research_tree_risk.py"},
    {"file": "housing_age.json", "what": "When homes were built, by state", "kind": "published", "source": "US Census ACS 2019-2023, table B25034", "script": "scripts/build_housing_age.py"},
    {"file": "hurricane_tracks.json", "what": "Past hurricanes", "kind": "published", "source": HURDAT2, "script": "scripts/build_tracks.py"},
    {"file": "surge", "what": "Worst-case storm surge depth by category", "kind": "published", "source": "NOAA NHC Storm Surge Risk Maps (SLOSH MOM)", "script": "scripts/build_surge.py"},
    {"file": "sea_level_2050.json", "what": "2050 sea level at tide gauges", "kind": "published", "source": "2022 Interagency Sea Level Rise Technical Report, Intermediate", "script": "scripts/build_sea_level.py"},
    {"file": "sst.json", "what": "Sea temperature, past and 2050", "kind": "published", "source": "NOAA ERSST v5; 41 CMIP6 models SSP2-4.5", "script": "scripts/build_sst.py"},
    {"file": "tornado_wind.json", "what": "Share of a tornado path at each EF level", "kind": "measured", "source": "NWS damage survey maps of 876 tornadoes", "script": "scripts/build_tornado_wind.py"},
    {"file": "tornadoes.npz", "what": "Past tornado paths", "kind": "published", "source": "NOAA SPC tornado database, 1995 on", "script": "scripts/build_tornadoes.py"},
    {"file": "coast.json", "what": "Gulf and Atlantic coastline", "kind": "published", "source": "Natural Earth 1:10m coastline", "script": "scripts/build_surge.py"},
    {"file": "evidence.json", "what": "The Proof tab: found vs expected on surveyed houses", "kind": "measured", "source": "As calibration.json, each place left out", "script": "scripts/build_evidence.py"},
    {"file": "helene_replay.json", "what": "Helene at Cedar Key replay", "kind": "published", "source": "NOAA CO-OPS gauge 8727520, HURDAT2, DesignSafe PRJ-6245", "script": "scripts/build_helene_replay.py"},
    {"file": "upkeep_cedar_key.json", "what": "Street-photo upkeep reads at Cedar Key", "kind": "measured", "source": "Mapillary photos of Aug 29 2023, read by AI", "script": "scripts/vacancy"},
]


# Numbers in the estimate modules that are not claims about the world (tests/test_numbers.py needs a
# reason for each): map layer ids, legend colors, how many to show, cache sizes, version tags, and
# values worked out from numbers already listed above.
OTHER = {
    "hazards.SCENARIOS": "menu of example strengths (Saffir-Simpson, EF, MMI midpoints), from the scales above",
    "hazards.SURGE_LAYERS": "map layer ids on NHC's service", "hazards.SURGE_COLORS": "the NHC map's legend colors",
    "hazards.SURGE_BANDS": "legend words for BAND_FT", "hazards.WATER_REPAIR_CHECK": "result of scripts/water_cost_check.py, shown as is",
    "hazards.WHAT_IF": "switch labels; their numbers are HIP_ODDS, roof_cover.json and Hazus", "climate.THRESHOLDS": "1-minute 74 and 111 mph (Saffir-Simpson) x GUST",
    "cost._EDGES": "between HAZUS_DS_RATIO steps", "cost.CATEGORY_SHARE": "from _EDGES", "simulate.MAX_SQUARES": "how many squares one run takes",
    "simulate.MAX_POINTS": "how many path points one can draw", "simulate.MMI_WORDS": "USGS words for each shaking level",
    "simulate.DEM_CELL_M": "3D ground grid size", "simulate.DEM_MAX": "3D ground grid size cap", "simulate.CELL_DEG": "map chunk for structure lookups",
    "simulate.STORY_STEPS": "moments shown for one building", "simulate.NEAR_M": "tap distance to a building", "simulate.NEAR_BOX": "tap search box",
    "drainage.NB": "the 8 neighbors of a grid cell", "drainage.DISK_MAX": "cache size", "drainage.SNAP_DEG": "nearby squares share one map",
    "trees.NEWEST_YEAR": "newest year of the tree canopy map", "flood.NAVD88": "datum id on the USGS service",
    "occupancy.DISTRICTS": "Florida license districts to download", "occupancy.MAX_AGE_S": "cache age", "occupancy.RESIDENTIAL": "Florida DOR land-use codes",
    "timeline.LIGHTS_START": "first month of NASA Black Marble", "timeline.METRIC_V": "cache version", "timeline.AFTER_DAYS": "which nights to look at after a disaster",
    "survey.SURVEYS": "survey area outlines", "survey.CELL": "map grid for the survey dots", "strengthen.BLOCKS": "how many blocks to list",
    "strengthen.RETROFITS": "switch labels; numbers as WHAT_IF", "upkeep.MAX_READS": "photo reads per request", "river.UPSTREAM": "method choice",
}


def as_list() -> dict:
    """For /api/numbers: the numbers grouped by kind, with counts."""
    counts = {k: sum(1 for n in NUMBERS if n["kind"] == k) for k in KINDS}
    return {"kinds": KINDS, "counts": counts, "numbers": NUMBERS, "tables": TABLES,
            "full_list": "eval/data_sources.md"}
