# Wind repair dollars against what Florida storms really cost (Dec 18 2026)

Made by `scripts/research_wind_dollars.py --forms`. 263,047 Florida houses and mobile homes sampled from the
National Structure Inventory (scaled to each county's houses and mobile homes, Census ACS B25024); gusts from Landfall's storm model on the HURDAT2 track.

Real dollars, as a bracket: the low end is Florida OIR's insured residential property losses (Helene, Milton: as
reported by line; Idalia, Ian: all lines x the residential share of claims) plus FEMA's verified repairs for
uninsured owners. The high end adds a 2% hurricane deductible per residential claim and grosses up for homes with
no homeowners insurance, counting only mortgaged homes (57%, Census ACS B25081) as surely insured.

| Storm | Homes with 50+ mph gusts | Landfall damaged | Real | This morning (x low) | After PR 164 | Now, with Florida tree level | Hazus alone |
|---|---|---|---|---|---|---|---|
| Idalia 2023 | 492,911 | 6,368 | $229M to $692M | $350M (1.53x) | $217M (0.95x) | $187M (0.82x) | $42M (0.18x) |
| Helene 2024 | 5,037,730 | 81,823 | $615M to $1.89B | $5.31B (8.64x) | $4.00B (6.50x) | $3.16B (5.14x) | $839M (1.36x) |
| Ian 2022 | 5,544,402 | 418,263 | $16.10B to $46.94B | $52.32B (3.25x) | $29.40B (1.83x) | $28.42B (1.77x) | $40.13B (2.49x) |
| Milton 2024 | 4,092,648 | 168,729 | $4.19B to $11.28B | $21.90B (5.23x) | $13.53B (3.23x) | $12.99B (3.10x) | $3.44B (0.82x) |

"This morning": each damaged home carried Hazus's whole repair cost at the gust where Hazus gives the same chance of
damage (about 39% of its rebuild cost), with the tree odds as fit on Valdosta. "After PR 164": costed by damage state,
damaged but not badly at Hazus's 10% of rebuild cost, badly damaged at 44.7% (cost.HAZUS_DS_RATIO). "Now": that, with
the tree odds at their Florida level (hazards.TREE_LEVEL_SHIFT, scripts/research_low_wind_count.py).
The forms were compared on these same four storms, and none has a fitted number.

What is left over is mostly high-wind counties where even the wind-only count tops the claims (eval/research/low_wind_count.md):
Helene in Taylor, Suwannee and Hamilton, Milton in Manatee, Sarasota and Charlotte, Ian in Highlands and DeSoto.
