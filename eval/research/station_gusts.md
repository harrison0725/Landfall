# Landfall's storm gusts against measured gusts at Florida weather stations (Dec 18 2026)

Made by `scripts/research_station_gusts.py`. Measured: peak gust at Florida ASOS airport stations (FAA/NWS, archived
by the Iowa Environmental Mesonet), only stations that kept reporting from 3 hours before to 3 hours after the
storm's closest pass (241 of 383 storm-station pairs). Landfall: `climate.pass_by` at the station.

| Storm | Stations | Measured / Landfall (median) | Landfall minus measured (median) | Mean miss |
|---|---|---|---|---|
| Helene 2024 | 63 | 0.98 | +1.3 mph | 8.0 mph |
| Ian 2022 | 58 | 0.883 | +5.9 mph | 11.0 mph |
| Idalia 2023 | 68 | 1.178 | -7.4 mph | 9.9 mph |
| Milton 2024 | 52 | 1.151 | -7.7 mph | 10.8 mph |

| Landfall gust | Stations | Landfall (median) | Measured (median) | Ratio |
|---|---|---|---|---|
| 0-40 mph | 51 | 32.0 | 42.6 | 1.3 |
| 40-50 mph | 75 | 45.0 | 47.2 | 1.07 |
| 50-60 mph | 31 | 54.0 | 52.9 | 0.952 |
| 60-70 mph | 54 | 65.0 | 59.8 | 0.931 |
| 70-90 mph | 25 | 73.0 | 69.0 | 0.918 |
| 90- mph | 5 | 98.0 | 99.0 | 1.01 |

One scale on all gusts, fit on three storms and tested on the fourth (stations at 50+ mph); bar: smaller mean
miss in every held-out storm. Passes: **no**.

| Held out | Stations | Scale | Mean miss now | Scaled |
|---|---|---|---|---|
| Helene 2024 | 48 | 0.952 | 8.5 mph | 7.9 mph |
| Ian 2022 | 41 | 0.98 | 12.0 mph | 11.4 mph |
| Idalia 2023 | 5 | 0.943 | 8.2 mph | 7.9 mph |
| Milton 2024 | 21 | 0.893 | 11.0 mph | 14.6 mph |

Helene, counties Landfall puts over their insurance claims (`low_wind_count.md`), measured vs Landfall:

- Duval: CRG 69 vs 65, HEG 70 vs 68, JAX 72 vs 66, NRB 71 vs 63, VQQ 51 vs 70
- Lee: RSW 62 vs 54
- Orange: MCO 67 vs 59, ORL 63 vs 60, SFB 60 vs 60
- Leon: TLH 67 vs 70
- Citrus: CGC 52 vs 75, INF 48 vs 71
- Marion: OCF 46 vs 72
- Columbia: LCQ 69 vs 84
- Taylor: FPY 99 vs 98

What it means: at 50-90 mph, where damage starts, Landfall's gusts run about 5-8% above the stations on average,
but each storm swings 10-18% on its own (Ian high, Idalia and Milton low), and one scale for all storms makes
Milton worse, so Landfall's winds are not changed. In the Helene counties over their claims, the winds are right or
low in Duval, Lee, Orange, Leon and Taylor: those come from the damage odds (mostly fallen trees), not the winds.
Citrus and Marion (inland from the Nature Coast) and Columbia read 15-26 mph too high: a local miss there. ASOS reports 5-second
gusts, about 2% under the 3-second gusts of the NIST/ARA maps Landfall was scaled to.
