# Homes people can't live in, checked on four Florida storms (Dec 18 2026)

Made by `scripts/research_uninhabitable.py`. Rule: `landfall/displaced.py` (Hazus uninhabitable-unit function for single-family homes, as fit by Shakya, Bhowmik, Pang et al., Clemson University (NSF Public Access Repository, par.nsf.gov/servlets/purl/10648061), eq. 5).
Landfall: wind repairs only (no surge or rain), the NSI sample scaled to Census counts, Landfall's gusts.
Floor: homeowners FEMA inspected and found unlivable (rental help or destroyed), no flood damage. Ceiling: homes
damaged (OIR residential claims paid + FEMA-verified uninsured). Bar: floor <= Landfall <= ceiling. Passes: **no**.

| Storm | FEMA floor | Landfall | Ceiling | Inside |
|---|---|---|---|---|
| Idalia 2023 | 2,064 | 176 | 14,197 | no |
| Helene 2024 | 1,186 | 2,696 | 50,518 | yes |
| Ian 2022 | 9,610 | 46,669 | 424,456 | yes |
| Milton 2024 | 3,178 | 9,025 | 202,760 | yes |

Counties with the most FEMA-found unlivable homes (FEMA / Landfall):

- Idalia 2023: Taylor 444 / 48, Suwannee 358 / 72, Madison 300 / 4, Hamilton 195 / 7, Dixie 188 / 20, Columbia 120 / 4, Lafayette 89 / 16, Pinellas 65 / 0
- Helene 2024: Taylor 121 / 658, Hillsborough 100 / 23, Suwannee 97 / 481, Madison 89 / 76, Pinellas 81 / 29, Columbia 78 / 105, Duval 66 / 18, Alachua 63 / 139
- Ian 2022: Lee 2,261 / 27,904, Charlotte 1,955 / 7,785, Sarasota 1,483 / 3,025, Polk 632 / 128, Volusia 492 / 4, Orange 478 / 9, DeSoto 377 / 1,045, Hillsborough 336 / 54
- Milton 2024: Hillsborough 471 / 605, Pinellas 471 / 1,475, Manatee 318 / 4,457, Polk 223 / 441, Sarasota 221 / 1,060, Pasco 205 / 11, St. Lucie 148 / 4, Volusia 131 / 1
