# Power outages after Florida hurricanes, fit and checked (Dec 19 2026)

Made by `scripts/research_power.py`. Real: Oak Ridge EAGLE-I customers out per county every 15 minutes. Wind: the
county's median home gust from Landfall's storm model.

Fit (all 11 storms): share out = 1 / (1 + exp(-(-5.065 + 0.0663 x gust))); hours out = exp(2.087 + 0.0225 x gust).

Each storm left out of the fit in turn. Bar: statewide peak customers out within half to twice the real one in 9 of 11. Passes: **no** (5 of 11).

| Held out | Real peak out | Predicted | Ratio | Hours out, real (median county) | Predicted |
|---|---|---|---|---|---|
| Hermine 2016 | 326,352 | 664,841 | 2.04 | 23.0 | 25.0 |
| Matthew 2016 | 1,341,380 | 1,693,848 | 1.26 | 25.6 | 28.9 |
| Irma 2017 | 6,489,333 | 2,383,889 | 0.37 | 72.4 | 16.4 |
| Michael 2018 | 455,352 | 1,494,414 | 3.28 | 71.4 | 54.3 |
| Sally 2020 | 396,120 | 664,994 | 1.68 | 5.3 | 22.2 |
| Ian 2022 | 3,039,379 | 4,539,060 | 1.49 | 31.5 | 36.2 |
| Nicole 2022 | 489,287 | 1,889,491 | 3.86 | 8.9 | 29.2 |
| Idalia 2023 | 408,418 | 1,056,962 | 2.59 | 16.5 | 25.3 |
| Debby 2024 | 441,403 | 1,384,533 | 3.14 | 19.2 | 26.9 |
| Helene 2024 | 4,183,974 | 2,209,347 | 0.53 | 22.0 | 38.1 |
| Milton 2024 | 3,645,389 | 3,050,047 | 0.84 | 36.2 | 31.8 |

| Gust | Counties | Share out, real | Fit | Hours out, real | Fit |
|---|---|---|---|---|---|
| 0-40 mph | 279 | 2% | 4% | 4.9 | 15.5 |
| 40-50 mph | 163 | 8% | 12% | 13.7 | 21.7 |
| 50-60 mph | 137 | 24% | 18% | 21.2 | 26.5 |
| 60-70 mph | 78 | 34% | 32% | 28.5 | 33.9 |
| 70-90 mph | 48 | 55% | 54% | 51.6 | 44.9 |
| 90-200 mph | 32 | 78% | 90% | 97.0 | 90.2 |
