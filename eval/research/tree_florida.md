# Refitting the fallen-tree odds on Florida claims (Dec 18 2026)

Made by `scripts/research_tree_florida.py`. Real homes damaged per county: OIR residential claims paid plus
FEMA-verified uninsured homes. Landfall: NSI sample with each home's 2022 tree cover, Landfall's gusts. Fit: tree
odds level and tree-cover slope over counties with median gust 45-80 mph; each storm held out in turn.
Bar: smaller held-out miss than the shipped odds in every storm. Passes: **no**.

| Held out | Counties | Fit level | Fit cover slope | Miss, shipped | Miss, fitted | Miss, no trees |
|---|---|---|---|---|---|---|
| Idalia 2023 | 10 | +0.5 | -1.0 | x2.9 | x2.7 | x216 |
| Helene 2024 | 14 | +0.75 | 1.0 | x2.2 | x4.9 | x137 |
| Ian 2022 | 13 | +0.5 | -0.5 | x1.9 | x2.5 | x1600 |
| Milton 2024 | 14 | +0.25 | -1.0 | x2.9 | x2.1 | x1845 |

Miss = median factor between Landfall's count and the real one over the held-out storm's counties.

Landfall / real, shipped odds, counties in the band:

- Idalia 2023: Hillsborough 45 mph 0.05, Duval 47 mph 0.04, Pinellas 49 mph 0.20, Pasco 49 mph 0.60, Citrus 50 mph 0.57, Hernando 51 mph 1.25, Alachua 55 mph 4.51, Columbia 64 mph 0.62, Suwannee 73 mph 0.53, Madison 74 mph 0.14
- Helene 2024: Lee 55 mph 1.65, Charlotte 58 mph 0.38, Sarasota 60 mph 0.53, Orange 61 mph 10.86, Hillsborough 65 mph 0.73, Manatee 66 mph 0.47, Duval 67 mph 1.97, Leon 68 mph 6.38, Pasco 69 mph 0.94, Clay 69 mph 3.18, Marion 70 mph 7.47, Pinellas 71 mph 0.22, Hernando 72 mph 2.20, Citrus 72 mph 2.15
- Ian 2022: Volusia 57 mph 0.07, Orange 59 mph 0.17, Seminole 59 mph 0.23, Lake 59 mph 0.49, Osceola 62 mph 0.18, Broward 65 mph 1.29, Miami-Dade 65 mph 1.66, Palm Beach 66 mph 1.52, St. Lucie 66 mph 0.75, Brevard 67 mph 0.73, Polk 68 mph 0.33, Pinellas 69 mph 1.92, Hillsborough 74 mph 0.67
- Milton 2024: Volusia 50 mph 0.04, Palm Beach 50 mph 0.30, Sumter 51 mph 0.14, Hernando 52 mph 0.15, Lake 57 mph 0.11, Seminole 57 mph 0.56, St. Lucie 62 mph 0.25, Pasco 65 mph 0.23, Orange 66 mph 0.47, Lee 69 mph 0.97, Brevard 69 mph 0.82, Pinellas 72 mph 0.74, Osceola 73 mph 0.40, Indian River 74 mph 0.50

What it means: the same gust gives very different claims from storm to storm. Orange County at about 60 mph:
Helene about 300 homes paid, Ian about 16,000 (Landfall: 3,300 and 2,800). Ian crawled across the state with a day of
rain, Milton spun up tornadoes, and Pinellas claims follow the surge; county claims mix all of these with wind and
trees. Fit on three storms, the odds come out higher than now (level +0.25 to +0.75) with no clear tree-cover slope,
and do worse than the shipped odds on Helene and Ian. So the tree odds stay as they are: Florida's county claims
can't separate fallen trees from rain, tornadoes and surge. Telling them apart needs house-level records (FEMA
inspections with a cause, or claims by cause), which are not public.
