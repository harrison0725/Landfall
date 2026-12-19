# Homes damaged at low winds, against each county's claims (Dec 18 2026)

Made by `scripts/research_low_wind_count.py`. Ceiling per county: Florida OIR residential claims (county claims x the
storm's residential share; `oir_county_claims.csv`) plus FEMA-verified uninsured homes with a repair. Homes: the NSI
sample of `research_wind_dollars.py`, scaled to Census ACS B25024 by county; gusts from Landfall's storm model.

The fallen-tree odds were fit on Valdosta's rated homes, counting only homes near a rated one, so their level runs high.
Landfall now shifts their log odds by **-0.5** (odds x 0.61): the largest cut that keeps FEMA's
verified damage floor in Idalia's 70-80 mph block groups (`tree_risk.json`). The claims alone would pick
**-1.5** (no low-wind county, median gust under 75 mph, over its ceiling in Idalia and Milton), but that
drops Idalia's 70-80 mph homes under FEMA's floor. Bar: fewer low-wind counties over the ceiling in every storm
that had any. Passes: **yes**.

| Storm | Claims fit | Low-wind counties over, before | After | Homes damaged at 50-70 mph, before | After |
|---|---|---|---|---|---|
| Idalia 2023 | train | 2 of 17 (2 from trees) | 1 of 17 (1 from trees) | 3,931 | 2,412 |
| Helene 2024 | test | 10 of 15 (8 from trees) | 9 of 15 (7 from trees) | 68,808 | 42,091 |
| Ian 2022 | test | 6 of 14 (6 from trees) | 3 of 14 (3 from trees) | 69,005 | 42,199 |
| Milton 2024 | train | 0 of 16 (0 from trees) | 0 of 16 (0 from trees) | 27,918 | 17,085 |

Low-wind counties still over at this cut (landfall count vs ceiling; "wind alone" means over even without trees):

- Idalia 2023: Alachua (55 mph), 649 vs 256 (trees)
- Helene 2024: Duval (67 mph), 3,412 vs 2,789 (trees)
- Helene 2024: Lee (55 mph), 2,356 vs 1,804 (trees)
- Helene 2024: Hernando (72 mph), 1,738 vs 1,084 (trees)
- Helene 2024: Citrus (72 mph), 1,279 vs 985 (trees)
- Helene 2024: Orange (61 mph), 3,907 vs 637 (trees)
- Helene 2024: Leon (68 mph), 2,750 vs 711 (wind alone)
- Helene 2024: Clay (69 mph), 845 vs 594 (trees)
- Helene 2024: Marion (70 mph), 2,114 vs 484 (trees)
- Helene 2024: All Other Counties (53 mph), 27,013 vs 6,886 (wind alone)
- Ian 2022: Miami-Dade (65 mph), 5,809 vs 5,215 (trees)
- Ian 2022: Palm Beach (66 mph), 4,513 vs 4,104 (trees)
- Ian 2022: Pinellas (69 mph), 4,709 vs 3,987 (trees)
