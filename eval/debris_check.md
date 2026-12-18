# Storm debris: the Corps model as Landfall runs it, against reported debris

Made by `scripts/check_debris.py` (Dec 18 2026). The model is `landfall/debris.py`.
Bar, set before running: Landfall's band (Corps' +/-30%, light to heavy business, dry to wet) overlaps what was reported.

| Storm | County | Households | Storm's top wind as a gust where it passed (mph, median) | Tree cover | Landfall, cubic yards (band) | Reported | Overlaps |
|---|---|---|---|---|---|---|---|
| Michael 2018 | Bay County | 70,199 | 197 (max 197) | 21% (light) | 5.1M (3.6-11.2M) | countywide: FEMA 'more than 10 million'; county officials 15 to nearly 17 million | yes |
| Ian 2022 | Lee County | 311,348 | 175 (max 183) | 18% (light) | 17.1M (12.0-37.6M) | 5 million collected in unincorporated areas by Dec 19 2022; about 10 million estimated countywide | no |
| Irma 2017 | Lee County | 264,325 | 119 (max 126) | 17% (light) | 2.1M (1.5-4.7M) | 1,749,948 collected in unincorporated areas only (a floor for the county) | yes |

Sources for the reported totals: FEMA "Recovery at a Glance - Bay County" fact sheet (2021) and county
officials as quoted by Government Technology (2019); Lee County Solid Waste news releases (Oct 24, Nov 4,
Dec 5 2022) and its Pine Island debris page (Dec 19 2022), WGCU (Dec 22 2022). Reported totals count
different things (right of ways, unincorporated areas, county estimates), so the check is an overlap,
not a match. Passes: no.

What was reported came to 0.29 to 3.33 times Landfall's middle number
across the three storms. The panel shows that spread as the honest range (`debris.CHECKED`), not the Corps' +/-30%.
