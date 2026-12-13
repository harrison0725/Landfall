# Gainesville street survey: what's ready before the photos come (Dec 13, 2026)

## Records for every building in the survey area

`scripts/build_survey.py gainesville <cache>` builds `landfall/data/survey_gainesville.json` for the box
NW 83rd St to NW 43rd St, NW 23rd Ave to NW 39th Ave (padded about 60 m so both sides of each boundary road are in).

| | Count |
|---|---|
| Parcels | 2,474 |
| With a building on the county record | 2,253 (1,816 single-family homes) |
| With a re-roof permit since 2010 | 1,476 (66%) |
| Re-roofs the city has that the county list lacks | 1 (the county's permit list already carries the city's) |
| In a FEMA A zone | 65 |
| With a structure-inventory point (where the house stands) | 2,127 |

Sources: the Alachua County Property Appraiser's bulk CAMA files and public parcel outlines
(the two downloads on acpafl.org; robots.txt allows everything, and two files beat 2,000 page requests),
City of Gainesville building permits on dataGNV (2011 to Feb 2023), FEMA NFHL, USACE NSI. Owner names are dropped on reading.

What the county record can and can't say:
- Walls are the outside finish. 785 of 2,253 say only "average" (a grade, not a material). Brick and stone are left as
  "structure unknown" because brick is often a veneer on a wood frame. Structure known: 1,339 (758 masonry, 503 wood frame, 78 steel/concrete).
- Roof "type" is "gable/hip" for 1,890: it never says which. Roof shape has to come from the photos.
- Roofing is "asphalt" for 1,890; metal 67, tile 10.
- Roof age from permits: median 5 years where a permit exists. 623 houses have no re-roof permit since 2010 and were built before it:
  their roof is older than 2010 or went on without a permit.

## Photo intake, tested on stand-ins

`scripts/ingest_panos.py <survey> <photo table> <photo folder> <work folder>` matches each building to its best one or
two photos within 30 m (for a panorama, the one that sees the building side-on), cuts the view toward it out of the
panorama, makes a check sheet of 12 crops, has the AI read walls, foundation, stories, roof shape, cover and condition,
and the house number, and writes `landfall/data/survey_gainesville_street.json`, which the map picks up.
`scripts/survey_standin.py` makes a stand-in delivery (photo folder + table in the firm's format) from Mapillary.

**Cedar Key, Site Tour 360 panoramas (same firm, Oct 2024), 120 surveyed buildings picked at random:**
78 matched to a panorama, 63 seen clearly. Against the field survey: structure 44/48 right (92%), stories 53/63 (84%),
foundation 28/62 (45%; slab vs crawlspace vs piers is hard from the street, as before). The heading convention
(middle of the panorama = the heading in the table) was right: the check sheet showed the house in the middle.
File: `survey_test_cedar_key.csv`.

**Northwest Gainesville, Mapillary (no panoramas there):** 9,662 photos in the box, nearly all forward-facing dashcam
shots along the main roads. Only 83 of 2,253 buildings have a photo looking at them within 45 m, and the AI saw the
building clearly in 19 (fences, walls and trees in the way). Where it did, stories agreed with the county 19/19 and
structure 3/3. This is why the survey is needed: there is no usable street coverage of these houses today.
File: `survey_test_gainesville.csv`.

## On delivery day

1. Put the panoramas in a folder and the firm's table beside it (any of the usual column names work: file/filename,
   time/timestamp, lat/latitude, lon/longitude, heading/yaw).
2. `python scripts/ingest_panos.py gainesville table.csv photos/ work/ check` and look at `work/check.jpg`. If the
   houses are not in the middle, rerun with `--heading-offset` (for example 180 or -90).
3. `python scripts/ingest_panos.py gainesville table.csv photos/ work/ all --source "Site Tour 360 survey, <month year>"`
4. `work/reads.csv` has each read beside the county record and whether the house number read matches the parcel address.
