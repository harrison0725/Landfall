# Landfall

An agent that turns aerial and satellite photos taken after a hurricane, wildfire, earthquake or flood into a draft FEMA Preliminary Damage Assessment: every building compared with its pre-storm photo, flood depth estimated, each one sorted into FEMA's categories with its evidence, and a report a county can work from.

![A live run: a box is drawn over Cedar Key, the agent's plan ticks off, and every building is coloured by damage](docs/live_run.gif)

**Demo video (2:32):** https://youtu.be/a-CPgRJi1y8 · **Try it:** https://landfall-ohio.onrender.com

**Built during the Meta Global AI Developer Hackathon, Oct 26 to Nov 4, 2026.** Everything in this repository was written during the event. See [BUILD_LOG.md](BUILD_LOG.md) for a dated record of what was built each day.

> Landfall produces a draft for trained assessors. It is not an official damage determination.

> "One of the challenges facing communities after a storm is that getting to sites and conducting post-storm assessment is very hard and often dangerous. Your tool could provide a preliminary analysis in minutes, and enable emergency personnel to respond immediately to areas most in need."
> — Jeff Carney, Florida Institute for Built Environment Resilience (FIBER), University of Florida

## Why

After a disaster, a county has to show FEMA how many homes were damaged and how badly before federal aid can be declared: the Preliminary Damage Assessment. Today that means teams driving street by street and looking at each house, in the days when roads are blocked and staff are stretched. NOAA flies the coast within days and Maxar photographs disasters worldwide, but nobody has time to look at every roof in those photos.

Landfall does that first look. Draw a box over a town and the agent fetches the before and after photos, lines up every building, measures what is gone, estimates flood depth, sorts each building into FEMA's categories with its reasons, prices the repairs, counts the households likely displaced, and writes the report. A full box of 60 buildings takes about a minute. Every call is a draft: the uncertain ones are marked for a visit, so field teams go first where they are needed.

**How it differs from today's process:** it doesn't replace the field visit, it decides where the visits go. The county starts the day with a map of every building already sorted, the worst ones first, and a printable page per building (photos, measurements, flood, property record, repair range) that a family can use for an insurance or aid claim.

## Try it

https://landfall-ohio.onrender.com opens with finished examples: Cedar Key after Hurricane Helene, Altadena after the Los Angeles wildfires, Ingram after the Texas floods, Mandalay after the Myanmar earthquake, and Montego Bay after Hurricane Melissa. Pick English, Español or Kreyòl ayisyen at the top for answers and claim pages in that language. Click any building to see its before and after photos and how its call was made, switch the map to **Before | after** and drag the handle, or ask a question by typing or with the microphone. Drawing a new box runs the whole agent live.

## How it works

- `landfall/geo.py`: Web Mercator math to turn building outlines into pixel crops of aerial tiles.
- `landfall/sources.py`: downloads NOAA post-storm tiles, warps NAIP pre-storm photos into the same pixel grid, and pulls Microsoft building outlines.
- `landfall/align.py`: finds each building's pre-storm roof in the post-storm photo (edge matching, then a check against its neighbors). Buildings whose roof is not where the neighbors say it should be are flagged, which is how destroyed houses show up.
- `landfall/sam.py`: SAM 3.1 concept masks ("roof") on Meta Model API.
- `landfall/measure.py`: the building's structure mask (SAM "roof", "house" and "building" combined) before and after, matched by shape so a house that leans a few meters still counts, and the share that is gone.
- `landfall/agent.py`: Muse Spark Open looks at each before/after pair with the measurements and proposes a FEMA category; the verifier checks it and the model revises; unsure calls go to Muse Spark for a second opinion. Every step is kept in a trace.
- `landfall/flood.py`: storm water surface from USGS high-water marks and NOAA tide gauges, ground from USGS 3DEP lidar, depth above ground per building.
- `landfall/fema.py`: FEMA category definitions and the deterministic verifier the agent's calls are checked against.
- `landfall/pipeline.py`: the stages (prepare, segment, flood, debris, assess) as library functions with progress events; the scripts, the agent and the app all call these.
- `landfall/session.py` and `landfall/app.py`: the conversation the app runs. The agent gets the pipeline stages as tools, so it runs the assessment itself, then answers questions with the area tools.
- `landfall/storms.py`: finds the NOAA post-storm flight and tide gauges for any box, from NOAA's own flight catalog.
- Other disasters (`landfall/storms.py`): the Los Angeles wildfires (NOAA flew them in January 2025; demo area Altadena), the Texas Hill Country floods (NOAA, July 2025; demo area Ingram, with water depth at each building from the USGS high-water marks nearest it, since a river's level falls along its course) and the Myanmar earthquake (Maxar, March 2025; demo area Mandalay). Each kind of disaster has its own description of what each FEMA category looks like from the air (`agent.HAZARDS`): burned to the slab, a pancaked floor under a whole roof slab, a house swept off its foundation. On Altadena the drafts match a by-eye read of all 51 buildings (`eval/altadena_labels.json`). Earthquake damage is the hardest to see from a satellite: a different sun angle moves shadows, so Mandalay's calls are leads for a field check. The catalog also holds Hurricanes Michael, Ida, Nicole, Debby and Francine and the April 2025 Kentucky floods (NOAA), and the Turkey–Syria earthquake and the Valencia, Rio Grande do Sul and Mokwa floods (Maxar): every listed disaster has photos from both before and after. Older US storms aren't served by NOAA as map tiles, Hawaii has no NAIP before photos (so not Maui), and many Maxar events have only one side or no building outlines, so those are left out: every disaster on the menu has a before and an after photo where it opens, and satellite ones ship after-photo map tiles for that spot (`scripts/maxar_tiles.py` writes `demo/tiles/<layer>/layer.json`). A building hidden by cloud in the after photo is not sent to the model; it goes straight to an assessor.
- `landfall/maxar.py`: storms outside the US. Before and after satellite photos from Maxar's Open Data program (Hurricane Melissa in Jamaica and Cyclone Ditwah in Sri Lanka, plus the satellite disasters below), picking the earliest clear pass after landfall and the newest clear pass before it. Building outlines come from Microsoft's worldwide dataset. Surveyed flood depth and tax-roll values are US and Florida data, so outside the US the drafts rest on the photos, flood depth is reported as unknown, repair cost uses the country's average building value from the European Commission JRC global flood damage database (rougher, at 2010 prices), and every category also carries the international grade (Copernicus EMS: no visible damage, possibly damaged, damaged, destroyed).
- `landfall/photos.py`: your own photos. Upload an after photo of the land (a drone or plane shot), and a before photo if you have one, then draw a box over where they were taken. The before photo is matched to the after one (SIFT features and a homography), Segment Anything finds the buildings in the photo itself, and the same pipeline runs from there: structure loss, flood depth in the US, the agent's drafts, costs and needs. Without a before photo, the after photo is found in the archive's before photo of the spot (NAIP in the US, Maxar elsewhere) by matching edges over quarter turns and sizes around the drawn box (a photo taken at a slant is first turned to line its streets up with the archive's, from a histogram of edge angles, and matched only where it has picture); that places it on the map properly, the archive becomes the before side and the map's building outlines are used. If it can't be found there, each building is judged from the after photo alone and sent for a field check. The uploader says where the photos were taken (a city or town), what happened (hurricane, flood, wildfire, earthquake) and the year, plus the day and a name if they know them. Nothing has to be drawn: the agent finds where in the town the photo was taken (`pipeline.find_upload`). It matches the photo's edge directions against Esri's newest photo of up to 5 × 5 km of the town at about 1 m a pixel, over quarter turns and ground widths from 60 m to 1.5 km: north-up first, then turned to whatever slant lines its street grid up with the town's. Each size's peak is ranked by how far it stands above that size's own scores, and the best few spots are checked on sharp photos as a drawn box would be. If none holds up, the user is asked to drag a box over the spot. A street address (or GPS in the photo's EXIF, read before the metadata is dropped) narrows the search to 2 km (1.2 km) around it, which takes a few seconds instead of half a minute. Esri's photo dates are cached on disk, and a disaster newer than Esri's latest photo needs only one date lookup. The map goes to that place; if Landfall has a disaster of that kind there that year, the photos are tied to it, and otherwise to a new event, such as one that just happened. The archive's before photo is the newest one before that day, or before the year began when only the year is given. For a new disaster it comes from Esri's World Imagery Wayback (`landfall/wayback.py`): every past version of Esri's worldwide basemap, with a metadata service giving each spot's photo date, so a binary search over the versions finds the newest photo taken before the date anywhere in the world (in the US the newer of that and NAIP is used). The map shows that photo, labelled Before with its date, while the box is placed. For a catalog disaster it is only the fallback, when NAIP or Maxar has nothing: those public archives come first even when their photo is old. Esri's newest photo is also what the search matches an uploaded photo against (NAIP missed slanted photos in testing); it finds where the photo was taken and is never shown as the before photo there. A before photo two or more years older than the disaster is flagged in the chat, and the per-building agent is told that new houses or demolitions since then aren't damage. Esri imagery is used under Esri's terms of use, with credit. With the day, a new US hurricane's water level still comes from NOAA's live tide gauges.
- `landfall/cost.py` and `landfall/parcels.py`: repair cost ranges. Building values come from the Florida tax roll (median value per square foot of the homes nearby); flood damage follows FEMA's P-784 bands, with the first-floor height estimated from the year built and the FEMA flood zone. Buildings whose repairs could reach half their value are flagged under FEMA's 50% substantial-damage rule. No owner names or addresses are kept.
- `landfall/priority.py`: who needs help first. Households likely displaced (Major or Destroyed, or 18 inches or more of water inside at the estimated floor height), motels and shops listed separately, and buildings ranked by urgency.
- `landfall/packet.py`: a printable evidence packet per building for an insurance claim or a FEMA application: the photo pair with dates, what the photos show, flood water with its sources, the property record, the repair range and how the draft was made.
- `landfall/area.py`: the area agent. Muse Spark Open calls tools over the building drafts (overview, find buildings, open one building, plan a field route, PDA totals, repair costs, urgent needs) to answer questions and draft the PDA summary. Every number it reports comes from a tool result, and building ids in its answer are checked against the area.

## Hosted copy

The public copy runs on Render (one CPU, 2 GB, a 1 GB disk for drawn areas) from `render.yaml`, redeployed on every push to main. It ships with the finished example areas from `demo/`; anyone can open them, click buildings and ask questions, with no sign-up. Drawing a new box with the real models spends API credits, so the public copy keeps that behind an access code (`LANDFALL_ACCESS_CODE`, never in this repo). Without the code, press **Skip** when asked: the box is answered with a replay of the nearest finished example's recorded run (mock mode, below), clearly labelled as one. `deploy/huggingface/` holds the same setup for a Hugging Face Space.

## Run the app

### With no accounts (mock mode)

```
git clone https://github.com/harrison0725/landfall && cd landfall
pip install -e ".[app,data,sam]"
uvicorn landfall.app:app --port 8000
```

Open http://localhost:8000. With no API keys set, Landfall runs in **mock mode** (`landfall/mock.py`), which needs no sign-up and calls no model:

- All seven finished example areas (Cedar Key, Treasure Island, Altadena, Ingram, Mandalay, Montego Bay and its hills) load from `demo/`, the sample data shipped in the repo, with every building's photos, measurements, drafts, trail of who judged it, claim page and costs.
- Questions are answered by fixed rules instead of the model: they pick the same area tools the agent uses (inspection route, repair costs, displaced households, flooded buildings, one building by id) and answer from the saved results.
- **Draw an area** replays the recorded run of the nearest finished example, stage by stage, as a real run streams it: the plan ticks off and the buildings color in. The answer says it is a replay.
- Not available in mock mode: assessing a genuinely new box, uploaded photos, voice questions, web search for help and translation. These need the models.

`LANDFALL_MOCK=1` forces mock mode even with keys set. The tests also run without keys: `pip install -e ".[dev]" && pytest`.

### With the real models

Copy `.env.example` to `.env` and fill in the keys; Landfall reads `.env` at start (variables already set in the environment win). `.env` is in `.gitignore` and `.dockerignore`, so keys never reach the repo or an image.

| Variable | What it is for |
|---|---|
| `META_API_KEY` | Meta Model API: SAM 3.1, Muse Spark, Muse Wonder, Muse Image, Muse Voice Transcribe |
| `BASETEN_API_KEY` | Muse Spark Open, the open-weights model that drafts every building and runs the agent |
| `BASETEN_MODEL` | its model id on Baseten (default `meta-models/muse-spark-open`) |
| `OPEN_MODEL_URL` | optional: any OpenAI-compatible server hosting Muse Spark Open instead of Baseten (vLLM, say); `BASETEN_API_KEY` is then sent as that server's key |
| `MAPILLARY_ACCESS_TOKEN` | optional: a free Mapillary client token; the agent then also looks at street-level photos taken after the disaster (walls, windows, foundations, first-floor height) |
| `LANDFALL_MOCK` | `1` forces mock mode |
| `LANDFALL_ACCESS_CODE` | optional: a hosted copy asks for it before running new assessments |
| `LANDFALL_DATA` | where drawn areas are stored (default `./data`) |

**Where the models run.** Muse Spark Open, the open-weights model, runs on Baseten's hosted inference (`https://inference.baseten.co/v1/chat/completions`) by default; because its weights are open, `OPEN_MODEL_URL` points Landfall at a copy you host yourself. The other Meta models run on Meta's Model API (`https://api.meta.ai/v1`). If the Meta API refuses a request, the agent falls back to Muse Spark Open. Photos, building outlines, flood marks and property records come from public services that need no account (see Data sources).

```
cp .env.example .env    # then fill in META_API_KEY and BASETEN_API_KEY
uvicorn landfall.app:app --port 8000
```

Open http://localhost:8000. Cedar Key opens already assessed: ask about it by typing or with the mic (Muse Voice Transcribe), or click a building to see the photo pair and how its call was made. To assess somewhere new, pick the storm, click **Draw an area**, drag a box over a town and send. The agent finds the NOAA flight, the pre-storm photos and the tide gauges for that box, then runs each stage as a tool and reports as it goes; buildings color in on the map as their drafts arrive. A box of 60 buildings takes about a minute (62 s end to end in a test on Oct 30; the property records are fetched while the photos are measured, and all buildings are judged at once). `?at=lat,lon,zoom` opens the map somewhere else.

Reproduce the Cedar Key data (about a minute, plus about 2 minutes of SAM calls):

```
pip install -e ".[data,sam,dev]"
python scripts/prepare_area.py --area cedar_key     # imagery, outlines, alignment
python scripts/review_sheet.py --area cedar_key     # contact sheets to check alignment by eye
META_API_KEY=... python scripts/segment_area.py --area cedar_key   # SAM 3.1 masks and structure loss
python scripts/flood_area.py --area cedar_key      # flood depth: high-water marks + tide gauge minus lidar ground
META_API_KEY=... python scripts/debris_area.py --area cedar_key    # SAM debris piles in the yard, blue tarps on the roof
BASETEN_API_KEY=... META_API_KEY=... python scripts/assess_area.py --area cedar_key   # agent drafts a category per building
python scripts/score_eval.py --area cedar_key      # compare with the hand labels in eval/
BASETEN_API_KEY=... python scripts/ask_area.py --area cedar_key "Which flooded houses might be Major?"
BASETEN_API_KEY=... python scripts/ask_area.py --area cedar_key --pda   # draft PDA summary
```

## Results

**Accuracy.** 50 Cedar Key buildings were labeled by hand from the photos by two labelers working blind, Seokhwan and Claude (`eval/`). The two labelers agree exactly on 43 of 50 (Cohen's kappa 0.49) and within one category on all 50; they split on yard debris (Affected or none) and on two houses with some walls standing (Destroyed or Major). Counting surveyed flood water (0.5 ft or more around a house makes it at least Affected under the PDA rule, which aerial labels can't see), the agent matches 47/50 of Claude's labels and 48/50 of Seokhwan's, and 50/50 within one category for both. Every remaining miss is a building the two labelers disagree on. Against Seokhwan's labels:

| label \ agent | none | slightly | damaged | badly | destroyed |
|---|---|---|---|---|---|
| none | 25 | | | | |
| slightly damaged (Affected) | | 20 | | | |
| damaged (Minor) | | | | | |
| badly damaged (Major) | | | | | 2 |
| destroyed | | | | | 3 |

The two misses (b094, b098) are the houses with some walls standing that Claude's labels also call destroyed. On Altadena the drafts match a by-eye read of all 51 buildings (`eval/altadena_labels.json`). See `eval/cedar_key_score.txt`.

**Open model alone vs. with Muse Spark.** The same 50 buildings, drafted fresh on Oct 30 with each setup (one run each, so small differences are within run-to-run noise):

| Setup | Model calls | Time for 50 | Matches Claude / Seokhwan (with flood rule) | Destroyed found |
|---|---|---|---|---|
| Muse Spark Open only (open weights, Baseten) | 70 Muse Spark Open | 20 s | 47/50 / 48/50 | 5/5 (Claude), 3/3 (Seokhwan) |
| Muse Spark Open, hard calls to Muse Spark | 68 Muse Spark Open + 13 Muse Spark | 28 s | 45/50 / 46/50 | 4/5, 2/3 |

The open-weight model alone is as accurate on this set; the second opinion goes to 13 of 50 buildings and adds about 8 seconds. In the mixed run b023, a destroyed house, came back "no damage seen" but was sent for a visit; that building is the one that flips between runs in either setup. The second opinion stays on in the app because its value is on hard cases (satellite photos abroad, earthquakes) that this hurricane set has few of. Full output: `eval/cedar_key_open_vs_mixed.txt`.

**Speed.** In test runs on Oct 30, a full 60-building box ran end to end in about a minute: photos and alignment ~12 s, Segment Anything ~12 s (flood, debris and property records run alongside), drafting ~25 s, costs ~0 s.

Example output: [`examples/cedar_key_pda_summary.md`](examples/cedar_key_pda_summary.md), the draft PDA summary the area agent wrote for Cedar Key.

## Limitations

- **Drafts, not decisions.** Every category is a draft for a trained assessor. Uncertain calls are marked "needs a visit to confirm", and the app says so on every page.
- **What a photo from above can't see.** Water inside a house, first-floor height and interior damage are invisible from the air. Flood depth comes from surveyed high-water marks and lidar ground, and the first floor is estimated from the year built and the flood zone, so flood-only houses are drafted Affected unless the numbers say more.
- **Light debris.** Segment Anything finds heavy debris piles; light yard debris is left to the model's eye, which is where the two labelers (Seokhwan and Claude, labelling separately) disagreed too.
- **Old before photos.** The newest public before photo can be years old (NAIP is flown every two to three years). Before photos two or more years older than the disaster are flagged, and the agent is told new houses or demolitions since then aren't damage.
- **Satellite photos abroad.** Maxar's are about 0.3 to 0.5 m a pixel and taken at an angle, and a different sun angle moves shadows, so earthquake and satellite calls are leads for a field check. Outside Florida, repair costs use national average building values (rougher, at 2010 prices).
- **Small evaluation.** 50 double-labeled buildings in one town and 51 by-eye in one wildfire area; there is no ground-truth set from a real FEMA PDA.
- **Uploaded photos.** Finding where an uploaded photo was taken takes 40 to 65 seconds and can fail for small photos taken at a slant; the user can then drag a box over the spot.

## What's next

Landfall is continuing as a year-long research project with Professor David Prevatt at the University of Florida. The first step is to score its building-by-building calls against engineers' on-the-ground surveys from the StEER network after Hurricane Helene, and to find which kinds of damage aerial photos miss.

First results (`eval/field/README.md`, `eval/cedar_key_field_score.txt`): against a Cedar Key survey of 771 buildings validated with StEER field ratings (DesignSafe PRJ-6245), Landfall found all 3 destroyed buildings with no false calls, but only 4 of 16 with Minor or worse damage. Most misses had intact roofs and damage below the roofline (walls, windows and doors, foundations), in deep water. Street-level photos from Mapillary (`landfall/street.py`) are now an optional extra source for exactly that, and the model reads each house's first-floor height off them. Flooding is stated beside each category, never counted as damage: with street photos the flood note found water in the living space at 34 of the 44 houses where the survey's first floors put it there, with no false alarms, and exact agreement with the survey rose from 53% to 78%. The street photos did not yet raise the 4 of 16 (`eval/field/README.md`). Each building also gets how and when it was built (`landfall/structures.py`): year built and building-rules era from the tax roll or, for California wildfires, CAL FIRE's damage inspections (roof, eaves, vents, siding, windows, deck); material, foundation and stories from the street photos. Research tables: `eval/field/cedar_key_buildings.csv` (Helene) and `eval/field/la_fires_dins.csv` (2025 LA fires).

## Meta models

| Model | Role |
|---|---|
| SAM 3.1 (Meta Model API) | Roof, tarp, debris and water masks on both photo dates |
| Muse Spark Open (Baseten, `meta-models/muse-spark-open`) | Default agent: assigns categories, runs the plan, answers questions with tools |
| Muse Spark (Meta Model API) | Second opinion on low-confidence calls |
| Muse Spark (Meta Model API) | Rewrites each building's note in everyday words (text only; can't change a category) |
| Muse Spark with web search (Meta Model API, Responses) | "Where can people here get help?": aid, recovery centers, debris pickup, permits, from official sources, with the pages it read listed under the answer |
| Muse Spark (Meta Model API) | Spanish and Haitian Creole: answers in the chosen language, and claim pages translated (`landfall/translate.py`; numbers, ids and agency names kept, English original linked, translations cached per area) |
| Muse Voice Transcribe | Voice questions |
| Muse Wonder (Meta Model API) | Checks an uploaded photo was taken from above before the search for where it was taken |
| Muse Image (Meta Model API) | The drawings that explain each damage level ("What do these mean?" on the map key) |

**Run log and plain notes.** While a new area is checked, the chat shows the agent's plan ticking off step by step and, for each building where something happened beyond one clean answer, who judged it (Muse Spark Open, then Muse Spark for hard ones), whether the second check objected, and any rule that raised the call. After drafting, a separate text-only pass (`landfall/plain.py`, Muse Spark) rewrites each building's note in everyday words for the card (`plain.json`); it never sees the photos and can't change a category, and the model's own note stays under "How this was decided". Rewording the judging prompt itself changed some calls in testing, so that prompt is unchanged.

**Homes people can't live in.** For a hurricane, the square panel shows how many homes would be too damaged to live in, from Hazus's uninhabitable-unit function on the square's mean repair share (`landfall/displaced.py`). Checked on four Florida storms against FEMA-inspected unlivable homes (`eval/research/uninhabitable.md`): above FEMA's floor for Helene, Ian and Milton, far under it for Idalia, so it's labeled rough.

**Homes losing power.** For a hurricane, the square panel shows the share of homes likely to lose power and how long they typically wait, fit on Oak Ridge National Laboratory's EAGLE-I county outage records for 11 Florida hurricanes (`landfall/power.py`, `scripts/research_power.py`). Left out one storm at a time it lands within half to twice the real statewide count for 5 of 11 (high for weaker storms, low for Irma), so it's labeled rough (`eval/research/power.md`).

**Wind repair dollars.** A wind-damaged home is costed by its damage state (Hazus's 10% of rebuild cost for damage that isn't bad, 44.7% for bad damage; `hazards.state_loss`). Checked against Florida's insured residential losses for Idalia, Helene, Ian and Milton (`eval/research/wind_dollars.md`): the old way ran 1.5 to 8.6 times the insured floor; now Idalia and Ian land inside the real range, Milton just over it, while Helene is still about 5 times too high because too many homes count as damaged at low winds. Fallen-tree odds are cut to a Florida level (`hazards.TREE_LEVEL_SHIFT`, `eval/research/low_wind_count.md`), as far as FEMA's verified Idalia damage allows.

**Storm debris to clear.** For a hurricane, the square panel gives the cubic yards of debris crews would haul away from the square's homes, using the US Army Corps of Engineers hurricane debris model (households x debris per household for the category x tree cover x businesses x rain; `landfall/debris.py`). Checked against debris reported after Michael 2018, Ian 2022 and Irma 2017 (`eval/debris_check.md`): reported totals came to 0.3 to 3.3 times Landfall's number and Ian missed, so the panel calls it rough and shows that whole spread.

**Muse Wonder and Muse Image.** When someone uploads a photo, Muse Wonder (`landfall/wonder.py`) looks at it first, in about 5 seconds, and says whether it was taken from above. A photo from the street, from a low drone angle, a screenshot or a selfie used to cost a minute or more of searching before being turned away; now the uploader is told at once and can still go on ("Use it anyway"). On 21 test photos it turned away all four unusable ones (made with Muse Image for the test) and passed all 17 real aerial ones, from every demo area. It only screens the photo: it never judges a building. The map key's "What do these mean?" panel shows a drawing of each damage level, made once with Muse Image and labelled as drawings, not photos. At the end of each run the log lists which Meta model did what in it. From Meta's API cookbook: the photo check and the everyday-words notes use structured output (a JSON schema the reply is held to, so a batch of notes can't come back short), Muse Spark calls carry a prompt cache key so the unchanged instructions are reused from cache, and the area agent has a `find_help` tool (`landfall/help.py`) that asks Muse Spark to search the web, official sources first, and says the date it searched and that details may have changed. Tried and left out: sending Segment Anything four buildings per image instead of one (four times fewer calls), because on Cedar Key it changed a few measurements near the thresholds and one destroyed house was missed in the re-judged test set.

## Run the tests

```
pip install -e ".[dev]"
pytest
```

## Data sources

| Data | Source | Rights |
|---|---|---|
| Post-storm aerial photos | NOAA NGS emergency response imagery | US government work, public domain |
| Before and after satellite photos outside the US | Maxar Open Data program | CC BY-NC 4.0 (non-commercial, attribution) |
| Pre-storm aerial photos | USDA NAIP | US government work, public domain |
| Building outlines | Microsoft Global ML Building Footprints | ODbL |
| Roads | OpenStreetMap | ODbL, © OpenStreetMap contributors |
| High-water marks | USGS Flood Event Viewer | US government work, public domain |
| Ground elevation | USGS 3DEP | US government work, public domain |
| Damage categories | FEMA Preliminary Damage Assessment Guide | Public guidance |
| Building values, year built, units | Florida Department of Revenue statewide cadastral (county property appraisers) | Public record |
| Flood zones and base flood elevations | FEMA National Flood Hazard Layer | US government work, public domain |
| Building values outside Florida | European Commission JRC, Global flood depth-damage functions (Huizinga et al. 2017), national maximum damage values | European Commission reuse policy, with attribution |
| Flood damage bands | FEMA P-784 Substantial Damage Estimator, Appendix E | Public guidance |

## Third-party code and tools

- Python libraries listed in `pyproject.toml`.
- Development tools, not part of the product: Claude Code wrote most of the code. Muse Code, Meta's coding agent (`muse exec`, run headless with the Meta Model API), wrote `tests/test_area_help.py`, the tests for the area agent's help search, and ran the test suite.

## License

MIT
