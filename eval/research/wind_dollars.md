# Wind repair dollars against what Florida storms really cost (Dec 18 2026)

Made by `scripts/research_wind_dollars.py --forms`. 263,047 Florida houses and mobile homes sampled from the
National Structure Inventory (each stands for 25); gusts from Landfall's storm model on the HURDAT2 track.

Real dollars, as a bracket: the low end is Florida OIR's insured residential property losses (Helene, Milton: as
reported by line; Idalia, Ian: all lines x the residential share of claims) plus FEMA's verified repairs for
uninsured owners. The high end adds a 2% hurricane deductible per residential claim and grosses up for homes with
no homeowners insurance, counting only mortgaged homes (57%, Census ACS B25081) as surely insured.

| Storm | Homes with 50+ mph gusts | Landfall damaged | Real | Before Dec 18 (x low) | Landfall now | Hazus alone | Damage states, Hazus's severe cost |
|---|---|---|---|---|---|---|---|
| Idalia 2023 | 473,800 | 7,395 | $229M to $689M | $335M (1.46x) | $193M (0.84x) | $40M (0.17x) | $199M (0.87x) |
| Helene 2024 | 5,076,900 | 111,439 | $615M to $1.85B | $4.78B (7.77x) | $3.64B (5.92x) | $737M (1.20x) | $3.79B (6.17x) |
| Ian 2022 | 5,325,475 | 531,163 | $16.10B to $46.43B | $55.02B (3.42x) | $35.09B (2.18x) | $36.37B (2.26x) | $45.00B (2.79x) |
| Milton 2024 | 4,118,450 | 174,167 | $4.19B to $11.15B | $15.83B (3.78x) | $10.20B (2.44x) | $2.35B (0.56x) | $10.27B (2.45x) |

"Landfall now" costs each home by damage state: damaged but not badly at Hazus's 10% of rebuild cost, badly
damaged at 44.7% (cost.HAZUS_DS_RATIO), with the same fallen-tree repairs. Before Dec 18 each damaged home carried
Hazus's whole repair cost at the gust where Hazus gives the same chance of damage, about 39% of its rebuild cost.
The forms were compared on these same four storms, and none has a fitted number.

Helene stays high: Landfall counts about 69,000 homes damaged at 50-70 mph gusts across the peninsula, and the real
claims don't support that many; the damage count there (fallen trees, the storm model's gusts) is the next thing to check.
