# Disaster timeline: lights-back check

How long until the lights came back (NASA Black Marble night lights, `landfall/timeline.py`) compared
with what utilities reported. Measured Dec 4, 2026.

| Disaster | Lights say | Worst night: share of lit places dark (ordinary night) | Reported |
|---|---|---|---|
| Hurricane Maria, Puerto Rico, Sep 2017 | about 8 months (looks at 6 and 8 months) | 76% (5%) | 75% of customers in Feb 2018, 90% late March (about 6 months), 97% in April (ABC News, US Army Corps of Engineers) |
| Hurricane Fiona, Puerto Rico, Sep 2022 | about 3 weeks | 82% (5%) | island-wide blackout; most customers back within 2-3 weeks |
| Hurricane Ian, Florida, Sep 2022 | about 10 days | 35% (8%) | most of the 2.6 million outages restored within about 10 days; hardest-hit Lee County longer |
| Hurricane Helene, Florida red zone, Sep 2024 | about 4 days | 42% (9%) | Florida's Big Bend restored within days (western North Carolina, outside GDACS's red zone, took weeks) |
| Earthquake M7.8, Turkey, Feb 2023 | about 2 weeks | 26% (10%) | the area of severe shaking (VIII+) only; the sum of all light hardly dipped because other places got brighter, which is why we count dark places instead |

Reported times for Fiona, Ian and Helene are approximate, from utility updates in the news; Maria's are from the sources named.

What it shows: the long outage (Maria) and the short ones (Ian, Helene) come out in the right order
and close to the reported times. Short times are rough to within a few days because of clouds.

## All red alerts since 2012

`scripts/build_recovery.py` measured 353 country-disaster pairs (red-alert cyclones, earthquakes and
floods since 2012): 158 back, 18 barely dimmed, 21 still below normal at the last look, 156 too few
lights to measure (few people, mostly sea, or the hardest-hit zone is outside the country). Anything
else is measured when someone asks (about half a minute) and cached.

## Limits

- Lights come back with power and people. Rebuilding takes longer, and a destroyed street that stays
  dark can sit beside new lights.
- Fewer than 250 lit places: marked rough. Most "still below normal after 2 years" results are rough
  ones (for example Typhoon Haiyan's red zone has 106 lit places).
- Before March 2012 there are no Black Marble nights, so Katrina, Sandy or Tohoku can't be measured.
- The hardest-hit zone is GDACS's forecast-based wind zone, not a survey.
