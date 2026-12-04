# Were neglected or likely-vacant houses hit harder by Helene? (Cedar Key, first check)

Dec 4, 2026. Scripts: `scripts/vacancy/` (run 1 to 5 in order, each takes a scratch folder as its first argument).
Results per building: `eval/field/cedar_key_condition_2023.csv`.

## What was done

1. **Tax roll (free, 2026 roll):** for the 771 surveyed buildings (PRJ-6245), the Florida statewide cadastral
   gives homestead exemption (`JV_HMSTD` > 0 means the owner says it's their main home) and the owner's mailing
   city and state. Owner names are not kept.
2. **Street photos from before the storm:** Mapillary has 360° panoramas of Cedar Key taken on **Aug 29, 2023**
   (Sitetour), 13 months before Helene. 496 of 771 buildings have one within 35 m. Each view toward the building is
   cut from the full-size panorama (12,288 px wide; the 2,048 px thumbnail is too blurry for peeling paint or rust).
3. **AI condition read:** Muse Spark Open rates six signs 0-3 (overgrowth, boarded or broken openings, roof wear,
   wall wear, sagging structure, yard debris), lists signs of use, and gives condition (good/fair/poor/derelict)
   and looks-vacant (yes/maybe/no). 416 buildings had a clear view and a survey damage state.
4. Compared with the survey's overall damage state (DS2+ = damaged, DS4+ = badly damaged).

## Results

| AI condition before the storm | buildings | damaged (DS2+) | badly damaged (DS4+) |
| --- | ---: | ---: | ---: |
| good | 276 | 23% | 8% |
| fair | 89 | 32% | 16% |
| poor | 46 | 61% | 41% |
| derelict | 5 | 60% | 40% |

| AI: looks vacant | buildings | damaged | badly damaged |
| --- | ---: | ---: | ---: |
| no | 346 | 24% | 10% |
| maybe | 29 | 52% | 28% |
| yes | 41 | 59% | 42% |

Homes only, holding flood zone (VE / A / X), first-floor height and build era fixed (logistic regression, 308 homes):
each neglect point (sum of overgrowth, roof, walls, structure, debris; openings left out, see below; capped at 4)
raises the odds of DS2+ by **1.31x (95% CI 1.06-1.63, p = 0.013)**. Flood zone is still by far the strongest
factor (VE 26x, A 5.5x vs X).

Tax roll, homes: homestead 15% damaged vs 34% not homestead; owner mails to Cedar Key 20% vs elsewhere in Florida
36% vs another state 33%. After holding flood zone fixed, homestead is 0.60x (p = 0.13), not significant.

## Cautions

* **The photos were taken the day before Hurricane Idalia** (landfall Aug 30, 2023). Boarded windows in them are
  mostly storm shutters going up, not abandonment, so "openings" is left out of the neglect points. The AI's
  "looks vacant: yes" still leans on boards for some buildings.
* The tax roll is the **2026** roll, after Helene. Houses that were wrecked can lose their homestead, so the
  homestead gap is partly the damage itself. A 2024 roll is needed to use it fairly.
* Poor condition may stand in for things the model doesn't have yet: older, lower, wood-frame buildings near the
  water. Flood zone and first floor are held fixed, but distance to shore is not.
* The AI reads were spot-checked by eye on a handful of buildings only (boarded mobile home, Island Hotel
  shuttered for Idalia, store open for business). No human-labelled sample yet.
* One town, one storm, 416 buildings.

## Who uses each home (added Dec 4, 2026)

Free official records, matched by street address (`landfall/occupancy.py`): homestead exemption on the tax roll
(owner lives there) and Florida DBPR vacation-rental licenses (public lodging extracts, license types 2006/2007;
138 licenses in Cedar Key, 46 of 51 addresses matched to the roll). A home that is neither and looks run-down or
vacant in the 2023 photo is "possibly vacant". Long-term rentals have no public list. Zillow was considered: it
has no public API (Bridge access is for MLS members and brokers) and its terms forbid automated use.

Cedar Key homes (survey PRJ-6245, overall DS):

| Label | homes | damaged (DS2+) | badly damaged (DS4+) | in VE zone |
| --- | ---: | ---: | ---: | ---: |
| Owner lives here | 262 | 20% | 5% | 23% |
| Vacation rental | 52 | 27% | 12% | 27% |
| Second home or rental (photo kept up) | 117 | 26% | 9% | 27% |
| Possibly vacant | 64 | 45% | 33% | 23% |
| Not homestead, no usable photo | 154 | 25% | 9% | 40% |

Caution: both lists are today's (2026), after the storm; a wrecked house can lose its homestead or license.
