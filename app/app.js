// Landfall front end: one agent session per tab, streamed over SSE.
"use strict";

const CATS = ["none", "affected", "minor", "major", "destroyed"];
// plain words for FEMA's five damage categories (none, affected, minor, major, destroyed)
const ORDER = ["none", "affected", "minor", "major", "destroyed"];
const LABEL = { none: "No damage seen", affected: "Slightly damaged", minor: "Damaged", major: "Badly damaged", destroyed: "Destroyed" };
const FEMA = { none: "No visible damage", affected: "Affected", minor: "Minor", major: "Major", destroyed: "Destroyed" };
const STEP = {
  locate_imagery: "Finding photos from before and after",
  prepare_area: "Getting the photos and lining up each building",
  measure_structures: "Measuring how much of each building is left",
  measure_flood: "Checking how deep the water got",
  look_for_debris: "Looking for debris and roof tarps",
  draft_categories: "Judging the damage to each building",
  estimate_costs_and_needs: "Estimating repair costs and who lost their home",
  area_overview: "Adding up the area",
  find_buildings: "Looking through the buildings",
  get_building: "Opening a building",
  plan_inspections: "Planning a route to visit buildings",
  pda_totals: "Adding up the damage",
  repair_costs: "Adding up repair costs",
  urgent_needs: "Finding who needs help first",
  find_help: "Muse Spark is searching the web for where to get help",
};

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const state = { config: {}, sid: null, area: null, box: null, upload: null, busy: false, drawing: false, layer: "after", features: {}, steps: [], spec: null, event: null };
const EVENT = "__upload";  // the Disaster menu's entry for a disaster only the uploaded photos know

// ---------------------------------------------------------------- map
const map = L.map("map", { zoomControl: false }).setView([29.1375, -83.0355], 16);
// keep the tiles already on screen while zooming and panning, instead of loading
// (and dropping) every in-between level, which flashed blank squares
L.GridLayer.mergeOptions({ updateWhenZooming: false, keepBuffer: 4 });
L.control.zoom({ position: "bottomright" }).addTo(map);
const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 21, maxNativeZoom: 19, zIndex: 0, attribution: "© OpenStreetMap contributors",
});
let after = null;
// the before photo sits in its own pane, above the after photo and below the outlines,
// clipped to the left of the slider
map.createPane("before").style.zIndex = 410;
map.createPane("outlines").style.zIndex = 420;
const outlines = L.geoJSON(null, { style: styleFor, onEachFeature: bindFeature, pane: "outlines" }).addTo(map);
let boxLayer = null;

// One layer for every NOAA flight of the storm. Each map tile waits for all the
// flights that cover it and draws them in one go, the area's own flight last so it
// wins wherever it has photos. Separate layers per flight showed whichever flight
// loaded first, then swapped to another day's photo as the rest arrived.
// A flight's tile with no photo is a 1-pixel image; every tile inside it is empty
// too, so those are never asked for again (most flights cover a narrow strip).
const noaaEmpty = new Set();
function noaaKnownEmpty(name, z, x, y) {
  for (let up = 0; up <= 6 && z - up >= 0; up++) {
    if (noaaEmpty.has(`${name}/${z - up}/${x >> up}/${y >> up}`)) return true;
  }
  return false;
}
const NoaaStack = L.GridLayer.extend({
  createTile(coords, done) {
    const tile = document.createElement("canvas");
    const size = this.getTileSize();
    tile.width = size.x;
    tile.height = size.y;
    const tb = this._tileCoordsToBounds(coords);
    const fs = this.options.flights.filter((f) => (!f.bounds || L.latLngBounds(f.bounds).intersects(tb)) && !noaaKnownEmpty(f.name, coords.z, coords.x, coords.y));
    let left = fs.length;
    let shown = false;
    const draw = () => {
      const ctx = tile.getContext("2d");
      ctx.clearRect(0, 0, size.x, size.y);
      imgs.forEach((im) => { if (im.complete && im.naturalWidth > 1) ctx.drawImage(im, 0, 0, size.x, size.y); });
    };
    const show = () => { if (!shown) { shown = true; done(null, tile); } };
    const imgs = fs.map((f) => {
      const im = new Image();
      im.onload = im.onerror = () => {
        if (im.naturalWidth === 1) noaaEmpty.add(`${f.name}/${coords.z}/${coords.x}/${coords.y}`);
        draw();
        left--;
        // show the tile once all its flights are in, or soon after the first photo
        // arrives, so one slow flight doesn't hold up the whole map
        if (left === 0) show();
        else if (im.naturalWidth > 1) setTimeout(show, 800);
      };
      im.src = `https://stormscdn.ngs.noaa.gov/${f.name}/${coords.z}/${coords.x}/${coords.y}`;
      return im;
    });
    if (!fs.length) setTimeout(show);
    return tile;
  },
});
const flightLists = {};
function stormFlights(storm) {
  flightLists[storm] = flightLists[storm] || fetch(`/api/storms/${storm}/flights`).then((r) => (r.ok ? r.json() : [])).catch(() => []);
  return flightLists[storm];
}
let flightToken = 0;
function setFlight(flight, anyFlight = false) {
  layerLabel("Photo after");
  if (after) map.removeLayer(after);
  after = null;
  applyLayer();
  const token = ++flightToken;
  if (!flight && !anyFlight) return;
  // the storm's other flights fill the map around this one: all after the storm, never older photos
  const storm = (state.spec && state.spec.storm) || $("storm").value;
  stormFlights(storm).then((fs) => {
    if (token !== flightToken || !fs.length) return;
    const flights = flight ? fs.filter((f) => f.name !== flight).concat([{ name: flight }]) : fs;
    after = new NoaaStack({
      flights, maxZoom: 21, maxNativeZoom: 20, zIndex: 1,
      attribution: flight ? `NOAA Emergency Response Imagery (${flight}; other flights after it, around it)` : "NOAA Emergency Response Imagery (flights after it)",
    });
    applyLayer();
  });
}
async function setOverlay(area) {
  // storms outside NOAA's coverage: show the after-storm mosaic Landfall built
  flightToken++;
  const r = await fetch(`/api/areas/${area}/after`);
  if (!r.ok) return;
  const o = await r.json();
  if (after) map.removeLayer(after);
  layerLabel("Photo after");
  // shipped areas: map tiles, a wide after-storm layer under a sharp one; drawn areas: their own mosaic
  after = o.tiles
    ? tileGroup(o.tiles)
    : L.imageOverlay(`${o.url}?t=${Date.now()}`, o.bounds, { attribution: o.attribution || "Maxar Open Data (CC BY-NC 4.0)", zIndex: 2 });
  if (o.around) {
    // an uploaded photo: the archive's satellite photo of the place around it, not a street map
    after = L.layerGroup([L.tileLayer(o.around.tiles, { maxZoom: 21, maxNativeZoom: 19, zIndex: 1, attribution: o.around.attribution }), after]);
    layerLabel(`Photo after · older photo around it (${o.around.captured.slice(0, 7)})`);
  }
  applyLayer();
}
function tileGroup(tiles) {
  return L.layerGroup([].concat(tiles).map((t, i) => L.tileLayer(t.url, {
    maxZoom: 21, maxNativeZoom: t.max_native_zoom, minNativeZoom: t.min_zoom, zIndex: i + 1, bounds: t.bounds, attribution: t.attribution,
  })));
}
function setStormTiles(storm) {
  // satellite disasters: the after photos cut for the spot the disaster opens on
  flightToken++;
  layerLabel("Photo after");
  if (after) map.removeLayer(after);
  after = storm && storm.tiles && storm.tiles.length ? tileGroup(storm.tiles) : null;
  applyLayer();
}
function setBeforeTiles(w) {
  // an uploaded photo of a disaster Landfall has no photos of: to find the
  // spot, the archive's newest photo of it from before, clearly labelled so
  flightToken++;
  if (after) map.removeLayer(after);
  after = L.tileLayer(w.tiles, { maxZoom: 21, maxNativeZoom: 19, zIndex: 1, attribution: w.attribution });
  layerLabel(`Photo before (${w.captured.slice(0, 7)})`);
  applyLayer();
}
function layerLabel(text) {
  document.querySelector('.seg button[data-layer="after"]').textContent = text;
}
function applyLayer() {
  // under the after-storm photos: a satellite photo of the places they don't
  // reach (dated in the corner), or the street map when that's what's picked
  const photos = state.layer !== "map";
  if (photos && aroundLayer) { aroundLayer.addTo(map); map.removeLayer(streets); }
  else { streets.addTo(map); if (aroundLayer) map.removeLayer(aroundLayer); }
  $("around-note").hidden = !(photos && aroundLayer && aroundNote);
  if (photos && after) after.addTo(map);
  else if (after) map.removeLayer(after);
  showCompare(state.layer === "compare");
  outlines.bringToFront();
  if (photos) loadAround();
}

// ---------------------------------------------------------------- satellite photo beyond the flights
// Esri's newest satellite photo, for the places the after-storm aerial photos
// don't cover (Gainesville after Helene, say). Its date is looked up for the
// spot in view and shown, saying whether it was taken after the disaster.
let aroundLayer = null, aroundNote = "", aroundKey = "";
function disasterDate() {
  const s = (state.storms || []).find((x) => x.key === $("storm").value);
  return s ? s.landfall.slice(0, 10) : "";
}
async function loadAround() {
  const c = map.getCenter(), date = disasterDate();
  const key = `${c.lng.toFixed(2)},${c.lat.toFixed(2)},${date}`;
  if (key === aroundKey) return;
  aroundKey = key;
  const r = await fetch(`/api/around?lon=${c.lng.toFixed(2)}&lat=${c.lat.toFixed(2)}&date=${date || "1900-01-01"}`).catch(() => null);
  if (key !== aroundKey) return;  // the map moved on while asking
  if (!r || !r.ok) { aroundNote = ""; $("around-note").hidden = true; if (!aroundLayer) aroundKey = ""; return; }
  const a = await r.json();
  if (!aroundLayer || aroundLayer._url !== a.tiles) {
    const old = aroundLayer;
    aroundLayer = L.tileLayer(a.tiles, { maxZoom: 21, maxNativeZoom: 19, zIndex: 0, attribution: a.attribution });
    if (old) map.removeLayer(old);
  }
  const month = new Date(a.captured + "T00:00:00Z").toLocaleDateString(undefined, { month: "short", year: "numeric", timeZone: "UTC" });
  aroundNote = date ? `Where the storm photos end: satellite photo from ${month}` + (a.after ? ", after the disaster" : ", from before the disaster") : `Satellite photo from ${month}`;
  $("around-note").textContent = aroundNote;
  applyLayer();
}
map.on("moveend", () => { if (state.layer !== "map") loadAround(); });

// ---------------------------------------------------------------- before | after slider
// The before photo the drafts were made from, on the same grid as the after one;
// left of the handle is before, right is after.
const swipe = L.DomUtil.create("div", "swipe", map.getContainer());
swipe.hidden = true;
swipe.innerHTML = `<div class="swipe-line"></div><span class="swipe-tag left"></span><span class="swipe-tag right">After</span><input type="range" min="0" max="100" value="50" aria-label="Move to compare the photos before and after">`;
L.DomEvent.disableClickPropagation(swipe);
const swipeRange = swipe.querySelector("input");
let before = null;  // {area, info, layer}
async function checkBefore() {
  const btn = document.querySelector('.seg button[data-layer="compare"]');
  const area = state.area;
  if (before && before.area === area) { btn.hidden = !before.info; return; }
  if (before && before.layer) map.removeLayer(before.layer);
  before = { area, info: null, layer: null };
  const r = area ? await fetch(`/api/areas/${area}/before`).catch(() => null) : null;
  if (!r || !r.ok || state.area !== area) { btn.hidden = true; if (state.layer === "compare") document.querySelector('.seg button[data-layer="after"]').click(); return; }
  before.info = await r.json();
  btn.hidden = false;
  if (state.layer === "compare") showCompare(true);
}
function showCompare(on) {
  if (on && before && before.info) {
    if (!before.layer) before.layer = L.imageOverlay(before.info.url, before.info.bounds, { pane: "before", interactive: false });
    before.layer.addTo(map);
    const src = before.info.source.replace(/\s*\d{4}-\d{2}-\d{2}$/, "").replace(/^USDA /, "");
    const d = before.info.date ? new Date(before.info.date + "T00:00:00Z") : null;
    swipe.querySelector(".left").textContent = `Before · ${src}${d ? `, ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}` : ""}`;
    swipe.hidden = false;
    clipBefore();
  } else {
    if (before && before.layer) map.removeLayer(before.layer);
    swipe.hidden = true;
  }
}
function clipBefore() {
  if (swipe.hidden) return;
  const size = map.getSize();
  const x = (swipeRange.value / 100) * size.x;
  const nw = map.containerPointToLayerPoint([0, 0]);
  const se = map.containerPointToLayerPoint(size);
  const cx = map.containerPointToLayerPoint([x, 0]).x;
  map.getPane("before").style.clip = `rect(${nw.y}px, ${cx}px, ${se.y}px, ${nw.x}px)`;
  swipe.querySelector(".swipe-line").style.left = `${x}px`;
}
swipeRange.addEventListener("input", clipBefore);
map.on("move zoom resize zoomend", clipBefore);
document.querySelectorAll(".seg button").forEach((b) =>
  b.addEventListener("click", () => {
    state.layer = b.dataset.layer;
    document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    applyLayer();
  })
);

function styleFor(f) {
  const p = f.properties;
  const c = p.category ? css("--" + p.category) : "#ffffff";
  return {
    color: p.needs_human ? css("--review") : c,
    weight: p.needs_human ? 3 : 2.5,
    opacity: 1,
    dashArray: p.needs_human ? "4 3" : null,
    // outline only, so the roof itself shows through; the click still lands inside
    fillColor: c,
    fillOpacity: 0,
  };
}
function bindFeature(f, layer) {
  state.features[f.properties.id] = layer;
  layer.on("click", () => { if (!state.sim) openBuilding(f.properties.id); });  // while making a disaster (sim.js) a tap places it
  // fetch the card's photos while the pointer is on the building, before the click
  layer.on("mouseover", () => {
    if (state.area) new Image().src = `/api/areas/${state.area}/pair/${f.properties.id}.jpg`;
    layer.setStyle({ fillOpacity: 0.25 });  // a light tint shows which building the pointer is on
  });
  layer.on("mouseout", () => layer.setStyle({ fillOpacity: 0 }));
  layer.bindTooltip(() => {
    const p = f.properties;
    return `<b>Building ${p.id}</b> ${p.category ? LABEL[p.category].toLowerCase() : "not checked yet"}${p.needs_human ? " · needs a visit" : ""}`;
  }, { sticky: true });
}
async function loadBuildings(fit) {
  if (!state.area) return;
  const r = await fetch(`/api/areas/${state.area}/buildings`);
  if (!r.ok) return;
  const gj = await r.json();
  state.features = {};
  outlines.clearLayers();
  outlines.addData(gj);
  if (state.groups) { if (state.groups.area === state.area) colorGroups(); else clearGroups(); }
  // same framing for every area: all drafted buildings in view, never closer than street level
  if (fit && gj.features.length) map.fitBounds(outlines.getBounds(), { padding: [30, 30], maxZoom: 18 });
  checkBefore();
}
function paintBuilding(id, props) {
  const layer = state.features[id];
  if (!layer) return;
  Object.assign(layer.feature.properties, props);
  layer.setStyle(styleFor(layer.feature));
}

// what each level means, in everyday words (from FEMA's damage levels)
const MEANS = {
  none: "Nothing wrong can be seen from the air.",
  affected: "Small damage, like a few lost shingles or water in the yard. People can usually still live there.",
  minor: "Damage that can be repaired, like part of the roof torn off. It may not be safe to live in until it's fixed.",
  major: "Serious damage to the roof or walls. It needs big repairs before anyone can live there.",
  destroyed: "The building is gone or can't be repaired.",
};

function legend() {
  $("legend").innerHTML =
    CATS.map((c) => `<span><i style="--c:var(--${c})"></i>${LABEL[c]}</span>`).join("") +
    `<span><i class="dash"></i>Needs a visit to confirm</span>` +
    `<button type="button" class="linkish" id="levels-open">What do these mean?</button>`;
  $("levels-open").addEventListener("click", () => {
    $("levels").hidden = false;
    $("levels-close").focus();
  });
}
$("levels-list").innerHTML = CATS.map((c) => `<div class="level"><img src="/static/img/levels/${c}.webp" alt="" width="96" height="96" loading="lazy"><div><b><i style="--c:var(--${c})"></i>${LABEL[c]}</b><p>${MEANS[c]}</p></div></div>`).join("");
$("levels-close").addEventListener("click", () => { $("levels").hidden = true; });

// ---------------------------------------------------------------- 1-mile grid
// In the US, the square-mile sections of the Public Land Survey: the same
// 1-mile grid printed on USGS topo maps and county maps, fetched in fixed
// 0.1-degree cells so the lines never move as the map zooms. Where there is
// no land survey (Texas, the original colonies, other countries), square-mile
// cells anchored to fixed lines of latitude and longitude instead.
const MILE_M = 1609.344;
const SEC_CELL = 0.1;
const gridLayer = L.layerGroup();
const gridScale = L.control.scale({ position: "bottomright", metric: false, maxWidth: 320 });
const secCells = new Map();  // "i_j" -> Promise of section features (empty where no survey)
let gridOn = false;
let gridDraw = 0;
let gridFeats = [];  // the land-survey sections on screen, for picking one
try { gridOn = localStorage.getItem("landfall-grid") === "1"; } catch (e) { /* storage blocked */ }
// a light line under a dark dashed one reads on dark photos and light street maps alike
const GRID_STYLES = [{ color: "#fff", weight: 4, opacity: 0.75, fill: false, interactive: false }, { color: "#111", weight: 2, opacity: 0.9, dashArray: "8 6", fill: false, interactive: false }];
function sectionCell(i, j) {
  const key = `${i}_${j}`;
  if (!secCells.has(key)) {
    secCells.set(key, fetch(`/api/sections?i=${i}&j=${j}`).then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => d.features || [])
      .catch(() => { secCells.delete(key); return null; }));  // try again on the next move
  }
  return secCells.get(key);
}
function fixedGrid(b) {
  // the east-west spacing comes from a whole degree of latitude, not the map's
  // centre, so the lines stay in the same place at every zoom
  const dLat = MILE_M / 111320;
  const dLon = MILE_M / (111320 * Math.cos((Math.round(b.getCenter().lat) * Math.PI) / 180));
  const lat0 = Math.floor(b.getSouth() / dLat), lat1 = Math.ceil(b.getNorth() / dLat);
  const lon0 = Math.floor(b.getWest() / dLon), lon1 = Math.ceil(b.getEast() / dLon);
  if ((lat1 - lat0) + (lon1 - lon0) > 400) return;  // zoomed too far out to read
  const line = (pts) => GRID_STYLES.forEach((st) => gridLayer.addLayer(L.polyline(pts, st)));
  for (let i = lat0; i <= lat1; i++) line([[i * dLat, lon0 * dLon], [i * dLat, lon1 * dLon]]);
  for (let j = lon0; j <= lon1; j++) line([[lat0 * dLat, j * dLon], [lat1 * dLat, j * dLon]]);
}
async function drawGrid() {
  const token = ++gridDraw;
  if (!gridOn) { gridLayer.clearLayers(); return; }
  const b = map.getBounds();
  const is = [Math.floor(b.getWest() / SEC_CELL), Math.ceil(b.getEast() / SEC_CELL)];
  const js = [Math.floor(b.getSouth() / SEC_CELL), Math.ceil(b.getNorth() / SEC_CELL)];
  const want = [];
  if ((is[1] - is[0]) * (js[1] - js[0]) <= 36) {
    for (let i = is[0]; i < is[1]; i++) for (let j = js[0]; j < js[1]; j++) want.push(sectionCell(i, j));
  }
  if (!want.length) { gridLayer.clearLayers(); return; }  // too far out: the lines would be a blur
  const got = await Promise.all(want);
  if (token !== gridDraw) return;  // the map moved again while loading
  gridLayer.clearLayers();
  const seen = new Set();
  const feats = got.flat().filter((f) => f && !seen.has(f.properties.id) && seen.add(f.properties.id));
  gridFeats = feats;
  if (!feats.length) {
    // no land survey here: the fixed square-mile grid
    if (!got.some((g) => g === null)) fixedGrid(b);
    return;
  }
  const labels = map.getZoom() >= 14;
  for (const f of feats) {
    GRID_STYLES.forEach((st) => gridLayer.addLayer(L.geoJSON(f, { style: () => st, interactive: false })));
    if (labels && f.properties.label) {
      const c = L.geoJSON(f).getBounds().getCenter();
      if (b.contains(c)) gridLayer.addLayer(L.tooltip({ permanent: true, direction: "center", className: "sec-label", interactive: false }).setLatLng(c).setContent(f.properties.label));
    }
  }
}
function setGrid(on) {
  gridOn = on;
  $("grid").classList.toggle("on", on);
  $("grid").setAttribute("aria-pressed", String(on));
  if (on) { gridLayer.addTo(map); gridScale.addTo(map); } else { gridLayer.remove(); gridScale.remove(); }
  // close in, a whole screen fits inside one square mile and no line shows:
  // step back far enough to see a few cells
  if (on && userTurned) {
    // enough room for about three cells across, on a phone as on a desktop
    const fit = map.getBoundsZoom(map.getCenter().toBounds(3 * MILE_M));
    if (map.getZoom() > fit) map.setZoom(fit);
  }
  try { localStorage.setItem("landfall-grid", on ? "1" : "0"); } catch (e) { /* storage blocked */ }
  drawGrid();
}
let userTurned = false;
$("grid").addEventListener("click", () => { userTurned = true; setGrid(!gridOn); });
map.on("moveend", drawGrid);
setGrid(gridOn);

// ---------------------------------------------------------------- picking a grid square, grouping its buildings
// With the grid on, a click on the map (not on a building) picks the square
// under it; "Group the buildings here" asks the agent to group the buildings
// in it by age, how they were built and the green around them.
const cellLayer = L.layerGroup().addTo(map);
function inRing(pt, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > pt[1]) !== (yj > pt[1]) && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
function squareAt(ll) {
  const pt = [ll.lng, ll.lat];
  for (const f of gridFeats) {
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
    for (const poly of polys) if (inRing(pt, poly[0]) && !poly.slice(1).some((h) => inRing(pt, h))) return { label: f.properties.label || "this square", polygon: poly[0] };
  }
  if (gridFeats.length) return null;
  // no land survey here: the fixed square-mile cell under the click
  const dLat = MILE_M / 111320;
  const dLon = MILE_M / (111320 * Math.cos((Math.round(map.getCenter().lat) * Math.PI) / 180));
  const i = Math.floor(ll.lat / dLat), j = Math.floor(ll.lng / dLon);
  const [s, n, w, e] = [i * dLat, (i + 1) * dLat, j * dLon, (j + 1) * dLon];
  return { label: `the square mile at ${((s + n) / 2).toFixed(4)}, ${((w + e) / 2).toFixed(4)}`, polygon: [[w, s], [e, s], [e, n], [w, n], [w, s]] };
}
map.on("click", (e) => {
  if (!gridOn || state.drawing || state.sim) return;  // while making a disaster (sim.js), taps draw it instead
  const t = e.originalEvent && e.originalEvent.target;
  if (t && t.closest && t.closest(".leaflet-interactive, .leaflet-popup, .leaflet-control")) return;
  const sq = squareAt(e.latlng);
  cellLayer.clearLayers();
  if (!sq) return;
  state.cell = { ...sq, pending: false, estimate: false };
  cellLayer.addLayer(L.polygon(sq.polygon.map(([x, y]) => [y, x]), { color: "#ff9f1c", weight: 4, fill: true, fillOpacity: 0.06, interactive: false }));
  const box = document.createElement("div");
  box.className = "cellpick";
  box.innerHTML = `<b>${esc(sq.label)}</b><button type="button" class="send">Group buildings and estimate damage</button><small>Groups every building here by age, how it was built and the green around it, and gives each group its chance of damage from past disasters with buildings like them. No photos needed.</small>`;
  box.querySelector("button").addEventListener("click", () => {
    map.closePopup();
    if (state.busy) return;
    state.cell.pending = true;
    state.cell.estimate = true;  // the button always runs the estimate; the assistant only explains it
    const kind = ((state.storms || []).find((x) => x.key === $("storm").value) || {}).kind || "hurricane";
    $("input").value = `Group the buildings in ${sq.label} by age, how they were built and the green around them, and estimate each group's chance of damage in a ${kind} from past disasters with similar buildings.`;
    send();
  });
  // kept clear of the panel on the right, which would cover it
  L.popup({ closeButton: true, autoPan: true, autoPanPaddingTopLeft: [20, 160], autoPanPaddingBottomRight: [$("groups").hidden ? 20 : 330, 20] }).setLatLng(e.latlng).setContent(box).openOn(map);
});

const GROUP_COLORS = ["#4cc9f0", "#f72585", "#b5e48c", "#ffd166", "#9b5de5", "#06d6a0", "#ff8c42", "#f1f1f1"];
const FACTOR_NAME = { chance: "Damage", severe: "Bad damage", loss: "Repair cost", flooded: "Water inside", all: "All three", age: "Building code era", construction: "How it was built", green: "Green around it", occupancy: "Who uses it" };
// Each square estimated stays on the map, split into 16 blocks of about a
// quarter mile, each shaded by its buildings' average chance of damage, so
// blocks and squares can be compared at a glance. The panel lists every
// square side by side; each building's dot is one click away.
const squaresLayer = L.layerGroup().addTo(map);
const SQ = {};  // square label -> {ev, layer, dots, stats}
let sqShown = null;  // the square last picked
let sqColorBy = "chance";
// the number a block or dot is shaded by when coloring by odds
const METRIC = { chance: "chance_damaged", severe: "chance_severe", loss: "repair", flooded: "flooded" };
const isMetric = (by) => by in METRIC;
const metricOf = (p) => p[METRIC[sqColorBy] || "chance_damaged"];
// "blocks": each quarter-mile block shaded as a whole; "buildings": every
// building in every square as its own dot, block lines kept faint for reference
let sqView = "blocks";
// the disaster type and category the odds are for ("hurricane:cat3"); every
// square carries every scenario's odds, so switching needs no new request
let sqScenario = null;
// "Over the years": how many years ahead to look (10, 30 or 50)
let outlookYears = 30;
// ...in the past climate ("past") or with 2050's higher seas and stronger storms ("2050")
let outlookClimate = "past";
// which tab of the square panel is open
let sqTab = "now";
// "Proof" tab: what the hurricane wind odds were checked against (GET /api/evidence, scripts/build_evidence.py)
let evidence = null, evidenceAsked = false;
function proofBlock(gust, type, cat) {
  if (!evidence) {
    if (!evidenceAsked) {
      evidenceAsked = true;
      fetch("/api/evidence").then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then((d) => { evidence = d; if (sqTab === "proof") sqPanel(); })
        .catch(() => { evidenceAsked = false; evidence = { failed: true }; if (sqTab === "proof") sqPanel(); });
    }
    return `<p class="gnote">Loading the checks…</p>`;
  }
  if (evidence.failed) { evidence = null; return `<p class="gnote">Couldn't load the checks. Try the tab again.</p>`; }
  const E = evidence, F = E.fair, n = (x) => Math.round(x).toLocaleString(), share = (a, b) => (a > 0 && (100 * a) / b < 0.5 ? "<1%" : `${Math.round((100 * a) / b)}%`);  // never "0%" beside a real count
  const exp = (x, h) => (x < 0.5 ? "under 1" : n(x)) + ` <small>(${x / h < 0.01 ? "<1%" : share(x, h)})</small>`;
  const fair = (r) => r.landfall_fair;  // each place scored by odds learned without it (scripts/build_evidence.py)
  const inBand = (r) => gust != null && gust >= r.from && gust < r.to;
  const row = (r, lab, here) => `<tr${here ? ' class="here"' : ""}><th>${lab}</th><td>${r.houses.toLocaleString()}</td><td>${r.found.toLocaleString()} <small>(${share(r.found, r.houses)})</small></td><td>${exp(fair(r), r.houses)}</td><td>${exp(r.hazus, r.houses)}</td></tr>`;
  const head0 = (first) => `<thead><tr><th>${first}</th><th>Houses</th><th>Really damaged</th><th>Landfall, not shown this place</th><th>Hazus alone</th></tr></thead>`;
  // how far apart found and expected are, as a share of what was found, rounded up to the next 5%
  const off = (r) => Math.abs(fair(r) - r.found) / Math.max(r.found, 1);
  const within = (rs) => Math.max(5, Math.ceil((100 * Math.max(...rs.map(off))) / 5) * 5);
  const lab = (r) => (r.to >= 200 ? `${r.from}+` : `${r.from} to ${r.to}`);
  const band = E.wind_bands.find(inBand);
  // the gust is the chosen category's (eye ashore at the nearest coast), not what a past storm brought here
  const inCat = `In ${cat ? `a ${esc(cat)} hurricane` : "the chosen hurricane"} (eye ashore at the nearest coast),`;
  // a gust no surveyed house got: say which way it is off, and by the surveys' own strongest / weakest gust
  const gMin = Math.min(...E.surveys.map((x) => x.gust_min)), gMax = Math.max(...E.surveys.map((x) => x.gust_max));
  const outside = (g) => `<p class="callout">${inCat} this square gets about <b>${g} mph</b> gusts, ${g >= E.wind_bands[E.wind_bands.length - 1].to
    ? `stronger than any surveyed house got (the strongest was ${gMax} mph). There is no direct check for winds this strong: the survey correction is carried on past the surveyed winds, and the check closest to it is the ${lab(E.wind_bands[E.wind_bands.length - 1])} mph row below.`
    : `weaker than any surveyed house got (the weakest was ${gMin} mph), so there is no direct check for it.`}</p>`;
  const here = band
    ? `<p class="callout">${inCat} this square gets about <b>${gust} mph</b> gusts. In the surveys, <b>${band.found.toLocaleString()} of ${band.houses.toLocaleString()}</b> houses with ${band.from} to ${band.to} mph gusts had roof damage (${share(band.found, band.houses)}). Landfall, not shown each house's own place, expected ${exp(fair(band), band.houses).replace(/<small>|<\/small>/g, "")}.</p>`
    : gust != null ? outside(gust) : "";
  // "What this means", every number from the data
  const W = E.wind_bands, tot = F.landfall_fair.expected, found = F.found;
  const closer = W.filter((r) => Math.abs(fair(r) - r.found) < Math.abs(r.hazus - r.found)).length;
  let hzTo = null;  // Hazus expected under half of what was found in every band below this
  for (const r of W) { if (r.found >= 5 && r.hazus < r.found / 2) hzTo = r.to; else if (r.found >= 5) break; }
  const weak = W.filter((r) => r.found + fair(r) >= 5 && off(r) > 0.25);
  const lw = E.low_wind, lwTop = lw.places && lw.places[0];
  const weakText = weak.length
    ? ` Where it is off by more than a quarter: ${weak.map((r) => `at ${lab(r)} mph, ${r.found.toLocaleString()} damaged against ${fair(r) < 0.5 ? "under 1" : n(fair(r))} expected`).join("; ")}.`
      + (weak.some((r) => r.to <= 80) && lwTop ? ` The low-wind houses are spread out (the town with the most, ${esc(lwTop.place)}, had ${lwTop.found} damaged of ${lwTop.houses}), typically ${lw.median_track_mi} miles from the storm's center.` : "")
    : "";
  const fitHelp = F.landfall_fair.logloss > 0 ? Math.round((100 * (F.landfall_fair.logloss - F.site_as_is.logloss)) / F.landfall_fair.logloss) : 0;
  const au = F.landfall_fair.auc, ah = F.hazus.auc;
  const aucText = Math.abs(au - ah) < 0.02 ? `the two are about the same: ${au.toFixed(2)} for Landfall and ${ah.toFixed(2)} for Hazus alone, so Landfall's gain is in how many houses it expects, not in which ones`
    : au > ah ? `Landfall does better: ${au.toFixed(2)} against ${ah.toFixed(2)} for Hazus alone` : `Hazus alone does better: ${ah.toFixed(2)} against ${au.toFixed(2)} for Landfall`;
  const t0 = E.track_bands[0], all = E.track_bands.reduce((a, r) => a + r.found, 0) / E.wind_only;
  const spared = t0.found / t0.houses < 0.8 * all;
  const other = type && type !== "hurricane" ? `<p class="gnote">These checks are for hurricane wind, the part of Landfall tested against the most surveys. Where the other disasters' odds come from is under "Where these numbers come from" below.</p>` : "";
  // ---- the picture: found vs expected as a share of the houses, one row per band or place
  const cnt = (x) => (x < 0.5 ? "under 1" : n(x));
  const shareTxt = (x, h) => (x > 0 && x / h < 0.01 ? "under 1%" : share(x, h));
  const cntPct = (x, h) => (x < 0.5 ? "under 1" : `${n(x)} (${shareTxt(x, h)})`);  // no percent beside "under 1"
  const W100 = (x, h) => Math.max(0, Math.min(100, (100 * x) / h)).toFixed(1);
  const said = (r, lab) => `${lab}: ${r.houses.toLocaleString()} houses. Really damaged: ${r.found.toLocaleString()} (${shareTxt(r.found, r.houses)}). Landfall, not shown this place, expected ${cntPct(fair(r), r.houses)}. Hazus alone expected ${cntPct(r.hazus, r.houses)}.`;
  const dotRow = (r, lab, sub, here, words, stack) => `<li class="pf-row${here ? " pf-here" : ""}${stack ? " pf-stack" : ""}" title="${esc(said(r, words))}">
      <span class="pf-lab">${lab}<small>${sub}</small></span>
      <span class="pf-track" aria-hidden="true"><i class="pf-bar" style="width:${W100(r.found, r.houses)}%"></i><i class="pf-hz" style="left:${W100(r.hazus, r.houses)}%"></i><i class="pf-lf" style="left:${W100(fair(r), r.houses)}%"></i></span>
      <span class="pf-val" aria-hidden="true">${shareTxt(r.found, r.houses)}</span>
      <span class="pf-sr">${esc(said(r, words))}</span></li>`;
  const axis = (stack) => `<li class="pf-axis${stack ? " pf-stack" : ""}" aria-hidden="true"><span></span><span class="pf-ticks">${[0, 50, 100].map((t) => `<b style="left:${t}%">${t}%</b>`).join("")}</span><span></span></li>`;
  const rows = (name, items, stack) => `<ul class="pf-rows" aria-label="${esc(name)}">${items.join("")}${axis(stack)}</ul>`;
  const key = `<p class="pf-key"><span><i class="pf-kbar"></i>Really damaged</span><span><i class="pf-klf"></i>Landfall expected, not shown that place</span><span><i class="pf-khz"></i>Hazus alone expected</span></p>`;
  const numbers = (inner) => `<details class="pf-more"><summary>The same numbers in a table</summary>${inner}</details>`;
  // ---- the headline: all the houses at once
  const offAll = Math.abs(tot - found) / found;
  const verdict = offAll <= 0.1 ? "Close" : offAll <= 0.25 ? "Fairly close" : "Not close";
  const hzOff = Math.round((100 * Math.abs(F.hazus.expected - found)) / found);
  const top = Math.max(found, tot, F.hazus.expected);
  const tbar = (cls, lab, v) => `<li><span>${lab}</span><span class="pf-tt" aria-hidden="true"><i class="${cls}" style="width:${((100 * v) / top).toFixed(1)}%"></i></span><b>${n(v)}</b></li>`;
  const head = `<div class="pf-verdict">
      <p class="pf-headline"><b>${verdict}.</b> Landfall expected ${n(tot)} houses with roof damage; engineers found ${found.toLocaleString()}.</p>
      <ul class="pf-totals" aria-label="Houses with roof damage, all ${E.wind_only.toLocaleString()} houses">${tbar("pf-bar", "Really damaged", found)}${tbar("pf-lf", "Landfall", tot)}${tbar("pf-hz", "Hazus alone", F.hazus.expected)}</ul>
      <p class="pf-sub">Landfall was ${Math.round(100 * offAll)}% ${tot >= found ? "over" : "under"}. Hazus, the standard engineering damage curves Landfall starts from, was ${hzOff}% ${F.hazus.expected >= found ? "over" : "under"} on its own. Checked against ${E.wind_only.toLocaleString()} houses engineers inspected after ${F.places.length} real hurricanes, damaged by wind alone.</p>
    </div>`;
  // ---- this square's gust band, in words, with a one-word read first
  let hereBox = "";
  if (band) {
    const o = Math.abs(fair(band) - band.found) / Math.max(band.found, 1);
    const read = o <= 0.15 ? "Close for gusts like this square's." : fair(band) < band.found ? "Landfall expected less damage than was found for gusts like this square's." : "Landfall expected more damage than was found for gusts like this square's.";
    hereBox = `<div class="pf-square"><b class="pf-gust">${gust}<small>mph gusts here</small></b><p><b>${read}</b> ${here.replace(/^<p class="callout">|<\/p>$/g, "")}</p></div>`;
  } else if (here) hereBox = here;
  const bandLab = (r) => (r.to >= 200 ? `${r.from}+` : `${r.from}–${r.to}`);
  return `${other}${head}
    ${hereBox}
    <section class="pf-sec"><h4 class="pf-h">By wind gust (mph)</h4>
      <p class="pf-unit">Each row is the houses that got that gust. The bar and the number on its right are the share really damaged; the dots are the share expected. A dot at the end of its bar means the odds were right.</p>
      ${key}
      ${rows("Share of houses damaged, by wind gust", W.map((r) => dotRow(r, bandLab(r), inBand(r) ? "this square" : `${r.houses.toLocaleString()} houses`, inBand(r), `${lab(r)} mph gusts`)))}
      <p class="gnote"><b>What this means:</b> of all ${E.wind_only.toLocaleString()} houses, ${found.toLocaleString()} had roof damage. Landfall, never shown the place it was checking, expected ${n(tot)} (${tot >= found ? "+" : "−"}${Math.round((100 * Math.abs(tot - found)) / found)}%); Hazus alone expected ${n(F.hazus.expected)}. Landfall is closer than Hazus in ${closer} of ${W.length} gust bands${hzTo ? `, and below ${hzTo} mph Hazus alone expected less than half the damage found` : ""}.${weakText}</p>
      ${numbers(`<table class="sqtable proof bands">${head0("Gust (mph)")}<tbody>${W.map((r) => row(r, `${r.from}–${r.to}`, inBand(r))).join("")}</tbody></table>`)}
    </section>
    <section class="pf-sec"><h4 class="pf-h">Were houses near the storm's center line spared? <span>${spared ? "Somewhat." : "No."}</span></h4>
      <p class="pf-unit">Each row is a distance from the storm's track, in miles.</p>
      ${rows("Share of houses damaged, by miles from the storm's track", E.track_bands.map((r) => dotRow(r, bandLab(r), `${r.houses.toLocaleString()} houses`, false, `${r.to >= 200 ? `${r.from} or more` : `${r.from} to ${r.to}`} miles from the track`)))}
      <p class="gnote"><b>${spared ? "Somewhat." : "No."}</b> ${spared ? "Houses near the path were damaged less often than the rest, though a hurricane's calm eye keeps moving, so they still get the eye wall." : "A hurricane's calm eye keeps moving, so houses near its path still get the eye wall."} Within ${t0.to} miles of the track, ${t0.found.toLocaleString()} of ${t0.houses.toLocaleString()} houses were damaged (${share(t0.found, t0.houses)}, against ${Math.round(100 * all)}% of all the houses); Landfall, not shown the place, expected ${n(fair(t0))}. At every distance, found and expected agree within about ${within(E.track_bands)}%.</p>
      ${numbers(`<table class="sqtable proof bands">${head0("Miles from track")}<tbody>${E.track_bands.map((r) => row(r, bandLab(r), false)).join("")}</tbody></table>`)}
    </section>
    <section class="pf-sec"><h4 class="pf-h">Each place, checked without it</h4>
      ${rows("Share of houses damaged, each surveyed place", F.places.map((r) => dotRow(r, `${esc(r.place)}`, `${esc(r.storm)}, ${r.houses.toLocaleString()} houses`, false, `${r.storm}, ${r.place}`, true)), true)}
      <p class="gnote">Each row is one surveyed place, its odds learned only from the other ${F.places.length - 1}. This is how far off Landfall can be for a storm it has never seen.</p>
      ${numbers(`<table class="sqtable proof">${head0("Storm and place")}<tbody>${F.places.map((r) => row(r, `${esc(r.storm)}, ${esc(r.place)}`, false)).join("")}</tbody></table>`)}
    </section>
    ${idaliaBlock(E.idalia, n)}
    <details class="sqblock pf-method"><summary>How the test was kept fair</summary>
      <p class="gnote">Landfall's hurricane wind odds were checked against <b>${E.wind_only.toLocaleString()}</b> houses that engineers inspected after real hurricanes, where the damage came from wind alone (no storm surge, or water stayed below the floor).</p>
      <p class="gnote"><b>A fair test:</b> Landfall's correction to the standard engineering curves (Hazus) was learned from these same surveys. So that it is not graded on houses it has already seen, each of the ${F.places.length} places above is checked with a correction learned from the other ${F.places.length - 1} places only, as if that storm had never been surveyed.</p>
      <p class="gnote">House by house, a score of how well the odds fit what happened (log loss: lower is better) is ${F.landfall_fair.logloss.toFixed(2)} for Landfall not shown the place and ${F.hazus.logloss.toFixed(2)} for Hazus alone. The site's own odds, which did learn from these houses, score ${F.site_as_is.logloss.toFixed(2)}${fitHelp > 0 ? `, so having seen them makes it look about ${fitHelp}% better than it really is` : ""}. At putting the houses in order, most likely to be damaged first (0.5 is a coin toss, 1 is perfect), ${aucText}.</p>
    </details>
    <details class="sqblock pf-method"><summary>Where the surveys come from</summary>
      <img class="proofmap pf-map" src="/static/img/survey-map.png" alt="Map of the surveyed buildings, colored by wind gust" loading="lazy">
      <table class="sqtable proof"><thead><tr><th>Storm and place</th><th>Buildings</th><th>Gusts (mph)</th></tr></thead><tbody>${E.surveys.map((x) => `<tr><th>${esc(x.storm)}, ${esc(x.place)}</th><td>${x.buildings.toLocaleString()}</td><td>${x.gust_min}–${x.gust_max}</td></tr>`).join("")}</tbody></table>
      <p class="gnote">${[...new Map(E.surveys.map((x) => [x.id, x])).values()].map((x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.survey)} (DesignSafe ${esc(x.id)})</a>`).join(" · ")}. All ${E.buildings.toLocaleString()} buildings, with how each was built and the wind and water it got, are in <a href="https://github.com/harrison0725/landfall/blob/main/eval/research/buildings.csv" target="_blank" rel="noopener">one public table</a>.</p>
      <p class="gnote">Wind at each house is the peak 3-second gust from the NIST/ARA wind map of each storm.</p>
    </details>`;
}
// Idalia 2023: a storm the survey correction never saw, against a FLOOR from FEMA home
// inspections (scripts/build_idalia_check.py): the bar is the fewest homes that must have been
// damaged, so Landfall's dot should sit at or past the bar's end.
function idaliaBlock(I, n) {
  if (!I || !I.bands || !I.bands.length) return "";
  const B = I.bands, pct = (x, h) => (100 * x) / h;
  const top = Math.max(...B.map((r) => Math.max(pct(r.floor, r.homes), pct(r.landfall, r.homes))));
  const scale = Math.max(5, Math.ceil((top * 1.15) / 5) * 5);  // the axis ends at the next 5% past the biggest share
  const W = (x, h) => Math.max(0, Math.min(100, (100 * pct(x, h)) / scale)).toFixed(1);
  const sh = (x, h) => (x <= 0 ? "0%" : pct(x, h) < 0.1 ? "under 0.1%" : `${pct(x, h) < 1 ? pct(x, h).toFixed(1) : Math.round(pct(x, h))}%`);
  const cnt = (x) => (x < 0.5 ? "under 1" : n(x));
  const lab = (r) => `${r.from}–${r.to}`;
  const below = (r) => r.landfall < r.floor;
  const said = (r) => `${r.from} to ${r.to} mph gusts: ${r.homes.toLocaleString()} owner homes. FEMA found at least ${r.floor.toLocaleString()} damaged by wind (${sh(r.floor, r.homes)}). Landfall expected ${cnt(r.landfall)} (${sh(r.landfall, r.homes)}).${below(r) ? " Landfall is under the floor." : ""}`;
  const row = (r) => `<li class="pf-row" title="${esc(said(r))}">
      <span class="pf-lab">${lab(r)}<small>${r.homes.toLocaleString()} homes</small></span>
      <span class="pf-track" aria-hidden="true"><i class="pf-bar pf-floor" style="width:${W(r.floor, r.homes)}%"></i><i class="pf-lf" style="left:${W(r.landfall, r.homes)}%"></i></span>
      <span class="pf-val" aria-hidden="true">${sh(r.floor, r.homes)}</span>
      <span class="pf-sr">${esc(said(r))}</span></li>`;
  const ticks = [0, scale / 2, scale];
  const axis = `<li class="pf-axis" aria-hidden="true"><span></span><span class="pf-ticks">${ticks.map((t) => `<b style="left:${(100 * t) / scale}%">${t}%</b>`).join("")}</span><span></span></li>`;
  const low = B.filter(below), ok = B.filter((r) => !below(r) && r.floor >= 5);
  const sum = (rs, k) => rs.reduce((a, r) => a + r[k], 0);
  const span = (rs) => `${rs[0].from} to ${rs[rs.length - 1].to} mph`;
  const verdict = !low.length ? "Yes." : low.length === B.length ? "No." : "Partly.";
  const okText = ok.length ? `At ${span(ok)}, Landfall expects more damaged homes than this floor (${ok.map((r) => `${n(r.landfall)} against at least ${r.floor.toLocaleString()}`).join("; ")}), as it should. ` : "";
  const lowText = low.length ? `At ${span(low)} it expects fewer: ${cnt(sum(low, "landfall"))} against at least ${sum(low, "floor").toLocaleString()}. That points the same way as the few surveyed houses at 60 to 80 mph above, but it rests on where the line is drawn: with a stricter line (repairs of ${Math.round(100 * I.bar_strict)}% of the value or more) the floor there drops to ${sum(low, "floor_strict").toLocaleString()} and the gap goes away. FEMA's count also takes in trees blown onto homes, and ${Math.round(100 * I.mobile_share_of_floor)}% of it is mobile homes. So this is a hint to confirm, not proof, and the odds are unchanged.` : "";
  return `<section class="pf-sec"><h4 class="pf-h">Idalia 2023, a storm Landfall never learned from: did it expect at least what FEMA found? <span>${verdict}</span></h4>
      <p class="pf-unit">No one surveyed Idalia house by house, so this uses FEMA's own home inspections. A home counts as damaged when FEMA, with no flooding inside, verified repairs of at least ${(100 * I.bar).toFixed(1)}% of the home's value (where moderate damage starts on Landfall's repair scale). Homes whose owners never asked FEMA count as undamaged, so the bar is the <b>fewest</b> homes that must have been damaged: Landfall's dot should sit at or past the end of its bar.</p>
      <p class="pf-key"><span><i class="pf-kbar pf-floor"></i>At least this many damaged (FEMA)</span><span><i class="pf-klf"></i>Landfall expected</span></p>
      <ul class="pf-rows" aria-label="Idalia 2023: share of owner homes damaged by wind, by gust">${B.map(row).join("")}${axis}</ul>
      <p class="gnote"><b>${verdict}</b> ${okText}${lowText}${I.trees ? ` Up to 100 mph the odds include fallen trees, learned from homes rated near Valdosta, Georgia, after this same storm (${I.trees.rated} of ${I.trees.homes.toLocaleString()} homes near the rated ones); none of these Florida homes were in that fit. Without trees Landfall expected ${n(B.filter((r) => r.to <= 80).reduce((a, r) => a + (r.landfall_no_trees || 0), 0))} at 60 to 80 mph.` : ""}</p>
      <details class="pf-more"><summary>Where these numbers come from</summary>
        <p class="gnote">${I.registrations.toLocaleString()} owners of houses and mobile homes asked FEMA for help after Idalia (${esc(I.disaster)}); FEMA inspected ${I.inspected_dry.toLocaleString()} that had no flooding. Half the verified repairs were under $${I.median_repair.toLocaleString()}. Homes per neighborhood (census block group) are from the Census Bureau's American Community Survey, and the wind at each neighborhood from the NIST/ARA Idalia wind map${I.stations ? `, set beside measured gusts: ${I.stations.map((s) => `${esc(s.name)} ${Math.round(s.measured)} mph measured, ${s.map} on the map`).join("; ")}, so the map doesn't run low where FEMA found the damage` : ""}. ${esc(I.why)} The 140+ mph gusts can't be checked with Idalia.</p>
        <table class="sqtable proof bands"><thead><tr><th>Gust (mph)</th><th>Owner homes</th><th>Asked FEMA</th><th>At least damaged</th><th>Stricter line</th><th>Landfall</th></tr></thead><tbody>${B.map((r) => `<tr><th>${lab(r)}</th><td>${r.homes.toLocaleString()}</td><td>${r.asked.toLocaleString()}</td><td>${r.floor.toLocaleString()}</td><td>${r.floor_strict.toLocaleString()}</td><td>${cnt(r.landfall)}</td></tr>`).join("")}</tbody></table>
        <p class="gnote">Every neighborhood's counts are in <a href="https://github.com/harrison0725/landfall/blob/main/eval/research/idalia_fema.csv" target="_blank" rel="noopener">one public table</a> (scripts/build_idalia_check.py).</p>
      </details>
    </section>`;
}
const sqWhatIf = new Set();  // "what if they were built differently" switches that are on
let sqMenu = [];
const BLOCKS = 4;
// a smooth scale, so blocks a few points apart still look different:
// teal at 0%, yellow at 30%, red at 70%, dark red at 100%
const CHANCE_STOPS = [[0, [42, 157, 143]], [0.15, [138, 201, 38]], [0.3, [233, 196, 106]], [0.5, [244, 162, 97]], [0.7, [230, 57, 70]], [1, [128, 15, 47]]];
function chanceColor(c) {
  if (c == null) return "#9a9a9a";
  const v = Math.max(0, Math.min(1, c));
  for (let k = 1; k < CHANCE_STOPS.length; k++) {
    const [x1, c1] = CHANCE_STOPS[k], [x0, c0] = CHANCE_STOPS[k - 1];
    if (v <= x1) { const t = (v - x0) / (x1 - x0); return `rgb(${c0.map((a, i) => Math.round(a + (c1[i] - a) * t)).join(",")})`; }
  }
  return "rgb(128,15,47)";
}
function factorsOf(p) {
  return { age: p.code_era || "year built unknown", construction: (p.material || p.foundation) ? `${p.material || "unknown material"} on ${p.foundation || "unknown foundation"}` : "construction unknown", green: p.green || "green unknown", occupancy: OCC_LABEL[p.occupancy] || "Not a home, or no record" };
}
function mostCommon(list) { const c = {}; let best = null; for (const v of list) { c[v] = (c[v] || 0) + 1; if (!best || c[v] > c[best]) best = v; } return [best, best ? c[best] : 0]; }
function showSquare(ev) {
  const ll = ev.polygon.map(([x, y]) => [y, x]);
  const bounds = L.latLngBounds(ll);
  const [w, s, e, n] = [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()];
  const blocks = {};
  for (const p of ev.points) {
    const i = Math.min(BLOCKS - 1, Math.floor(((p.lon - w) / (e - w)) * BLOCKS)), j = Math.min(BLOCKS - 1, Math.floor(((p.lat - s) / (n - s)) * BLOCKS));
    (blocks[`${i},${j}`] = blocks[`${i},${j}`] || { i, j, pts: [] }).pts.push(p);
  }
  if (ev.scenarios) sqMenu = ev.scenarios;
  if (ev.scenario) sqScenario = ev.scenario;
  if (SQ[ev.square]) squaresLayer.removeLayer(SQ[ev.square].layer);
  sqTab = "now";  // a new estimate always opens on what it would do, not the tab left open before
  const layer = L.layerGroup();
  layer.addLayer(L.polygon(ll, { color: "#ff9f1c", weight: 3, fill: false, interactive: false }));
  const cells = [];
  for (const b of Object.values(blocks)) {
    const bw = w + ((e - w) * b.i) / BLOCKS, bs = s + ((n - s) * b.j) / BLOCKS;
    const bb = [[bs, bw], [bs + (n - s) / BLOCKS, bw + (e - w) / BLOCKS]];
    b.rect = L.rectangle(bb, { color: "#fff", weight: 1, fillOpacity: 0.5 }).addTo(layer);
    b.square = ev.square;
    b.rect.on("mouseover", (e) => { if (sqView !== "blocks") return; b.rect.setStyle({ weight: 3, color: "#ff9f1c" }); showCard(blockCard(b), e.originalEvent); });
    b.rect.on("mousemove", (e) => placeCard(e.originalEvent));
    b.rect.on("mouseout", () => { b.rect.setStyle({ weight: sqView === "blocks" ? 1 : 0.6, color: "#fff" }); hideCard(); });
    b.tag = L.tooltip({ permanent: true, direction: "center", className: "sec-label blk-label", interactive: false }).setLatLng(L.latLngBounds(bb).getCenter());
    layer.addLayer(b.tag);
    cells.push(b);
  }
  const title = L.tooltip({ permanent: true, direction: "top", className: "sec-label sq-label", interactive: false }).setLatLng([n, (w + e) / 2]);
  layer.addLayer(title);
  squaresLayer.addLayer(layer);
  SQ[ev.square] = { ev, layer, cells, stats: {}, bounds, title };
  cellLayer.clearLayers();
  state.groups = null;
  paintSquares();
  sqShown = ev.square;
  showDots();
  sqPanel();
  map.fitBounds(bounds, { padding: [30, 30], maxZoom: 17 });
}
function avgOf(pts, key = "chance_damaged") {
  const ks = pts.filter((p) => p[key] != null);
  return ks.length ? ks.reduce((t, p) => t + p[key], 0) / ks.length : null;
}
// 90% "likely between" range for an expected count: chance from building to
// building plus how far off Landfall was at surveyed hurricane places
// (eval/research; range_sd_log from the server)
function likelyRange(pts, key, sd) {
  const mu = pts.reduce((t, p) => t + (p[key] || 0), 0);
  if (mu < 1) return null;
  const v = pts.reduce((t, p) => t + (p[key] || 0) * (1 - (p[key] || 0)), 0);
  const s = Math.sqrt(sd * sd + v / (mu * mu));
  const lo = Math.floor(mu * Math.exp(-1.645 * s)), hi = Math.min(pts.length, Math.ceil(mu * Math.exp(1.645 * s)));
  return [lo, hi];
}
// each building's chance in the chosen disaster type and category
function applyScenario(sq) {
  const ev = sq.ev;
  for (const p of ev.points) {
    const c = ev.classes && ev.classes[p.cls];
    if (c && sqScenario && c.odds[sqScenario]) { p.chance_damaged = c.odds[sqScenario][0]; p.chance_severe = c.odds[sqScenario][1]; p.repair = c.odds[sqScenario][2] ?? null; p.flooded = c.odds[sqScenario][3] ?? null; p.dollars = p.repair != null && p.value ? p.repair * p.value : null; p.water_repair = c.odds[sqScenario][4] ?? null; p.measured = (c.measured || {})[sqScenario] || null; }
  }
  for (const b of sq.cells) { b.avg = avgOf(b.pts); b.val = avgOf(b.pts, METRIC[sqColorBy] || "chance_damaged"); }
  const sum = (pts, f) => pts.reduce((t, p) => t + (f(p) || 0), 0);
  for (const b of sq.cells) b.dollars = sum(b.pts, (p) => p.dollars);
  const hasRepair = ev.points.some((p) => p.repair != null);
  sq.stats = {
    buildings: ev.points.length, avg: avgOf(ev.points), severe: avgOf(ev.points, "chance_severe"), repair: avgOf(ev.points, "repair"),
    damaged: sum(ev.points, (p) => p.chance_damaged), bad: sum(ev.points, (p) => p.chance_severe),
    wet: ev.points.some((p) => p.flooded != null) ? sum(ev.points, (p) => p.flooded) : null,
    dollars: hasRepair ? sum(ev.points, (p) => p.dollars) : null, value: sum(ev.points, (p) => p.value),
    // interior water repairs (drywall, insulation, wood panels): inside the repair total, not counted as damage
    waterDollars: ev.points.some((p) => p.water_repair != null) ? sum(ev.points, (p) => (p.water_repair && p.value ? p.water_repair * p.value : 0)) : null,
    noValue: ev.points.filter((p) => !p.value).length,
  };
  const rsd = ev.range_sd_log ? (String(sqScenario).startsWith("hurricane") ? ev.range_sd_log.hurricane : ev.range_sd_log.other) : null;
  if (rsd != null) {
    sq.stats.damagedRange = likelyRange(ev.points, "chance_damaged", rsd);
    sq.stats.badRange = likelyRange(ev.points, "chance_severe", rsd);
  }
  sq.title.setContent(`${esc(ev.square)}: ${sq.stats.avg == null ? `${sq.stats.buildings.toLocaleString()} buildings` : `about ${Math.round(sq.stats.damaged).toLocaleString()} of ${sq.stats.buildings.toLocaleString()} damaged`}${sq.stats.dollars != null ? `, ${money(sq.stats.dollars)} repairs` : ""}`);
}
// a dollar total that may be tiny: "$0" only when it is really nothing, else "Under $500" (never "$0" beside real repairs)
function smallMoney(v) { return !(v > 0) ? "$0" : v < 500 ? "Under $500" : money(v); }
// $48.2M, $950K, $12K
function money(v) {
  if (v == null) return "–";
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)}M`;
  if (v >= 1e3) return `$${Math.round(v / 1e3)}K`;
  return `$${Math.round(v)}`;
}
const pct = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
// a chance in words-friendly form: never "0%" for a real but small chance
const pctOf = (v) => (v == null ? "–" : v < 0.0005 ? "0%" : v < 0.01 ? "under 1%" : Math.round(v * 100) + "%");
function scenarioParts() {
  const [t, c] = (sqScenario || ":").split(":");
  const type = sqMenu.find((x) => x.type === t);
  const cat = type && type.categories.find((x) => x.id === c);
  return { t, c, type, cat };
}
function paintSquares() {
  for (const sq of Object.values(SQ)) applyScenario(sq);
  for (const sq of Object.values(SQ)) {
    for (const b of sq.cells) {
      let color, text;
      const n = b.pts.length;
      if (isMetric(sqColorBy)) {
        color = chanceColor(b.val);
        text = b.val == null ? "–" : sqColorBy === "loss" ? money(b.dollars) : `${pctOf(b.val)}`;
      } else {
        const [v, c] = mostCommon(b.pts.map((p) => factorsOf(p)[sqColorBy]));
        color = groupColor(v);
        text = `${Math.round((100 * c) / n)}%`;
      }
      const blocks = sqView === "blocks";
      b.rect.setStyle({ fillColor: color, fillOpacity: blocks ? 0.5 : 0, weight: blocks ? 1 : 0.6, opacity: blocks ? 1 : 0.5 });
      const re = b.rect.getElement && b.rect.getElement();
      if (re) re.style.pointerEvents = blocks ? "" : "none";  // let hovers reach the dots
      b.tag.setContent(`${text}<small>${n}</small>`);
      const el = b.tag.getElement && b.tag.getElement();
      if (el) el.style.display = blocks ? "" : "none";
    }
  }
}
const groupColorMap = {};
function groupColor(v) {
  if (!(v in groupColorMap)) groupColorMap[v] = GROUP_COLORS[Object.keys(groupColorMap).length % (GROUP_COLORS.length - 1)];
  return groupColorMap[v];
}
// what a building is used for, from the structure inventory's occupancy code
const USE = { RES1: "House", RES2: "Manufactured home", RES3: "Apartment building", RES4: "Hotel", RES5: "Group housing", RES6: "Nursing home", COM: "Business", IND: "Industrial building", AGR: "Farm building", REL: "Church", GOV: "Government building", EDU: "School" };
function useOf(p) {
  const o = (p.occtype || "").toUpperCase();
  return USE[o.slice(0, 4)] || USE[o.slice(0, 3)] || "Building";
}
// plain-language meanings of the terms on the map, for people who don't know them
const TERMS = {
  era: {
    "before flood-elevation rules (pre-1975)": "Built before the federal flood program (1970s) required raised floors in flood zones; usually built at ground level.",
    "after flood-elevation rules, before the Florida Building Code (1975-2001)": "Floors raised in flood zones, but built before Florida's stronger statewide code that followed Hurricane Andrew.",
    "after flood-elevation rules (1975 or later)": "Built after the federal flood program required raised floors in flood zones.",
    "Florida Building Code (2002 or later)": "Built under Florida's statewide code from after Hurricane Andrew: stronger roof ties and nailing, and protected windows near the coast.",
    "before California's wildfire building rules (pre-2008)": "Built before California required fire-resistant roofs, vents and siding near wildlands.",
    "California wildfire building rules (2008 or later)": "Built with California's fire-resistant roofs, ember-proof vents and siding rules.",
    "before modern seismic codes (pre-1976)": "Built before codes required buildings to resist earthquake shaking.",
    "modern seismic code (1976-1996)": "Built after earthquake design became required (1976 code).",
    "post-Northridge seismic code (1997 or later)": "Built under the stronger earthquake rules written after the 1994 Northridge quake.",
    "before Myanmar's national building code (pre-2012)": "Built before Myanmar had a national building code.",
    "Myanmar national building code (2012 or later)": "Built under Myanmar's national building code (2012).",
    "year built unknown": "No year built on record, so the building code it followed is unknown.",
  },
  foundation: {
    slab: "Sits on a concrete pad on the ground.", crawlspace: "Raised a little, with a short crawl space under the floor.",
    piers: "Raised on short posts or blocks.", piles: "Raised high on posts driven deep into the ground.",
    "solid wall": "Raised on solid walls around a ground-level space.", fill: "Built on a raised mound of packed soil.", basement: "Has a basement below ground.",
  },
  material: {
    "wood frame": "Walls framed with wood.", masonry: "Walls of brick or concrete block.", concrete: "Walls of poured concrete.",
    steel: "Steel frame.", "manufactured (mobile) home": "A factory-built home, set on site.",
  },
  green: {
    "mostly trees": "Mostly trees around it, which can block wind or fall on it.",
    "some trees or lawn": "Some trees or lawn around it.",
    "little green (pavement, sand, water or bare ground)": "Little around it to slow the wind.",
  },
  zone: (z) => (/^V/i.test(z) ? "FEMA's highest flood risk: coastal flooding with waves." : /^A/i.test(z) ? "FEMA high flood risk: about a 1% chance of flooding each year." : /^X/i.test(z) ? "FEMA moderate or low flood risk." : ""),
};
function meaning(kind, v) {
  if (!v) return "";
  const m = TERMS[kind];
  return (typeof m === "function" ? m(v) : m[v]) || "";
}
// a hover card for one quarter-mile block: what could happen there, then
// what its buildings are like
function blockCard(b) {
  const { t, c, type, cat } = scenarioParts();
  const pts = b.pts, n = pts.length;
  const sum = (f) => pts.reduce((a, p) => a + (f(p) || 0), 0);
  const bar = (v) => `<span class="tbar"><i style="width:${Math.max(2, Math.round((v || 0) * 100))}%;background:${chanceColor(v)}"></i></span>`;
  const row = (label, v) => `<div class="trow"><span>${label}</span>${bar(v)}<b>${pctOf(v)}</b></div>`;
  const howMany = (v, what) => (v < 0.05 ? `None of the ${n} buildings are expected to ${what}.` : v < 1 ? `Fewer than one of the ${n} buildings is expected to ${what}.` : `About <b>${Math.round(v)}</b> of the ${n} buildings will likely ${what}.`);
  let odds;
  if (b.avg == null) odds = `<p class="tnote">No odds for this disaster here yet.</p>`;
  else {
    const bs = avgOf(pts, "chance_severe"), wet = avgOf(pts, "flooded"), rep = avgOf(pts, "repair");
    odds = `<p class="tline">${howMany(sum((p) => p.chance_damaged), "be damaged")}</p>`
      + `<p class="tnote">Average chance for each building:</p>`
      + row("Damage", b.avg) + (bs != null ? row("Bad damage", bs) : "") + (wet != null && wet > 0 ? row("Water inside", wet) : "");
    if (rep != null) {
      const val = sum((p) => p.value);
      odds += `<div class="tmoney">Likely repairs: <b>${smallMoney(b.dollars)}</b>${val ? ` <span>of ${money(val)} to rebuild them all</span>` : ""}</div>`;
    }
    if (t === "hurricane") {
      const ci = ["cat1", "cat2", "cat3", "cat4", "cat5"].indexOf(c);
      const ft = pts.map((p) => (p.surge ? p.surge[ci] : 0)).filter((x) => x).sort((a, b2) => a - b2);
      if (ft.length) odds += `<p class="tnote">Storm surge reaches ${ft.length} of the ${n} buildings, typically ${ft[ft.length >> 1]} ft deep (worst case for this strength). Water inside is flooding, not damage.</p>`;
    }
  }
  // the most common kinds of building here, with what they mean
  const kinds = [["Building code era", "age", "era"], ["How they're built", "construction", null], ["Green around them", "green", "green"]].map(([label, key, kind]) => {
    const counts = {};
    for (const p of pts) { const v = factorsOf(p)[key]; counts[v] = (counts[v] || 0) + 1; }
    const top = Object.entries(counts).sort((x, y) => y[1] - x[1]).slice(0, 2);
    const lines = top.map(([v, k], idx) => {
      const why = idx > 0 ? "" : kind ? meaning(kind, v) : v.split(" on ").map((x, i) => meaning(i ? "foundation" : "material", x)).filter(Boolean).join(" ");
      return `<div class="tkind"><b>${Math.round((100 * k) / n)}%</b><span>${esc(v)}${why ? `<small>${esc(why)}</small>` : ""}</span></div>`;
    }).join("");
    return `<div class="tkhead">${label}</div>${lines}`;
  }).join("");
  return `<div class="tcard wide">
    <div class="ttitle">Block in ${esc(b.square)} · ${n} building${n === 1 ? "" : "s"}</div>
    <div class="tsub">If ${cat ? `a ${esc(cat.label)} ${esc(type.name.toLowerCase().replace(/ \(.*\)/, ""))}` : "this disaster"} hits</div>
    ${odds}
    <div class="tsub">What the buildings are like</div>
    ${kinds}
    <p class="tnote">A block is about a quarter mile on each side. Switch to "Each building" to see every building.</p>
  </div>`;
}
const OCC_LABEL = { owner: "Owner lives here", apartments: "Apartment building", rental: "Vacation rental", other: "Second home or rental", vacant: "Possibly vacant" };
const OCC_MEANS = {
  owner: "The owner claims it as their main home (homestead exemption on the tax roll).",
  apartments: "Renters live here year-round: the tax roll lists it as apartments (multi-family).",
  rental: "Licensed by the state as a vacation rental: kept up for guests, often empty between stays.",
  other: "Not the owner's main home and not a licensed vacation rental: a second home, a long-term rental, or empty.",
  vacant: "Not the owner's main home, not a licensed rental, and the street photo shows neglect or no signs of use.",
  "Not a home, or no record": "A business or other building, or no tax-roll record matched it.",
};
const SIGN_NAME = { overgrowth: "overgrown", openings: "boarded or broken windows", roof: "worn roof", walls: "worn walls", structure: "sagging", debris: "junk in the yard" };
function monthYear(d) {
  if (!d) return "";
  const [y, m] = d.split("-");
  return `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(m) - 1] || ""} ${y}`.trim();
}
// what the street photo showed about upkeep, and whether it looks lived in
function upkeepFacts(p, fact) {
  const u = p.upkeep;
  if (!u) return "";
  if (u.points == null) return fact("Upkeep", "can't tell", `street photo ${monthYear(u.photo_date)}`, "The photo doesn't show the building clearly, or shows fresh storm damage.");
  const signs = u.signs.filter((s) => s !== "openings").map((s) => SIGN_NAME[s] || s);
  const word = { good: "Good", fair: "Fair", poor: "Poor", derelict: "Falling apart" }[u.condition] || u.condition;
  const why = u.points >= 2 ? "Run-down buildings were damaged more often in hurricanes, so its odds are raised." : u.points === 0 ? "Well kept, so its hurricane odds are a little lower." : "";
  const vac = { yes: "Looks vacant", maybe: "Maybe vacant", no: "Looks lived in or used" }[u.looks_vacant];
  const ROOF = { hip: "Hip (slopes on all four sides)", gable: "Gable (flat triangle walls at the ends)", "hip and gable": "Hip and gable", complex: "Complex", flat: "Flat" };
  const roofWhy = p.roof_shape === "hip" ? "Hip roofs had 0.66x the odds of roof damage of gable roofs at the same wind. " : p.roof_shape === "gable" ? "Gable roofs were damaged more often than hip roofs at the same wind. " : "";
  const coverWhy = p.roof_cover === "metal" ? "Metal roofs: 0.68x the odds of damage of shingles." : p.roof_cover === "tile" ? "Tile roofs: 0.28x the odds of damage of shingles." : "";
  const roofRow = u.roof_shape || u.roof_cover ? fact("Roof", [ROOF[u.roof_shape] || u.roof_shape, u.roof_cover].filter(Boolean).join(", "), "AI, street photo", (roofWhy + coverWhy).trim()) : "";
  return roofRow + fact("Upkeep", `${word}${signs.length ? ` (${signs.join(", ")})` : ""}`, "AI", why)
    + fact("Lived in?", vac, "AI", u.looks_vacant === "no" && u.lived_in.length ? u.lived_in.join(", ") : u.looks_vacant !== "no" ? "A guess from the photo, not a utility or mail record." : "");
}
// what the county property appraiser's record says (street-survey areas, landfall/survey.py)
const title1 = (s) => (s ? s.charAt(0) + s.slice(1).toLowerCase() : s);
function roofAgeText(c) {
  if (c.roof_years_old == null) return { v: "unknown", why: c.roof_basis ? title1(c.roof_basis) + "." : "" };
  const v = c.roof_years_old <= 1 ? `new (${c.roof_year})` : `${c.roof_years_old} years (${c.roof_year})`;
  const why = (c.roof_basis === "re-roof permit" ? "Dated by the last re-roof permit." : "Built then, with no re-roof permit since.")
    + " Roof age isn't in the damage odds yet: the Gainesville street survey is meant to test whether it matters.";
  return { v, why };
}
function countyFacts(c, fact) {
  if (!c) return "";
  const age = roofAgeText(c);
  const st = c.street;
  const ROOF = { hip: "hip", gable: "gable", "hip and gable": "hip and gable", complex: "complex", flat: "flat" };
  const streetRow = st && st.visible
    ? fact("Street photo", [st.material, st.stories ? `${st.stories} stor${st.stories === 1 ? "y" : "ies"}` : "", st.roof_shape ? `${ROOF[st.roof_shape] || st.roof_shape} roof` : "", st.roof_cover, st.roof_condition ? `roof ${st.roof_condition}` : ""].filter(Boolean).join(", "), `AI${st.photo_date ? `, ${monthYear(st.photo_date)}` : ""}`, [st.evidence, st.source ? `Photo: ${st.source}.` : ""].filter(Boolean).join(" "))
    : "";
  return `<div class="tsub">County record</div>`
    + fact("Built", c.year_built ? `${c.year_built}${c.effective_year && c.effective_year !== c.year_built ? ` (updated to about ${c.effective_year})` : ""}` : "", "", c.effective_year && c.effective_year !== c.year_built ? "The effective year is the appraiser's judgment of how new it is after remodels." : "")
    + fact("Outside walls", c.walls || "not described", "", c.walls && /brick|stone/.test(c.walls) && !/cement/.test(c.walls) ? "Brick or stone can be a veneer on a wood frame, so the structure stays unknown until a street photo shows it." : !c.walls ? "The record gives a grade, not a material." : "")
    + fact("Roofing", [c.roofing, c.roof_type && c.roof_type !== "gable or hip" ? c.roof_type : ""].filter(Boolean).join(", "), "", c.roof_type === "gable or hip" ? "The county doesn't say which: hip roofs fare better in wind, and a street photo can tell." : "")
    + fact("Roof age", age.v, "", age.why)
    + fact("Heated area", c.heated_sqft ? `${Number(c.heated_sqft).toLocaleString()} sq ft` : "", "", "")
    + streetRow;
}
// a hover card for one building: what could happen, then what we know about it
function buildingCard(p) {
  const { t, c, type, cat } = scenarioParts();
  const bar = (v) => `<span class="tbar"><i style="width:${Math.max(2, Math.round((v || 0) * 100))}%;background:${chanceColor(v)}"></i></span>`;
  const row = (label, v, extra = "") => `<div class="trow"><span>${label}</span>${bar(v)}<b>${pctOf(v)}</b>${extra}</div>`;
  const m = p.measured;
  const stories = p.stories ? `${p.stories} stor${p.stories === 1 ? "y" : "ies"}` : "";
  const title = [p.material ? p.material.charAt(0).toUpperCase() + p.material.slice(1) : null, useOf(p).toLowerCase()].filter(Boolean).join(" ");
  const ft = t === "hurricane" && p.surge ? p.surge[["cat1", "cat2", "cat3", "cat4", "cat5"].indexOf(c)] : 0;
  let odds;
  if (p.chance_damaged == null) odds = `<p class="tnote">No odds for this disaster here yet.</p>`;
  else {
    odds = `<p class="tnote">Damage: more than light damage. Bad damage: major damage to the roof, walls or foundation, or destroyed.</p>` + row("Damage", p.chance_damaged) + (p.chance_severe != null ? row("Bad damage", p.chance_severe) : "")
      + (p.flooded != null && (p.flooded > 0 || ft) ? row("Water inside", p.flooded) : "");
    if (m) odds += `<p class="tnote">From ${m[2]} similar buildings in a past disaster; the true chance is likely between ${Math.round(m[0] * 100)}% and ${Math.round(m[1] * 100)}%.</p>`;
    if (p.repair != null) odds += `<div class="tmoney">Likely repairs: <b>${p.value ? money(p.dollars) : pctOf(p.repair) + " of its value"}</b>${p.value ? ` <span>of ${money(p.value)} to rebuild</span>` : ""}</div>`;
    if (ft) odds += `<p class="tnote">Storm surge here: about ${ft} ft of water above the ground (worst case for this strength).</p>`;
    if (p.flooded != null && p.flooded > 0) odds += `<p class="tnote">Water inside is flooding; it isn't counted as damage.</p>`;
  }
  const fact = (k, v, src, why) => (v ? `<div class="tfact"><span>${k}</span><b>${esc(String(v))}${src ? ` <em>· ${esc(src)}</em>` : ""}${why ? `<small>${esc(why)}</small>` : ""}</b></div>` : "");
  return `<div class="tcard">
    <div class="ttitle">${esc(title)}${stories ? ` · ${stories}` : ""}</div>
    ${p.address || (p.county && p.county.address) ? `<div class="taddr">${esc(p.address || p.county.address)}</div>` : ""}
    <div class="tsub">If ${cat ? `a ${esc(cat.label)} ${esc(type.name.toLowerCase().replace(/ \(.*\)/, ""))}` : "this disaster"} hits</div>
    ${odds}
    <div class="tsub">About this building</div>
    ${fact("Built", p.year_built ? `${p.year_built}` : "year unknown", (p.year_source || "").replace("structure inventory (median year for the block)", "block's median year"))}
    ${fact("Building code era", p.code_era || "unknown", "", meaning("era", p.code_era || "year built unknown"))}
    ${fact("Walls", p.material || "unknown", "", meaning("material", p.material))}
    ${fact("Foundation", p.foundation || "unknown", "", meaning("foundation", p.foundation))}
    ${fact("Around it", p.green, "", meaning("green", p.green))}
    ${p.tree_cover != null && (!type || type.type === "hurricane") ? fact("Tree cover", `${Math.round(p.tree_cover)}%`, "US Forest Service map", treeMeaning(p.tree_cover)) : ""}
    ${p.spacing ? fact("Next building", p.spacing.replace(" to the next building", ""), "structure inventory", "Fire jumps from house to house: in the 2025 Los Angeles fires, buildings 20 m or more from the next one were damaged 44% of the time, closer ones 62%. Wildfire odds match on it.") : ""}
    ${fact("Flood zone", p.flood_zone && p.flood_zone !== "NaN" ? p.flood_zone : "", "", meaning("zone", p.flood_zone))}
    ${p.occupancy ? fact("Who uses it", OCC_LABEL[p.occupancy] + (p.occupancy === "apartments" && p.res_units > 1 ? ` · ${p.res_units.toLocaleString()} units` : ""), p.occupancy === "rental" ? "state license" : p.occupancy === "owner" || p.occupancy === "apartments" ? (p.homestead == null ? "structure inventory" : "tax roll") : "tax roll + photo", OCC_MEANS[p.occupancy]) : ""}
    ${upkeepFacts(p, fact)}
    ${countyFacts(p.county, fact)}
    <p class="tnote">${p.county ? "Year built, walls, stories and flood zone from the county property appraiser and FEMA's current flood map; foundation from the national structure inventory" : "Walls, foundation and flood zone from the national structure inventory"}; green around it from today's satellite photo${p.tree_cover != null ? "; tree cover from the US Forest Service's tree canopy map" : ""}.${p.upkeep ? ` Upkeep is the AI's read of a street photo from ${monthYear(p.upkeep.photo_date)}.` : ""}</p>
  </div>`;
}
// fallen trees: the share of ground under tree crowns raises the chance of damage at 48-100 mph
// gusts (hazards.tree_chance; fit on homes rated after Idalia near Valdosta)
function treeMeaning(c) {
  const lvl = c >= 60 ? "Heavy" : c >= 25 ? "Some" : "Light";
  return `${lvl} tree cover. Falling trees damage even well-built homes at 48-100 mph gusts: after Idalia near Valdosta, homes under heavy cover (over 60%) were damaged about 3 times as often as homes under light cover (under 10%). Landfall counts that in.`;
}
// the building card floats above everything (map controls and panels too),
// beside the pointer, flipped and clamped so it always stays on screen
const bldCard = document.createElement("div");
bldCard.className = "bldcard";
bldCard.hidden = true;
document.body.appendChild(bldCard);
function placeCard(ev) {
  if (bldCard.hidden || !ev) return;
  const w = bldCard.offsetWidth, h = bldCard.offsetHeight, gap = 16;
  let x = ev.clientX + gap, y = ev.clientY - h / 2;
  if (x + w > window.innerWidth - 8) x = ev.clientX - gap - w;
  y = Math.max(8, Math.min(y, window.innerHeight - h - 8));
  bldCard.style.left = `${Math.max(8, x)}px`;
  bldCard.style.top = `${y}px`;
}
function showCard(html, ev) { bldCard.innerHTML = html; bldCard.hidden = false; placeCard(ev); }
function hideCard() { bldCard.hidden = true; }
function showDots() {
  hideCard();
  groupPoints.clearLayers();
  if (sqView !== "buildings") return;
  for (const sq of Object.values(SQ)) for (const p of sq.ev.points) {
    const f = factorsOf(p);
    const fill = isMetric(sqColorBy) ? chanceColor(metricOf(p)) : groupColor(f[sqColorBy]);
    const dot = L.circleMarker([p.lat, p.lon], { renderer: pointRenderer, radius: 4.5, weight: 1, color: "#111", fillOpacity: 0.95, fillColor: fill });
    dot.on("mouseover", (e) => { dot.setStyle({ radius: 8, weight: 2.5, color: "#fff" }).bringToFront(); showCard(buildingCard(p), e.originalEvent); });
    dot.on("mousemove", (e) => placeCard(e.originalEvent));
    dot.on("mouseout", () => { dot.setStyle({ radius: 4.5, weight: 1, color: "#111" }); hideCard(); });
    dot.addTo(groupPoints);
  }
}
// "Strengthen first" tab: the blocks where a survey-backed retrofit spares the most repair dollars
// per building changed (server: landfall/strengthen.py), for the chosen hurricane category
let sfPinned = null;  // "square|i,j" of the block clicked in the list, kept highlighted on the map
function sfCell(key) {
  const [sq, ij] = key.split("|");
  const [i, j] = ij.split(",").map(Number);
  return SQ[sq] && SQ[sq].cells.find((b) => b.i === i && b.j === j);
}
function sfMark(key, on) {
  const b = key && sfCell(key);
  if (!b) return;
  if (on) b.rect.setStyle({ weight: 4, color: "#ff9f1c" }).bringToFront();
  else b.rect.setStyle({ weight: sqView === "blocks" ? 1 : 0.6, color: "#fff" });
}
function sfDollars(v) {
  if (v < 1000) return "under $1,000";
  const k = Math.pow(10, Math.max(3, Math.floor(Math.log10(v)) - 1));  // two figures: $310,000, $1,200,000
  return `$${(Math.round(v / k) * k).toLocaleString()}`;
}
// "about $310,000", or "under $1,000" (never "about under $1,000")
function sfAbout(v) { return v < 1000 ? "under $1,000" : `about ${sfDollars(v)}`; }
function sfCount(v) { return v < 1 ? "fewer than one" : `about ${Math.round(v).toLocaleString()}`; }
function strengthenBlock(sqs, curT, curC) {
  const withSf = sqs.filter(([, sq]) => sq.ev.strengthen);
  if (!withSf.length) return `<p class="gnote">Not available for this square.</p>`;
  const cid = curT === "hurricane" ? curC : "cat3";
  const hur = sqMenu.find((x) => x.type === "hurricane");
  const catName = ((hur && hur.categories.find((x) => x.id === cid)) || { label: "Category 3" }).label;
  const R = Object.fromEntries(withSf[0][1].ev.strengthen.retrofits.map((r) => [r.id, r]));
  const tag = { surveyed: "measured in surveys", curves: "flood damage curves, not field-checked", model: "model only, not field-checked" };
  const badge = { surveyed: "Surveys", curves: "Flood curves", model: "Model only" };
  const what = (r, b) => {
    const n = Math.max(1, Math.round(r.buildings_changed)), est = r.estimated, N = b.buildings;
    // "about 3 of its buildings", "all 20 of its buildings", "its one building", "1 of its 4 buildings"
    const of = est ? `about ${n.toLocaleString()} of its buildings` : n === N ? (N === 1 ? "its one building" : `all ${n.toLocaleString()} of its buildings`) : `${n.toLocaleString()} of its ${N.toLocaleString()} buildings`;
    const on = { hip: est ? `Hip roofs on ${of} that likely have gable roofs` : `Hip roofs on ${of}, which have gable roofs`,
      code: `Rebuilding ${of} from before 2002${est ? " (counting some of unknown age)" : ""} to today's code`,
      raised: `Raising the floors 3 ft on ${of} that surge reaches`,
      shutters: `Storm shutters on ${of}` }[r.id];
    const spare = Math.abs(r.damaged_avoided) < 0.05 ? "would barely change how many are damaged" : r.damaged_avoided < 0 ? `would leave ${sfCount(-r.damaged_avoided)} more damaged` : `would likely spare ${sfCount(r.damaged_avoided)} from damage`;
    return `${on} ${spare} and save ${sfAbout(r.dollars_avoided)} in repairs (${sfDollars(Math.max(0, r.dollars_avoided_per_building))} for each building changed).`;
  };
  // the rows each block card shows: survey-backed changes best first, then the model-only one greyed
  const rowsOf = (b) => {
    const ranked = b.retrofits.filter((r) => r.ranked && r.dollars_avoided > 0 && r.buildings_changed >= 0.5).sort((x, y) => y.dollars_avoided_per_building - x.dollars_avoided_per_building);
    const sh = b.retrofits.find((r) => !r.ranked && r.dollars_avoided > 0);
    return sh ? [...ranked, sh] : ranked;
  };
  const tops = withSf.map(([k, sq]) => [k, (sq.ev.strengthen.categories[cid] || []).slice(0, 5)]);
  // one shared scale for every bar in the tab, so bars compare across blocks
  const scale = Math.max(1, ...tops.flatMap(([, top]) => top.flatMap((b) => rowsOf(b).map((r) => r.dollars_avoided_per_building))));
  const row = (r, b) => {
    const kind = R[r.id].evidence_kind, w = Math.max(2, (100 * r.dollars_avoided_per_building) / scale);
    return `<li class="sf-row${r.ranked ? "" : " sf-off"}">
        <div class="sf-rhead"><span class="sf-name">${esc(R[r.id].label)}</span><span class="sf-ev sf-ev-${esc(kind)}" title="Evidence: ${esc(tag[kind])}">${badge[kind]}${r.ranked ? "" : ", not ranked"}</span></div>
        <div class="sf-bar" aria-hidden="true"><span class="sf-track"><i style="width:${w.toFixed(1)}%"></i></span><b>${sfDollars(r.dollars_avoided_per_building)} each</b></div>
        <p class="sf-words">${what(r, b)} Evidence: ${esc(tag[kind])}${r.ranked ? "" : ", so not used to rank"}.</p>
      </li>`;
  };
  const lists = tops.map(([k, top]) => {
    const name = withSf.length > 1 ? `<p class="sf-sq">${esc(k)}</p>` : "";
    if (!top.length) return `${name}<p class="gnote">None of the changes the evidence backs (hip roofs, today's code, floors 3 ft higher) would save repairs here in a ${esc(catName)}.</p>`;
    const items = top.map((b, idx) => {
      const key = `${k}|${b.i},${b.j}`;
      const dmg = b.damaged < 0.05 ? "none likely damaged" : `${sfCount(b.damaged)} likely damaged`;
      const rows = rowsOf(b);
      return `<li class="sf-card${idx === 0 ? " sf-first" : ""}${sfPinned === key ? " on" : ""}" data-sf="${esc(key)}" tabindex="0" title="Show this block on the map">
        <div class="sf-head">
          <span class="sf-num" aria-hidden="true">${idx + 1}</span>
          <div class="sf-who"><b>Block ${idx + 1}${idx === 0 ? `<span class="sf-tag">Fix first</span>` : ""}</b><span>${esc(b.where)}</span></div>
          <div class="sf-cost"><b>${b.dollars > 0 ? sfDollars(b.dollars) : "No cost on record"}</b><span>likely repairs</span></div>
        </div>
        <p class="sf-sub">${b.buildings.toLocaleString()} building${b.buildings === 1 ? "" : "s"}, ${dmg} in a ${esc(catName)}.</p>
        ${rows.length ? `<ul class="sf-rows">${rows.map((r) => row(r, b)).join("")}</ul>` : ""}
      </li>`;
    }).join("");
    return `${name}<ol class="sf-list">${items}</ol>`;
  }).join("");
  return `<div class="sf-intro"><p class="gnote">Where fixing buildings ahead of time would save the most, if a <b>${esc(catName)}</b> hurricane hits${curT === "hurricane" ? "" : " (pick Hurricane on the first tab to change the strength)"}. Blocks are ranked by repair dollars saved for each building changed, by the best change the evidence backs, so a block where each fix saves more comes first even if a bigger block would save more in all. Most of the money saved comes from lighter damage, not fewer damaged buildings: where surge reaches, or in a strong storm, a building still counts as damaged but needs far less repair, so a change can save a lot while sparing few buildings.</p>
      <p class="sf-key"><span class="sf-keybar" aria-hidden="true"><i></i></span>Bars show repair dollars saved for each building changed, on one scale for every block. Numbers match the badges on the map; hover or tap a block to outline it and read it in full.</p></div>
    ${lists}
    <details class="sqblock"><summary>Evidence for each change</summary>
      ${["hip", "code", "raised", "shutters"].filter((id) => R[id]).map((id) => `<p class="gnote"><b>${esc(R[id].label)}</b> <span class="sf-ev sf-ev-${esc(R[id].evidence_kind)}">${badge[R[id].evidence_kind]}</span>: ${esc(R[id].evidence)}</p>`).join("")}
      <p class="gnote">${esc(withSf[0][1].ev.strengthen.means)}</p>
      <p class="gnote">These are expected values from damage curves, not a forecast, and each change is counted alone. Where storm surge wrecks most buildings, roof changes save little.</p>
    </details>`;
}
// numbered badges on the map for the ranked blocks, shown while the Strengthen first tab is open
const sfBadges = L.layerGroup();
function sfShowBadges(panel) {
  sfBadges.clearLayers();
  const seen = {};
  panel.querySelectorAll("li[data-sf]").forEach((el) => {
    const key = el.dataset.sf, b = sfCell(key), sq = key.split("|")[0];
    if (!b) return;
    seen[sq] = (seen[sq] || 0) + 1;
    const nw = b.rect.getBounds().getNorthWest();
    const m = L.marker(nw, { icon: L.divIcon({ className: "sf-pin", html: `<span${seen[sq] === 1 ? ' class="first"' : ""}>${seen[sq]}</span>`, iconSize: [22, 22], iconAnchor: [-3, -3] }), keyboard: false, title: `Block ${seen[sq]}` });
    m.on("mouseover", () => sfMark(key, true));
    m.on("mouseout", () => { if (sfPinned !== key) sfMark(key, false); });
    m.on("click", () => el.click());
    m.addTo(sfBadges);
  });
  if (!map.hasLayer(sfBadges)) sfBadges.addTo(map);
}
function sfHideBadges() { sfBadges.clearLayers(); if (map.hasLayer(sfBadges)) map.removeLayer(sfBadges); }
function bindStrengthen(panel) {
  panel.querySelectorAll("li[data-sf]").forEach((el) => {
    const key = el.dataset.sf;
    el.addEventListener("mouseenter", () => sfMark(key, true));
    el.addEventListener("mouseleave", () => { if (sfPinned !== key) sfMark(key, false); });
    const pin = () => {
      const was = sfPinned;
      sfPinned = was === key ? null : key;
      if (was) sfMark(was, false);
      if (sfPinned) { sfMark(key, true); const b = sfCell(key); if (b) map.panTo(b.rect.getBounds().getCenter()); }
      panel.querySelectorAll("li[data-sf]").forEach((x) => x.classList.toggle("on", x.dataset.sf === sfPinned));
    };
    el.addEventListener("click", pin);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pin(); } });
  });
  if (sfPinned) sfMark(sfPinned, true);
  sfShowBadges(panel);
}
function sqPanel() {
  const panel = $("groups");
  panel.hidden = false;
  const { t: curT, c: curC, type: curType, cat: curCat } = scenarioParts();
  const typeOpts = sqMenu.map((x) => `<option value="${esc(x.type)}"${x.type === curT ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  const catOpts = curType ? curType.categories.map((x) => `<option value="${esc(x.id)}"${x.id === curC ? " selected" : ""}>${esc(x.label)}</option>`).join("") : "";
  const measured = curType && curType.categories.every((x) => x.intensity == null);
  const where = !curType ? "past disasters" : measured ? `look-alike buildings inspected after a real disaster (${esc(curType.note.replace(/^measured: /, ""))})` : esc(curType.source || "damage curves");
  const strength = curType && !measured && curCat && curCat.intensity != null && curCat.unit !== "ft of water above the ground" ? `About ${curCat.intensity} ${esc(curCat.unit)}${curT === "hurricane" ? " at landfall" : ""}. ` : "";
  const sqs = Object.entries(SQ);
  const n0 = (v) => Math.round(v).toLocaleString();
  // expected counts: never "0" next to a real chance, never "0%" next to a count
  const count = (v) => (v < 0.05 ? "None" : v < 1 ? "Under 1" : n0(v));
  // a number tile: the big number, what it counts, an optional detail, and a bar for its share
  const tile = (big, label, sub, share, cls = "") => `<div class="tile ${cls}"><div class="big">${big}</div><div class="lab">${label}</div>${sub ? `<div class="sub">${sub}</div>` : ""}${share != null && isFinite(share) ? `<div class="tbar"><i style="width:${Math.min(100, Math.max(share > 0 ? 2 : 0, share * 100)).toFixed(0)}%"></i></div>` : ""}</div>`;
  const ofN = (v) => (v < 0.05 ? "None" : v < 1 ? "Under 1" : n0(v));
  const likely = (r) => (r && r[1] > r[0] ? `likely ${r[0].toLocaleString()} to ${r[1].toLocaleString()}` : "");
  const pct = (v) => (v >= 0.995 ? "99%+" : v < 0.005 ? "<1%" : `${Math.round(100 * v)}%`);
  const head = (k, right, on) => `<div class="sqhead"><b>${esc(k)}</b><span>${right}</span></div>`;
  // water repairs: what soaked drywall, insulation and wood panels cost to replace, for disasters with water
  const waterTile = (st, ev) => {
    if (st.waterDollars == null || st.wet == null || st.wet < 0.05) return "";
    const why = (ev.water_repairs_means && ev.water_repairs_means.evidence) || "";
    const w = st.waterDollars;
    const who = st.wet < 1 ? "the one building that might get" : `the ${n0(st.wet)} buildings likely to get`;
    // the repair total split in two: water (soaked drywall, insulation, wood panels) and everything else
    const tot = st.dollars || 0, other = Math.max(0, tot - w), share = tot > 0 ? Math.min(1, w / tot) : null;
    const shareTxt = share == null ? "" : share < 0.005 ? "under 1%" : `${Math.round(100 * share)}%`;
    const low = /likely low/i.test(why);
    return `<div class="tile wr-tile">
      <div class="wr-top"><span class="wr-name">Water repairs</span>${why ? `<span class="wr-flag" title="${esc(why)}">${low ? "Rough, likely low" : "Checked against flood claims"}</span>` : ""}</div>
      <div class="wr-big"><b>${smallMoney(w)}</b><span>${shareTxt ? `${shareTxt} of the likely repairs` : "part of the likely repairs"}</span></div>
      ${share != null ? `<div class="wr-bar" role="img" aria-label="Of ${money(tot)} in likely repairs, about ${smallMoney(w)} is water inside and ${smallMoney(other)} is other damage.">
        ${w ? `<i class="wr-w" style="flex:${w} 1 0"></i>` : ""}${other ? `<i class="wr-o" style="flex:${other} 1 0"></i>` : ""}</div>
      <div class="wr-key"><span><i class="wr-w"></i>Water inside ${smallMoney(w)}</span><span><i class="wr-o"></i>Other repairs ${smallMoney(other)}</span></div>` : ""}
      <div class="lab">For ${who} water inside: drywall, insulation and wood panels soaked. Part of the likely repairs above, and not counted as damage.</div>
      ${why ? `<details class="wr-why"><summary>${low ? "Why this is rough" : "How this was checked"}</summary><p>${esc(why)}</p></details>` : ""}</div>`;
  };
  // storm debris to clear: the Corps of Engineers hurricane debris model for the homes here (hurricanes only)
  const cy = (v) => { const d = Math.pow(10, Math.max(0, Math.floor(Math.log10(Math.max(v, 1))) - 1)); return (Math.round(v / d) * d).toLocaleString(); };
  const debrisTile = (ev) => {
    const d = ev.debris;
    if (curT !== "hurricane" || !d || !d.by_category || !d.by_category[curC]) return "";
    const c = d.by_category[curC];
    const homes = `${d.households.toLocaleString()} home${d.households === 1 ? "" : "s"}`;
    const why = `<details class="wr-why"><summary>How rough this is</summary><p>${esc(d.checked || "")}</p><p>${esc(d.source)}. Here: ${esc(homes)}, `
      + `${d.tree_cover_pct == null ? "tree cover unknown (medium used)" : `${d.tree_cover_pct}% tree cover (${esc(d.vegetation)})`}, ${Math.round(100 * d.non_home_share)}% of buildings not homes (${esc(d.business)} business). `
      + `<a href="/static/numbers.html?q=debris" target="_blank" rel="noopener">Every number and its source</a></p></details>`;
    if (!c.cubic_yards) {
      return `<div class="tile wr-tile db-tile"><div class="wr-top"><span class="wr-name">Storm debris to clear</span></div>
        <div class="lab">Winds here stay under hurricane strength, where the Army Corps of Engineers debris model gives no number.</div>${why}</div>`;
    }
    return `<div class="tile wr-tile db-tile">
      <div class="wr-top"><span class="wr-name">Storm debris to clear</span><span class="wr-flag" title="${esc(d.checked || "")}">Rough</span></div>
      <div class="wr-big"><b>${cy(c.cubic_yards)} cu yd</b><span>${cy(c.wet_cubic_yards)} if it's a wet storm</span></div>
      <div class="lab">Downed trees, building pieces and ruined belongings from ${esc(homes)} for crews to haul away, with Category ${c.category_here} winds here. Likely ${cy(c.low)} to ${cy(c.high)} cu yd: after three past Florida storms, the debris reported came to 0.3 to 3.3 times what this model gives.</div>
      ${why}</div>`;
  };
  // homes people can't live in: Hazus's uninhabitable-unit function on the square's mean repair share (hurricanes only)
  const unlivable = (ev) => {
    const r = ev.displaced;
    if (!r || curT !== "hurricane") return null;
    const F = (x, [a, b]) => { x = Math.min(Math.max(x, 0), 1); return (2 * Math.pow(x, a)) / (1 + Math.pow(x, b)); };
    const part = (apts) => {
      const ps = ev.points.filter((p) => p.households > 0 && p.value && p.dollars != null && /^RES3/i.test(p.occtype || "") === apts);
      const v = ps.reduce((t, p) => t + p.value, 0), n = ps.reduce((t, p) => t + p.households, 0);
      return { n, x: v ? ps.reduce((t, p) => t + p.dollars, 0) / v : 0 };
    };
    const h = part(false), a = part(true);
    const homes = h.n + a.n;
    if (!homes) return null;
    return { homes, out: h.n * F(h.x, r.houses) + a.n * F(a.x, r.apartments), x: (h.x * h.n + a.x * a.n) / homes, r };
  };
  const displacedTile = (ev) => {
    const u = unlivable(ev);
    if (!u) return "";
    const n = u.out < 0.5 ? "None likely" : u.out < 1 ? "Under 1" : Math.round(u.out).toLocaleString();
    const homes = `${Math.round(u.homes).toLocaleString()} home${Math.round(u.homes) === 1 ? "" : "s"}`;
    return `<div class="tile wr-tile db-tile">
      <div class="wr-top"><span class="wr-name">Homes people can't live in</span><span class="wr-flag" title="${esc(u.r.checked)}">Rough</span></div>
      <div class="wr-big"><b>${n}</b><span>of ${esc(homes)} here</span></div>
      <div class="lab">Homes too damaged to stay in until they're repaired, so the people in them need somewhere else to live. From how much repair the homes here need on average, wind and water inside together (${Math.round(100 * u.x)}% of their rebuild cost).</div>
      <details class="wr-why"><summary>How rough this is</summary><p>${esc(u.r.checked)}</p><p>${esc(u.r.source)}. `
      + `<a href="/static/numbers.html?q=displaced" target="_blank" rel="noopener">Every number and its source</a></p></details></div>`;
  };
  // homes losing power: share out and wait by gust, fit on Florida's county outages (hurricanes only)
  const powerTile = (ev) => {
    const d = ev.power;
    if (curT !== "hurricane" || !d || !d.by_category || !d.by_category[curC]) return "";
    const c = d.by_category[curC];
    const wait = c.hours < 36 ? `about ${c.hours} hours` : `about ${Math.round(c.hours / 24)} days`;
    const pct = Math.round(100 * c.share);
    return `<div class="tile wr-tile db-tile">
      <div class="wr-top"><span class="wr-name">Homes losing power</span><span class="wr-flag" title="${esc(d.checked)}">${d.florida ? "Rough" : "Rough, Florida fit"}</span></div>
      <div class="wr-big"><b>${pct < 1 ? "Few" : `${pct}%`}</b><span>${c.homes.toLocaleString()} of ${d.households.toLocaleString()} homes</span></div>
      <div class="lab">With ${c.gust} mph gusts here. Homes that lose power typically wait ${wait} to get it back.</div>
      <details class="wr-why"><summary>How rough this is</summary><p>${esc(d.checked)}</p>${d.florida ? "" : "<p>Fit on Florida's grid only; other places harden and restore their lines differently.</p>"}<p>${esc(d.source)}. `
      + `<a href="/static/numbers.html?q=power" target="_blank" rel="noopener">Every number and its source</a></p></details></div>`;
  };
  // one card per square: what this disaster would do
  const card = ([k, sq]) => {
    const st = sq.stats;
    const N = st.buildings;
    const avgOf = (v) => { const p = (100 * v) / Math.max(N, 1); return p < 1 ? "under 1%" : `${Math.round(p)}%`; };
    const tiles = st.avg == null
      ? `<p class="gnote">No odds for this disaster here yet.</p>`
      : `<div class="tiles">
          ${tile(ofN(st.damaged), `of ${N.toLocaleString()} likely damaged`, [likely(st.damagedRange), `${avgOf(st.damaged)} chance each`].filter(Boolean).join(" · "), st.damaged / N, "dmg")}
          ${tile(ofN(st.bad), "badly damaged or destroyed", [likely(st.badRange), `${avgOf(st.bad)} chance each`].filter(Boolean).join(" · "), st.bad / N, "bad")}
          ${st.dollars == null ? tile("–", "repair cost", "not available for this disaster", null, "money") : tile(smallMoney(st.dollars), "likely repairs", `of ${money(st.value)} to rebuild them all`, st.value ? st.dollars / st.value : null, "money")}
          ${st.wet != null ? tile(ofN(st.wet), "get water inside", "flooding, not counted as damage", st.wet / N, "wet") : ""}
          ${waterTile(st, sq.ev)}
          ${debrisTile(sq.ev)}
          ${displacedTile(sq.ev)}
          ${powerTile(sq.ev)}
        </div>`;
    const ss = sq.ev.site;
    const ci = ["cat1", "cat2", "cat3", "cat4", "cat5"].indexOf(curC);
    const wet = ss && curT === "hurricane" ? sq.ev.points.map((p) => (p.surge ? p.surge[ci] : 0)).filter((x) => x).sort((a, b) => a - b) : [];
    const facts = ss && curT === "hurricane"
      ? `<div class="facts">
          <span title="Distance to the nearest Gulf or Atlantic coast">${ss.coast_miles < 0.1 ? "On the coast" : `${ss.coast_miles} mi from the coast`}</span>
          <span title="${ss.gusts_slow && ss.gusts_slow[curC] !== ss.gusts_fast[curC] ? `${ss.gusts_slow[curC]} to ${ss.gusts_fast[curC]} mph, depending on how fast the storm moves` : "3-second gusts here"}">${ss.gusts[curC]} mph gusts</span>
          <span>${!ss.surge_checked ? "Too far inland for surge" : wet.length ? `Surge at ${wet.length.toLocaleString()} buildings, ~${wet[wet.length >> 1]} ft` : "No surge here"}</span>
        </div>`
      : "";
    return `<div class="sqcard${k === sqShown ? " on" : ""}" data-sq="${esc(k)}" role="button" tabindex="0" title="Zoom to this square">
      ${head(k, `${N.toLocaleString()} buildings`)}${tiles}${facts}</div>`;
  };
  // what if they were built differently: the switches that can change this disaster, and per square
  // the change they make (the server's totals for each mix of switches, as a difference from as built)
  const wiOf = (sq) => sq.ev.what_if;
  const wiAny = sqs.map(([, sq]) => wiOf(sq)).find(Boolean);
  const wiOn = wiAny ? wiAny.switches.filter((w) => w.only_for.includes(curT)) : [];
  const wiMask = wiAny ? wiAny.switches.reduce((m, w, k) => (sqWhatIf.has(w.id) && w.only_for.includes(curT) ? m | (1 << k) : m), 0) : 0;
  const ifRow = (sq) => {
    const w = wiOf(sq), st = sq.stats;
    if (!w || !wiMask || st.avg == null || !w.totals[String(wiMask)] || !w.totals[String(wiMask)][sqScenario]) return "";
    const a = w.totals["0"][sqScenario], b = w.totals[String(wiMask)][sqScenario];
    const N = st.buildings;
    const now = (v, i) => Math.max(0, v + (b[i] - a[i]));  // the tiles above plus the change
    // under one building of change can still move the big number (1.4 to 0.6 shows "1" then "Under 1")
    const base = [st.damaged, st.bad, st.dollars, st.wet];
    const fewer = (i) => { const d = b[i] - a[i]; return Math.abs(d) >= 1 ? (d < 0 ? `${n0(-d)} fewer` : `${n0(d)} more`) : ofN(now(base[i], i)) === ofN(base[i]) ? "about the same" : d < 0 ? "slightly fewer" : "slightly more"; };
    const dollarsLess = st.dollars == null ? "" : Math.abs(b[2] - a[2]) < 500 ? "no change" : b[2] < a[2] ? `${money(a[2] - b[2])} less` : `${money(b[2] - a[2])} more`;
    return `<div class="subsec wi"><h5>If they were built that way</h5><div class="tiles">
        ${tile(ofN(now(st.damaged, 0)), "likely damaged", fewer(0), now(st.damaged, 0) / N, "dmg")}
        ${tile(ofN(now(st.bad, 1)), "badly damaged or destroyed", fewer(1), now(st.bad, 1) / N, "bad")}
        ${st.dollars == null ? "" : tile(smallMoney(now(st.dollars, 2)), "likely repairs", dollarsLess, st.value ? now(st.dollars, 2) / st.value : null, "money")}
        ${st.wet != null ? tile(ofN(now(st.wet, 3)), "get water inside", fewer(3), now(st.wet, 3) / N, "wet") : ""}
      </div></div>`;
  };
  const listOf = (xs) => (xs.length < 3 ? xs.join(" and ") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  const wiPicked = wiOn.filter((w) => sqWhatIf.has(w.id));
  // upkeep read from street photos: run-down buildings get higher hurricane odds
  const upkeepBlock = (() => {
    const rows = sqs.map(([k, sq]) => {
      const u = sq.ev.upkeep;
      if (!u) return "";
      const N = sq.ev.points.length;
      const when = u.photo_dates && u.photo_dates.length ? ` (photos from ${u.photo_dates.map(monthYear).join(", ")})` : "";
      const just = u.just_read;
      const tried = (just ? (just.read ? ` Just read ${just.read.toLocaleString()} more.` : " No new photos to read.") : "")
        + (u.unclear ? ` ${u.unclear.toLocaleString()} couldn't be judged (not in view, or fresh storm damage).` : "")
        + (u.no_photo ? ` ${u.no_photo.toLocaleString()} have no street photo nearby.` : "");
      const more = u.unread > 0;
      const said = u.buildings_read
        ? `${u.buildings_read.toLocaleString()} of ${N.toLocaleString()} buildings read${when}: <b>${u.run_down.toLocaleString()}</b> look run-down${u.looks_vacant ? `, <b>${u.looks_vacant.toLocaleString()}</b> look vacant` : ""}.`
        : `No building here has been read yet.`;
      const oc = u.occupancy || {};
      const homes = ["owner", "apartments", "rental", "other", "vacant"].reduce((t, x) => t + (oc[x] || 0), 0);
      const occ = homes ? `<div class="occrow">${["owner", "apartments", "rental", "other", "vacant"].map((x) => `<span title="${esc(OCC_MEANS[x])}"><b>${(oc[x] || 0).toLocaleString()}</b> ${esc(OCC_LABEL[x].toLowerCase())}</span>`).join("")}</div>` : "";
      return `${occ}<p class="gnote">${sqs.length > 1 ? `<b>${esc(k)}</b>: ` : ""}${said}${tried}</p>${more ? `<button type="button" class="linkish" data-upkeep="${esc(k)}">${u.buildings_read ? "Read more buildings" : "Read upkeep from street photos"}</button>` : ""}`;
    }).join("");
    if (!rows) return "";
    return `<div class="subsec upkeep"><h5>Who lives here and upkeep</h5>${rows}
      <details class="more"><summary>What this means</summary><p class="gnote">The AI looks at the newest street photo of each building (Mapillary) for an overgrown yard, a worn or rusted roof, peeling or rotted walls, a sagging porch and junk in the yard. Run-down buildings were damaged more often in Hurricane Helene: in Cedar Key, 61% of buildings that looked poor a year before were damaged, against 23% that looked good. So in hurricanes each sign of neglect raises a building's odds of damage (1.26x per point, 1.30x for bad damage). That held when distance to the water and the water that came were held fixed (Cedar Key, Dec 2026 check). In Horseshoe Beach, where the water stood about 10 ft deep and most buildings were wrecked either way, it did not show clearly, so it is a one-town finding for now. "Looks vacant" is the AI's guess from the photo, not a utility or mail record. Who uses each home comes from today's Florida records: the homestead exemption on the tax roll (the owner lives there) and the state's vacation-rental licenses; a home that is neither, and looks run-down or empty in the photo, is "possibly vacant". Long-term rentals have no public list, so they count as "second home or rental". In Cedar Key after Helene, possibly vacant homes were badly damaged 33% of the time, against 5% of homes the owner lives in. Up to 150 buildings are read per click, about two minutes.</p></details></div>`;
  })();
  const wiBlock = wiOn.length
    ? `<div class="whatif"><h5>What if they were built differently?</h5>
        <div class="chips" role="group" aria-label="What if">${wiOn.map((w) => `<button type="button" data-wi="${esc(w.id)}" class="${sqWhatIf.has(w.id) ? "on" : ""}" aria-pressed="${sqWhatIf.has(w.id)}" title="${esc(w.means)}">${esc(w.label)}</button>`).join("")}</div>
        <p class="gnote">${wiPicked.length ? `Every building with ${listOf(wiPicked.map((w) => esc(w.label.charAt(0).toLowerCase() + w.label.slice(1)).replace("today's", "today&#39;s")))}, compared with how they are built now:` : "Turn on a change to see how it moves the numbers for every building in the square."}</p>
        ${wiPicked.length ? sqs.map(([k, sq]) => (sqs.length > 1 ? `<p class="gnote"><b>${esc(k)}</b></p>` : "") + ifRow(sq)).join("") : ""}
        ${wiPicked.some((w) => w.id === "raised") ? `<p class="gnote">Higher floors mostly keep water out of the living space and cut repair costs. In the Helene and Ian surveys, the walls and foundations of raised houses were damaged about as often as others at the same water depth, so "likely damaged" moves little.</p>` : ""}
        ${wiPicked.some((w) => w.id === "hip" || w.id === "metal") && !wiPicked.some((w) => w.id === "shutters" || w.id === "code") ? `<p class="gnote">Hip and metal roofs lower the chance of roof damage. The surveys found no clear effect on bad damage, so that number stays the same.</p>` : ""}
        <details class="more"><summary>What these mean and where the numbers come from</summary>${wiOn.map((w) => `<p class="gnote"><b>${esc(w.label)}</b>: ${esc(w.means)}. From ${esc(w.source)}.</p>`).join("")}</details>
      </div>`
    : "";
  // tornadoes over the years (US only); the same in both climate views
  const tornBlock = (o) => {
    const t = o && o.tornado;
    if (!t) return "";
    const P = t.periods[String(outlookYears)];
    const rate = t.tornadoes_per_year >= 1 ? `${Math.round(t.tornadoes_per_year)} a year` : `1 every ${Math.round(1 / Math.max(t.tornadoes_per_year, 0.01))} yrs`;
    const rated = (x) => `${x.year >= 2007 ? "EF" : "F"}${x.rating}`;
    const top = t.strongest_within_10mi[0];
    const dmgSub = P.damaged_range_90[1] < 1 ? "" : P.damaged_range_90[0] === 0 ? `most futures none; a direct hit up to ${P.damaged_range_90[1].toLocaleString()}` : likely(P.damaged_range_90);
    return `<div class="subsec"><h5>Tornadoes</h5>
      <div class="tiles three">
        ${tile(t.tornadoes_counted ? rate : "None", `came within ${t.reach_miles} mi since ${esc(t.record.slice(0, 4))}`, "", null)}
        ${tile(pct(P.chance_path_crosses), "chance one crosses this square", P.chance_strong_path_crosses >= 0.005 ? `${pct(P.chance_strong_path_crosses)} with EF2+ wind` : "", P.chance_path_crosses)}
        ${tile(P.damaged_range_90[1] < 1 ? "None" : P.expected_damaged < 1 ? "Under 1" : n0(P.expected_damaged), "buildings likely damaged", dmgSub, null)}
      </div>
      ${top ? `<p class="gnote">Strongest within 10 miles since 1950: ${rated(top)} in ${top.year}, ${top.miles < 0.75 ? "under a mile" : top.miles < 1.5 ? "about a mile" : `${Math.round(top.miles)} miles`} away.</p>` : ""}</div>`;
  };
  const ocard = ([k, sq]) => {
    const o = sq.ev.outlook;
    if (!o || !o.storms_counted) return `<div class="sqcard">${head(k, "")}<p class="gnote">No hurricane has come near here since ${o ? esc(o.record.slice(0, 4)) : "1950"}.</p>${tornBlock(o)}</div>`;
    const P = (outlookClimate === "2050" && o.periods_2050 ? o.periods_2050 : o.periods)[String(outlookYears)];
    const c50 = o.climate_2050;
    const f1 = (x) => x.toFixed(1);
    const surgeHere = o.strongest_here.some((s) => s.buildings_wet) || P.chance.surge > 0;
    const why50 = outlookClimate === "2050" && c50
      ? `<p class="gnote">2050 adds ${surgeHere ? `seas ${f1(c50.sea_level_rise_ft.med)} ft higher (${f1(c50.sea_level_rise_ft.low)} to ${f1(c50.sea_level_rise_ft.high)} ft, NOAA, ${esc(c50.sea_level_rise_ft.where)}) and ` : ""}winds ${Math.round(c50.wind_change_pct[1])}% stronger (${c50.wind_change_pct[0]} to ${Math.round(c50.wind_change_pct[2])}%).${surgeHere ? "" : " No surge reaches here, so higher seas change nothing."}</p>`
      : "";
    const N = o.buildings.toLocaleString();
    const strong = o.strongest_here.slice(0, 3).map((s) => `<li><b>${esc(s.name)}</b><span>${s.year}</span><span>${s.gust_mph} mph${s.surge_ft >= 1 && s.buildings_wet ? ` · water at ${s.buildings_wet.toLocaleString()}` : ""}</span></li>`).join("");
    const fourth = P.chance.surge >= 0.005
      ? tile(pct(P.chance.surge), "chance surge reaches 1 in 10 buildings", "", P.chance.surge, "wet")
      : tile(pct(P.chance.cat3_gusts), "chance of Category 3 gusts", "", P.chance.cat3_gusts);
    return `<div class="sqcard">${head(k, `${o.storms_counted} hurricane${o.storms_counted === 1 ? "" : "s"} nearby since ${esc(o.record.slice(0, 4))}`)}
      <div class="tiles">
        ${tile(ofN(P.expected_damaged), `of ${N} damaged at least once`, likely(P.damaged_range_90), P.expected_damaged / o.buildings, "dmg")}
        ${tile(ofN(P.expected_badly_damaged), "badly damaged or destroyed", likely(P.badly_range_90), P.expected_badly_damaged / o.buildings, "bad")}
        ${tile(pct(P.chance.hurricane_gusts), "chance of hurricane-force gusts", "", P.chance.hurricane_gusts)}
        ${fourth}
      </div>
      ${why50}
      <div class="subsec"><h5>Strongest here since ${esc(o.record.slice(0, 4))}</h5><ol class="strong">${strong}</ol></div>
      ${tornBlock(o)}</div>`;
  };
  // warmer water: hurricane-season sea temperature near the first square, 1950 on, and the models' 2041-2060 value
  const waterChart = (w) => {
    const W = 320, H = 150, L = 34, R = 10, T = 10, B = 22;
    const lo = Math.floor(Math.min(...w.temp_f, w.f_2050.low) - 0.3), hi = Math.ceil(Math.max(...w.temp_f, w.f_2050.high) + 0.3);
    const x = (y) => L + ((y - 1950) / 100) * (W - L - R), y = (t) => T + ((hi - t) / (hi - lo)) * (H - T - B);
    const avg = w.years.map((yr, i) => { const s = w.temp_f.slice(Math.max(0, i - 4), i + 6); return [yr, s.reduce((a, b) => a + b, 0) / s.length]; }).filter((_, i) => i >= 4 && i <= w.years.length - 6);
    const dots = w.years.map((yr, i) => `<circle cx="${x(yr).toFixed(1)}" cy="${y(w.temp_f[i]).toFixed(1)}" r="1.6" class="sstdot"/>`).join("");
    const line = avg.map(([yr, t], i) => `${i ? "L" : "M"}${x(yr).toFixed(1)},${y(t).toFixed(1)}`).join("");
    const [f0, f1] = w.future_years, F = w.f_2050;
    const ticks = [lo, Math.round((lo + hi) / 2), hi].filter((t, i, a) => a.indexOf(t) === i);
    const hw = w.hurricane_water_f >= lo && w.hurricane_water_f <= hi
      ? `<line x1="${L}" x2="${W - R}" y1="${y(w.hurricane_water_f)}" y2="${y(w.hurricane_water_f)}" class="sstref"/><text x="${W - R}" y="${y(w.hurricane_water_f) - 3}" text-anchor="end" class="ssttxt">80°F, warm enough to feed a hurricane</text>` : "";
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Hurricane-season sea temperature near here, ${w.years[0]} to ${w.years[w.years.length - 1]}, and the expected range for ${f0} to ${f1}">
      ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" class="sstgrid"/><text x="${L - 4}" y="${y(t) + 3}" text-anchor="end" class="ssttxt">${t}°F</text>`).join("")}
      ${[1950, 2000, 2050].map((yr) => `<text x="${x(yr)}" y="${H - 6}" text-anchor="middle" class="ssttxt">${yr}</text>`).join("")}
      ${hw}${dots}<path d="${line}" class="sstavg"/>
      <rect x="${x(f0)}" y="${y(F.high)}" width="${x(f1) - x(f0)}" height="${Math.max(2, y(F.low) - y(F.high))}" class="sstband"/>
      <line x1="${x(f0)}" x2="${x(f1)}" y1="${y(F.med)}" y2="${y(F.med)}" class="sstmed"/>
    </svg>`;
  };
  const waterBlock = (w) => {
    if (!w) return `<p class="gnote">No sea temperature record near here.</p>`;
    const f1 = (v) => v.toFixed(1);
    const feeds = w.last10_f >= w.hurricane_water_f
      ? "Hurricanes need water of about 80°F or warmer, and warmer water lets them grow stronger. That's why the 2050 climate makes hurricane winds a few percent stronger."
      : "The sea here is usually cooler than the 80°F hurricanes need, so storms that reach here are usually weakening.";
    return `<div class="sqcard sstchart">${head("Hurricane-season sea temperature", `within ${w.miles} miles`)}
      ${waterChart(w)}
      <p class="gnote"><span class="sstkey dot"></span> each year &nbsp; <span class="sstkey avg"></span> 10-year average &nbsp; <span class="sstkey band"></span> expected ${w.future_years[0]}-${w.future_years[1]}</p>
      <div class="tiles three">
        ${tile(`${f1(w.first10_f)}°F`, w.first10, "", null)}
        ${tile(`${f1(w.last10_f)}°F`, w.last10, `warmest: ${w.warmest_year}, ${f1(w.warmest_f)}°F`, null)}
        ${tile(`${f1(w.f_2050.med)}°F`, `${w.future_years[0]}-${w.future_years[1]}`, `likely ${f1(w.f_2050.low)} to ${f1(w.f_2050.high)}°F`, null, "future")}
      </div>
      <p class="gnote">${feeds}</p>
      <details class="more"><summary>More about this chart</summary><p class="gnote">August to October average. The 2041-2060 value is what ${w.models} of the climate models behind the IPCC reports expect if emissions follow a middle path. Warm water alone doesn't decide how many storms form or where they go, so this chart explains the 2050 view rather than adding to it.</p></details>
    </div>`;
  };
  const withOutlook = sqs.filter(([, sq]) => sq.ev.outlook);
  const seg = (name, items, cur) => `<div class="sqview" role="group" aria-label="${name}">${items.map(([v, t]) => `<button type="button" data-${name.toLowerCase().replace(/ .*/, "")}="${v}" class="${String(v) === String(cur) ? "on" : ""}" aria-pressed="${String(v) === String(cur)}">${t}</button>`).join("")}</div>`;
  const years = withOutlook.length
    ? `<p class="gnote">Every hurricane since ${esc(withOutlook[0][1].ev.outlook.record.slice(0, 4))} replayed against today's buildings. Chances, not a forecast of when.</p>
        <div class="ctrls">${seg("Years", [[10, "10 yrs"], [30, "30 yrs"], [50, "50 yrs"]], outlookYears)}${seg("Climate", [["past", "Past climate"], ["2050", "2050 climate"]], outlookClimate)}</div>
        ${withOutlook.map(ocard).join("")}
        <p class="gnote">${outlookClimate === "2050"
          ? "2050 climate adds higher seas and stronger hurricanes, with the same number of storms (scientists aren't sure whether there will be more or fewer). Tornadoes stay as in the past."
          : "Past climate leaves out higher seas and stronger storms, so it likely runs low. Pick 2050 climate to add them."}</p>`
    : `<p class="gnote">Not available for this square.</p>`;
  const water = withOutlook.map(([, sq]) => sq.ev.outlook.water).find(Boolean);
  // side by side, when there is more than one square
  let compare = "";
  if (sqs.length > 1) {
    
    const rowsDef = [["Likely damaged", (st) => st.damaged, count], ["Badly damaged", (st) => st.bad, count], ["Repairs", (st) => st.dollars, money], ["Water inside", (st) => st.wet, count], ["Share damaged", (st) => st.avg, pctOf]];
    const body = rowsDef.map(([name, f, fmt]) => {
      const vals = sqs.map(([, sq]) => f(sq.stats));
      if (vals.every((v) => v == null)) return "";
      const top = Math.max(...vals.filter((v) => v != null));
      return `<tr><th>${name}</th>${vals.map((v) => `<td${v != null && v === top && vals.filter((x) => x != null).length > 1 ? ' class="top"' : ""}>${v == null ? "–" : fmt(v)}</td>`).join("")}</tr>`;
    }).join("");
    compare = `<details class="sqblock" open><summary>Side by side</summary><table class="sqtable"><thead><tr><th></th>${sqs.map(([k]) => `<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table><p class="gnote">Bold is the hardest-hit square.</p></details>`;
  }
  // map colors
  const chips = (list) => list.map((b) => `<button type="button" data-by="${b}" class="${b === sqColorBy ? "on" : ""}" aria-pressed="${b === sqColorBy}">${FACTOR_NAME[b]}</button>`).join("");
  let legend;
  if (isMetric(sqColorBy)) {
    const what = { chance: "chance of damage", severe: "chance of bad damage or worse", loss: "expected repair cost, as a share of what it would cost to rebuild", flooded: "chance of water inside (flooding, not counted as damage)" }[sqColorBy];
    const unit = sqView === "blocks" ? (sqColorBy === "loss" ? "Each block shows its expected repair dollars and is shaded by the share of its rebuild cost." : `Each block shows the average ${what} of its buildings; the small number is how many buildings it has.`) : `Each dot is one building, colored by its ${what}. Hover a dot for details.`;
    legend = `<div class="gradbar" style="background:linear-gradient(to right, ${[0, 0.2, 0.4, 0.6, 0.8, 1].map(chanceColor).join(",")})"></div><div class="gradlab"><span>0% · unlikely</span><span>50%</span><span>100% · certain</span></div><p class="gnote">${unit}${sqColorBy === "loss" && !sqs.some(([, sq]) => sq.stats.dollars != null) ? " This disaster has no repair cost data (gray)." : ""}</p>`;
  } else {
    const vals = new Set();
    for (const [, sq] of sqs) for (const p of sq.ev.points) vals.add(factorsOf(p)[sqColorBy]);
    const occKey = (v) => Object.keys(OCC_LABEL).find((x) => OCC_LABEL[x] === v) || v;
    const why = (v) => (sqColorBy === "occupancy" ? OCC_MEANS[occKey(v)] || "" : sqColorBy === "age" ? meaning("era", v) : sqColorBy === "green" ? meaning("green", v)
      : v.split(" on ").map((x, k) => meaning(k ? "foundation" : "material", x)).filter(Boolean).join(" "));
    legend = [...vals].map((v) => `<div class="grow"><i style="background:${groupColor(v)}"></i><span>${esc(v)}${why(v) ? `<small>${esc(why(v))}</small>` : ""}</span></div>`).join("") + `<p class="gnote">${sqView === "blocks" ? "Each block shows its most common kind and what share of its buildings that is." : "Each building colored by its own kind."}</p>`;
  }
  const noValue = sqs.reduce((t, [, sq]) => t + sq.stats.noValue, 0);
  const tabs = [["now", curType ? "If it hits" : "Damage"], ["years", "Over the years"], ...(water ? [["water", "Warmer seas"]] : []), ["map", "Map colors"], ["proof", "Proof"], ...(sqs.some(([, sq]) => sq.ev.strengthen) ? [["strengthen", "Strengthen first"]] : [])];
  if (!tabs.some(([v]) => v === sqTab)) sqTab = "now";
  const body = {
    now: `${sqMenu.length ? `<div class="sqscen"><label>Disaster <select id="sq-type">${typeOpts}</select></label><label>Strength <select id="sq-cat"${curType && curType.categories.length < 2 ? " disabled" : ""}>${catOpts}</select></label></div>${curType ? `<p class="gnote">${strength}${esc(curType.note.charAt(0).toUpperCase() + curType.note.slice(1))}.</p>` : ""}` : ""}
      ${wiBlock}${upkeepBlock}${sqs.map(card).join("")}${compare}`,
    years,
    water: waterBlock(water),
    strengthen: sqTab === "strengthen" ? strengthenBlock(sqs, curT, curC) : "",
    proof: proofBlock(curT === "hurricane" && sqs.length === 1 && sqs[0][1].ev.site && sqs[0][1].ev.site.gusts ? sqs[0][1].ev.site.gusts[curC] : null, curT, curCat && curCat.label),
    map: `<div class="chips" role="group" aria-label="Odds">${chips(["chance", "severe", "loss", "flooded"])}</div>
      <div class="chips quiet" role="group" aria-label="Building facts">${chips(["age", "construction", "green", "occupancy"])}</div>
      <div class="sqview" role="group" aria-label="Show">${[["blocks", "Blocks"], ["buildings", "Each building"]].map(([v, t]) => `<button type="button" data-view="${v}" class="${v === sqView ? "on" : ""}" aria-pressed="${v === sqView}">${t}</button>`).join("")}</div>
      <div>${legend}</div>`,
  }[sqTab];
  panel.innerHTML = `<div class="ghead"><b>${sqs.length > 1 ? `Comparing ${sqs.length} squares` : "Square estimate"}</b><button type="button" class="linkish" id="sq-clear">Clear all</button></div>
    <p class="gnote">Rough estimates from how and when the buildings were built, not a forecast.${sqs.length > 1 ? "" : " Click another square to compare."}</p>
    <div class="sqtabs" role="tablist" aria-label="What to show" style="--n:${tabs.length > 4 ? 3 : tabs.length}">${tabs.map(([v, t]) => `<button type="button" role="tab" data-tab="${v}" aria-selected="${v === sqTab}" class="${v === sqTab ? "on" : ""}">${t}</button>`).join("")}</div>
    <div class="sqbody" role="tabpanel">${body}</div>
    <details class="sqblock"><summary>Where these numbers come from</summary>
      <p class="gnote">Odds${curCat ? ` for ${esc(curType.name.toLowerCase())}, ${esc(curCat.label)},` : ""} come from ${where}.</p>
      <p class="gnote">"Likely damaged" adds up each building's chance, so 0.5 + 0.5 counts as one building. Repair dollars are each building's expected repair share times its rebuild cost from the national structure inventory (the structure only, not land or belongings)${noValue ? `; ${noValue.toLocaleString()} buildings have no cost on record and count as $0` : ""}.</p>
      ${withOutlook.length ? `<p class="gnote">"Over the years" replays ${esc(withOutlook[0][1].ev.outlook.source)}.${withOutlook[0][1].ev.outlook.water ? ` Warmer seas: ${esc(withOutlook[0][1].ev.outlook.water.source)}.` : ""}${withOutlook[0][1].ev.outlook.tornado ? ` Tornadoes: ${esc(withOutlook[0][1].ev.outlook.tornado.source)}. ${esc(withOutlook[0][1].ev.outlook.tornado.means)}` : ""} Future periods are drawn from that record, with ranges for how often storms come, how strong they are here and how far off the damage curves can be.</p>` : ""}
      <p class="gnote">Year built is from the county tax roll in Florida, elsewhere the block's median year. Material and foundation come from the national structure inventory, which is often wrong. Each square is split into 16 blocks of about a quarter mile.</p>
      <p class="gnote"><a href="/static/numbers.html" target="_blank" rel="noopener">Every number Landfall uses and its source</a></p>
    </details>`;
  document.body.classList.add("sq-open");
  if (sqTab === "strengthen") bindStrengthen(panel); else { sfHideBadges(); if (sfPinned) { sfMark(sfPinned, false); sfPinned = null; } }
  panel.querySelectorAll("button[data-tab]").forEach((bt) => bt.addEventListener("click", () => { sqTab = bt.dataset.tab; sqPanel(); }));
  const rescore = () => { paintSquares(); showDots(); sqPanel(); };
  if ($("sq-type")) {
    $("sq-type").addEventListener("change", (e) => { const ty = sqMenu.find((x) => x.type === e.target.value); sqScenario = `${ty.type}:${ty.default}`; rescore(); });
    $("sq-cat").addEventListener("change", (e) => { sqScenario = `${curT}:${e.target.value}`; rescore(); });
  }
  panel.querySelectorAll("button[data-by]").forEach((bt) => bt.addEventListener("click", () => { sqColorBy = bt.dataset.by; rescore(); }));
  panel.querySelectorAll("button[data-view]").forEach((bt) => bt.addEventListener("click", () => { sqView = bt.dataset.view; rescore(); }));
  panel.querySelectorAll("button[data-upkeep]").forEach((bt) => bt.addEventListener("click", () => {
    if (state.busy) { bt.textContent = "Still answering. Click again when it's done."; return; }
    const ev = SQ[bt.dataset.upkeep].ev;
    state.cell = { label: ev.square, polygon: ev.polygon, pending: true, estimate: true, upkeep: true };
    bt.disabled = true;
    bt.textContent = "Reading street photos… about two minutes";
    $("input").value = `Read how well the buildings in ${ev.square} are kept up from street photos, and estimate the damage again with it.`;
    send();
  }));
  panel.querySelectorAll("button[data-wi]").forEach((bt) => bt.addEventListener("click", () => { const id = bt.dataset.wi; if (sqWhatIf.has(id)) sqWhatIf.delete(id); else sqWhatIf.add(id); sqPanel(); }));
  panel.querySelectorAll("button[data-years]").forEach((bt) => bt.addEventListener("click", () => { outlookYears = Number(bt.dataset.years); sqPanel(); }));
  panel.querySelectorAll("button[data-climate]").forEach((bt) => bt.addEventListener("click", () => { outlookClimate = bt.dataset.climate; sqPanel(); }));
  $("sq-clear").addEventListener("click", () => { for (const k of Object.keys(SQ)) delete SQ[k]; squaresLayer.clearLayers(); groupPoints.clearLayers(); $("groups").hidden = true; document.body.classList.remove("sq-open"); sqWhatIf.clear(); sqTab = "now"; sfHideBadges(); sfPinned = null; });
  const zoomTo = (k) => { sqShown = k; sqPanel(); map.fitBounds(SQ[k].bounds, { padding: [30, 30], maxZoom: 17 }); };
  panel.querySelectorAll(".sqcard[data-sq]").forEach((el) => {
    el.addEventListener("click", () => zoomTo(el.dataset.sq));
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); zoomTo(el.dataset.sq); } });
  });
  // opening "Why this is rough" inside a square card must not zoom (which redraws the panel and closes it)
  panel.querySelectorAll(".wr-why").forEach((d) => ["click", "keydown"].forEach((t) => d.addEventListener(t, (e) => e.stopPropagation())));
}
const groupPoints = L.layerGroup().addTo(map);
const pointRenderer = L.canvas({ padding: 0.3 });
const CHANCE_BINS = [[0.1, "#2a9d8f", "under 10%"], [0.25, "#e9c46a", "10 to 25%"], [0.4, "#f4a261", "25 to 40%"], [1.01, "#e63946", "40% or more"]];
function showGroups(ev) {
  if (ev.points) return showSquare(ev);
  state.groups = ev;
  if (ev.polygon) {
    cellLayer.clearLayers();
    cellLayer.addLayer(L.polygon(ev.polygon.map(([x, y]) => [y, x]), { color: "#ff9f1c", weight: 4, fill: false, interactive: false }));
  }
  const panel = $("groups");
  panel.hidden = false;
  document.body.classList.remove("sq-open");  // the groups panel isn't the square panel: keep the phone legend
  const opts = (ev.points ? ev.by : ["all", ...ev.by]).map((b) => `<option value="${b}">${FACTOR_NAME[b] || b}</option>`).join("");
  panel.innerHTML = `<div class="ghead"><b>Groups in ${esc(ev.square)}</b><button type="button" class="linkish" id="groups-close">Back to damage colors</button></div>
    <label>Color by <select id="groups-by">${opts}</select></label><div id="groups-list"></div>`;
  $("groups-by").addEventListener("change", colorGroups);
  $("groups-close").addEventListener("click", clearGroups);
  colorGroups();
  // bring the grouped buildings into view
  const ids = Object.keys(ev.factors).filter((id) => state.features[id]);
  if (ev.polygon) map.fitBounds(L.polygon(ev.polygon.map(([x, y]) => [y, x])).getBounds(), { padding: [30, 30], maxZoom: 17 });
  else if (ids.length) map.fitBounds(L.featureGroup(ids.map((id) => state.features[id])).getBounds(), { padding: [40, 40], maxZoom: 18 });
}
function colorGroups() {
  const ev = state.groups;
  if (!ev) return;
  const by = $("groups-by").value;
  const keyOf = (id) => (by === "all" ? ev.building_group[id] : (ev.factors[id] || {})[by]);
  const count = {};
  for (const id of Object.keys(ev.factors)) { const k = keyOf(id); if (k) count[k] = (count[k] || 0) + 1; }
  const top = Object.entries(count).sort((a, b) => b[1] - a[1]);
  const color = {};
  top.forEach(([k], i) => { color[k] = i < GROUP_COLORS.length - 1 ? GROUP_COLORS[i] : "#9a9a9a"; });
  for (const [id, layer] of Object.entries(state.features)) {
    const k = ev.factors[id] ? keyOf(id) : null;
    layer.setStyle(k ? { color: color[k], weight: 3, opacity: 1, dashArray: null, fillColor: color[k], fillOpacity: 0 } : { color: "#777", weight: 1, opacity: 0.6, dashArray: null, fillOpacity: 0 });
  }
  const shown = top.slice(0, GROUP_COLORS.length - 1);
  const rest = top.slice(GROUP_COLORS.length - 1).reduce((n, [, c]) => n + c, 0);
  $("groups-list").innerHTML = shown.map(([k, n]) => `<div class="grow"><i style="background:${color[k]}"></i><span>${esc(k)}</span><em>${n}</em></div>`).join("")
    + (rest ? `<div class="grow"><i style="background:#9a9a9a"></i><span>Smaller groups</span><em>${rest}</em></div>` : "");
}
function clearGroups() {
  state.groups = null;
  $("groups").hidden = true;
  document.body.classList.remove("sq-open");
  sfHideBadges();
  cellLayer.clearLayers();
  for (const layer of Object.values(state.features)) layer.setStyle(styleFor(layer.feature));
}

// ---------------------------------------------------------------- phone: the whole screen for the map
$("mapsize").addEventListener("click", () => {
  const big = document.querySelector(".shell").classList.toggle("bigmap");
  $("mapsize").textContent = big ? "Back to chat" : "Full map";
  $("mapsize").setAttribute("aria-pressed", String(big));
  setTimeout(() => map.invalidateSize(), 50);
});

// ---------------------------------------------------------------- drawing a box
let start = null;
$("draw").addEventListener("click", () => setDrawing(!state.drawing));
function setDrawing(on) {
  state.drawing = on;
  $("draw").classList.toggle("on", on);
  $("draw").textContent = on ? (matchMedia("(pointer: coarse)").matches ? "Drag a finger on the map…" : "Drag on the map…") : "Draw a box";
  map.dragging[on ? "disable" : "enable"]();
  map.touchZoom[on ? "disable" : "enable"]();
  map.getContainer().style.cursor = on ? "crosshair" : "";
  map.getContainer().style.touchAction = on ? "none" : "";  // a finger draws instead of scrolling the page
  if (on) $("context").textContent = "Drag a box over the buildings you want checked (up to about 60). Click the button again or press Esc to cancel.";
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.drawing) { start = null; clearBox(); setDrawing(false); $("context").textContent = ""; }
});
// pointer events, so a mouse, a finger and a pen all draw the same way
const mapEl = map.getContainer();
mapEl.addEventListener("pointerdown", (e) => {
  if (!state.drawing || e.target.closest(".leaflet-control, .map-tools, .legend, .card")) return;
  e.preventDefault();
  mapEl.setPointerCapture(e.pointerId);
  start = map.mouseEventToLatLng(e);
  clearBox();
  boxLayer = L.rectangle([start, start], { color: css("--accent"), weight: 2, fillOpacity: 0.08, interactive: false }).addTo(map);
});
mapEl.addEventListener("pointermove", (e) => {
  if (state.drawing && start) boxLayer.setBounds([start, map.mouseEventToLatLng(e)]);
});
mapEl.addEventListener("pointerup", (e) => {
  if (!state.drawing || !start) return;
  const b = L.latLngBounds(start, map.mouseEventToLatLng(e));
  start = null;
  setDrawing(false);
  const w = b.getWest(), s = b.getSouth(), ea = b.getEast(), n = b.getNorth();
  const km2 = ((ea - w) * 111.32 * Math.cos(((s + n) / 2) * Math.PI / 180)) * ((n - s) * 110.57);
  if (km2 < 0.002) { clearBox(); $("context").textContent = "That box was too small. Drag across a few houses."; return; }
  state.box = [w, s, ea, n];
  if (document.querySelector(".shell.bigmap")) $("mapsize").click();  // back to the chat, to send it
  if (state.upload) {
    // the photos go where the box is: show the after photo there to check the fit
    if (photoPreview) map.removeLayer(photoPreview);
    photoPreview = L.imageOverlay(state.upload.url, b, { opacity: 0.85, interactive: false }).addTo(map);
    $("context").innerHTML = `Your photos will be laid over this box, north up. <button type="button" class="linkish" id="clear-box">Draw again</button>`;
    $("clear-box").addEventListener("click", () => { clearBox(); setDrawing(true); });
    if (!$("input").value.trim()) $("input").value = "Check the damage in my photos.";
    $("input").focus();
    return;
  }
  const cap = Math.min(60, state.config.max_buildings || 60);  // the agent's default, capped by this server
  $("context").innerHTML = `Box drawn: ${km2 < 0.1 ? Math.round(km2 * 1e6).toLocaleString() + " m²" : km2.toFixed(2) + " km²"}${
    cap ? `. I'll check up to ${cap} buildings in it, nearest the middle first` : ""}. <button type="button" class="linkish" id="clear-box">Clear box</button>`;
  $("clear-box").addEventListener("click", () => { clearBox(); $("context").textContent = ""; });
  if (!$("input").value.trim()) $("input").value = "Check the damage in this area.";
  $("input").focus();
});
function clearBox() {
  if (boxLayer) map.removeLayer(boxLayer);
  if (photoPreview) map.removeLayer(photoPreview);
  boxLayer = photoPreview = null;
  state.box = null;
}

// ---------------------------------------------------------------- uploading photos
// The user's own photos of the land (a drone or plane shot) instead of NOAA or
// Maxar: an after photo, a before photo if they have one, then a box over where
// they were taken, and the same assessment runs on them.
let photoPreview = null;
$("upload").addEventListener("click", () => {
  $("upload-form").hidden = !$("upload-form").hidden;
});
$("upload-cancel").addEventListener("click", () => { $("upload-form").hidden = true; });
const putUpload = (file, q) => fetch(`/api/uploads?${q}`, { method: "POST", body: file }).then(async (r) => {
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
});
// the after photo goes up (and Muse Wonder looks at it) as soon as it's picked,
// while the rest of the form is filled in, so pressing the button doesn't wait on it
let early = null;
$("upload-after").addEventListener("change", () => {
  $("upload-anyway").hidden = true;
  $("upload-status").textContent = "";
  const file = $("upload-after").files[0];
  early = file ? { file, sent: putUpload(file, "side=after") } : null;
  if (early) early.sent.catch(() => {});
});
// where and when: the map goes there, and the place and year pick the photo of
// the spot from before (and the disaster, when it's one Landfall has)
$("upload-year").max = new Date().getFullYear();
$("upload-date").max = new Date().toISOString().slice(0, 10);
$("upload-date").addEventListener("change", () => { if ($("upload-date").value) $("upload-year").value = $("upload-date").value.slice(0, 4); });
$("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const after = $("upload-after").files[0];
  const before = $("upload-before").files[0];
  const status = $("upload-status");
  if (!after) { status.textContent = "Pick an after photo first."; return; }
  const where = $("upload-place").value.trim();
  const yr = $("upload-year").value;
  const day = $("upload-date").value;
  const kind = $("upload-kind").value;
  if (!where) { status.textContent = "Say where the photos were taken."; return; }
  if (!/^\d{4}$/.test(yr) || +yr > new Date().getFullYear()) { status.textContent = "Give the year it happened."; return; }
  if (day && day.slice(0, 4) !== yr) { status.textContent = "The day and the year don't match."; return; }
  status.textContent = `Finding ${where}…`;
  const r = await fetch(`/api/places?q=${encodeURIComponent(where)}`).catch(() => ({ ok: false }));
  const place = r.ok ? (await r.json())[0] : null;
  if (!place) { status.textContent = r.ok ? `Couldn't find ${where}. Try adding the state or country.` : "Place search isn't answering; try again in a moment."; return; }
  // a disaster Landfall already has here that year: use it (its photos, dates and flood marks)
  const known = (state.storms || []).find((s) => place.disasters.includes(s.key) && s.landfall.startsWith(yr) && (s.kind || "hurricane") === kind && (!day || Math.abs(new Date(day) - new Date(s.landfall)) < 21 * 864e5));
  const event = known ? null : { kind, date: day || yr, name: $("upload-name").value.trim() };
  const anyway = e.submitter && e.submitter.id === "upload-anyway";
  status.textContent = anyway ? "Uploading…" : "Uploading… checking the photo was taken from above.";
  const put = putUpload;
  try {
    const a = early && early.file === after ? await early.sent.catch(() => put(after, "side=after")) : await put(after, anyway ? "side=after&check=false" : "side=after");
    // a photo from the street or a screenshot can't be found on the map: say so
    // now, not after a minute of searching, and let them go on if they disagree
    if (a.check && !a.check.usable && !anyway) {
      status.textContent = `${a.check.model || "Muse Wonder"} says this photo probably won't work: ${a.check.reason || "it doesn't look like it was taken from above."} I need one taken looking down from a drone, plane or satellite.`;
      $("upload-anyway").hidden = false;
      return;
    }
    $("upload-anyway").hidden = true;
    if (a.check && a.check.shows) $("upload").title = `${a.check.model || "Muse Wonder"}: ${a.check.shows}`;
    if (before) await put(before, `side=before&id=${a.id}`);
    state.upload = { id: a.id, url: URL.createObjectURL(after), before: !!before, event, gps: a.gps, check: a.check };
  } catch (err) {
    status.textContent = `Couldn't upload: ${err.message}`;
    return;
  }
  status.textContent = "";
  $("upload-form").hidden = true;
  $("upload").textContent = before ? "Photos ready" : "Photo ready";
  $("upload").classList.add("on");
  const [w, s, ea, n] = place.bbox;
  map.fitBounds([[s, w], [n, ea]], { maxZoom: 17 });
  $("place").value = place.short || place.label;
  if (known && state.toStorm) state.toStorm(known.key);
  else {
    state.menus.showEvent(event.name || `${yr} ${kind}`, yr);
    // no disaster photos here: show the spot as it was before, to find where the photo was taken
    const at = `lon=${place.lon}&lat=${place.lat}&date=${day || yr + "-01-01"}`;
    fetch(`/api/wayback?${at}`).then((r) => (r.ok ? r.json() : null)).then((w) => { if (w && state.upload) setBeforeTiles(w); }).catch(() => {});
  }
  const what = known ? `${known.name} (${yr})` : event.name || `the ${yr} ${kind}`;
  // the agent finds where in the town it was taken, then assesses it: nothing to draw.
  // The photo's own GPS or a street address narrow the search to the blocks around it.
  const near = (lat, lon, km) => {
    const dy = km / 2 / 111.32, dx = dy / Math.cos((lat * Math.PI) / 180);
    return [lon - dx, lat - dy, lon + dx, lat + dy];
  };
  const spanKm = (b) => Math.max((b[2] - b[0]) * 111.32 * Math.cos((place.lat * Math.PI) / 180), (b[3] - b[1]) * 111.32);
  const gps = state.upload.gps;
  state.box = gps ? near(gps[0], gps[1], 1.2) : place.address || spanKm(place.bbox) < 2 ? near(place.lat, place.lon, 2) : place.bbox;
  if (gps || place.address) map.fitBounds([[state.box[1], state.box[0]], [state.box[3], state.box[2]]]);
  state.findUpload = true;
  $("input").value = `Find where my ${before ? "photos were" : "photo was"} taken in ${place.short || place.label} and check the buildings in ${before ? "them" : "it"}`;
  send();
});

// ---------------------------------------------------------------- conversation
function scroll() { const l = $("log"); l.scrollTop = l.scrollHeight; }
function add(el) { $("log").appendChild(el); scroll(); return el; }
function div(cls, html) { const d = document.createElement("div"); d.className = cls; if (html != null) d.innerHTML = html; return d; }
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]); }

function linkIds(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const hits = [];
  while (walker.nextNode()) if (/\bb\d{3}\b/.test(walker.currentNode.nodeValue)) hits.push(walker.currentNode);
  for (const node of hits) {
    const frag = document.createDocumentFragment();
    node.nodeValue.split(/(\bb\d{3}\b)/).forEach((part) => {
      if (/^b\d{3}$/.test(part) && state.features[part]) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "bid"; b.textContent = part;
        b.addEventListener("click", () => openBuilding(part));
        frag.appendChild(b);
      } else frag.appendChild(document.createTextNode(part));
    });
    node.replaceWith(frag);
  }
}
function agentMessage(text) {
  const el = div("msg agent");
  // web search answers bring outside text and links: strip any markup that isn't text
  const html = window.marked ? marked.parse(text || "") : esc(text);
  el.innerHTML = window.DOMPurify ? DOMPurify.sanitize(html) : window.marked ? esc(text) : html;
  el.querySelectorAll("a[href^='http'], a[href^='/api/']").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
  linkIds(el);
  return add(el);
}
function suggestions(list) {
  const box = div("suggest");
  list.forEach((t) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = t;
    b.addEventListener("click", () => { $("input").value = t; send(); });
    box.appendChild(b);
  });
  add(box);
}

// The run log: when the agent assesses a new area, a plan card lists its steps
// and ticks them off as they finish, so anyone watching sees where it is and
// what it has done; each step's card below holds the details.
const PLAN = ["locate_imagery", "prepare_area", "measure_structures", "measure_flood", "look_for_debris", "draft_categories", "estimate_costs_and_needs"];
let plan = null;
function planStep(name, status) {
  if (!PLAN.includes(name)) return;
  if (!plan || (name === PLAN[0] && status === "running")) {
    const el = div("plan");
    el.innerHTML = `<div class="plan-head"><b>My plan</b><span class="meta"></span></div><ol>${PLAN.map((t) => `<li data-tool="${t}"><span class="mark"></span>${esc(STEP[t])}</li>`).join("")}</ol>`;
    plan = { el, t0: performance.now(), sam: 0, wonder: state.upload && state.upload.check ? state.upload.check.model || "Muse Wonder" : null, timer: setInterval(() => { el.querySelector(".meta").textContent = `${Math.round((performance.now() - plan.t0) / 1000)}s`; }, 1000) };
    add(el);
  }
  const li = plan.el.querySelector(`li[data-tool="${name}"]`);
  li.className = status;
  if (status !== "running" && (name === PLAN[PLAN.length - 1] || status === "failed")) {
    clearInterval(plan.timer);
    metaUsed(plan);
    plan = null;
  }
}
// at the end of a run, which of Meta's models did what in it
function metaUsed(p) {
  const tr = p.trails || [];
  const by = (name) => tr.filter((t) => t.some((x) => modelName(x.model) === name)).length;
  const parts = [
    p.wonder && `${p.wonder} checked the photo was taken from above`,
    p.sam && `Segment Anything 3.1 outlined buildings, debris and tarps in ${p.sam} images`,
    tr.length && `Muse Spark Open judged ${by("Muse Spark Open")} buildings and ran this plan`,
    by("Muse Spark") && `Muse Spark gave a second opinion on ${by("Muse Spark")} hard ${by("Muse Spark") === 1 ? "one" : "ones"}`,
    tr.length && "Muse Spark is rewriting each note in everyday words",
  ].filter(Boolean);
  if (parts.length) p.el.insertAdjacentHTML("beforeend", `<p class="meta-used"><b>Meta models in this run:</b> ${esc(parts.join("; "))}.</p>`);
}
const SHORT = { "flood rule": "the flood rule", "satellite rule": "the satellite rule", "photo rule": "the one-photo rule", "cloud check": "the cloud check" };
function trailText(id, trail) {
  // "b094: Muse Spark Open said destroyed, the second check objected; Muse Spark said badly damaged"
  const said = (c) => (LABEL[c] || c).toLowerCase();
  const parts = trail.map((t, i) => t.error ? `${modelName(t.model)} didn't answer`
    : SHORT[t.model] ? `${SHORT[t.model]} ${t.said ? `raised it to ${said(t.said)}` : "sent it for a visit"}`
    : i && trail[i - 1].model === t.model ? `it changed its answer to ${said(t.said)}${t.objected ? ", and the second check still objected" : ""}`
    : `${modelName(t.model)} said ${said(t.said)}${t.objected ? ", the second check objected" : ""}`);
  return `${id}: ${parts.join("; ")}`;
}
// only the buildings where something happened beyond one clean answer
const notable = (trail) => trail.length > 1 || trail.some((t) => t.objected || t.error);

let current = null; // the step card for the running tool
function startStep(name, args) {
  const d = document.createElement("details");
  d.className = "step running";
  const extra = args && Object.keys(args).length ? esc(JSON.stringify(args)) : "";
  d.innerHTML = `<summary><span class="dot"></span><span class="name">${esc(STEP[name] || name)}</span><span class="meta">${extra}</span></summary><div class="lines"></div>`;
  d.dataset.tool = name;
  if (name === "draft_categories") {
    d.open = true;
    d.insertAdjacentHTML("beforeend", `<div class="drafts"></div>`);
  }
  current = { el: d, t0: performance.now(), trails: [] };
  planStep(name, "running");
  return add(d);
}
function stepLine(text) {
  if (!current) return;
  current.el.querySelector(".lines").appendChild(div("", esc(text)));
}
function endStep(result) {
  if (!current) return;
  const failed = result && result.error;
  current.el.classList.remove("running");
  current.el.classList.add(failed ? "failed" : "done");
  const secs = ((performance.now() - current.t0) / 1000).toFixed(0);
  current.el.querySelector(".meta").textContent = `${secs}s`;
  if (failed) { stepLine(result.error); current.el.open = true; }  // show why without a click
  if (current.trails.length) {
    // the draft step's tally: who judged, how often the stronger model was called, how often the checker pushed back
    const tr = current.trails;
    const by = (name) => tr.filter((t) => t.some((x) => modelName(x.model) === name)).length;
    const objected = tr.filter((t) => t.some((x) => x.objected)).length;
    const changed = tr.filter((t) => new Set(t.filter((x) => x.said).map((x) => x.said)).size > 1).length;
    stepLine(`${by("Muse Spark Open")} buildings judged by Muse Spark Open; ${by("Muse Spark")} hard ones also went to Muse Spark; the second check pushed back on ${objected}, and ${changed} ${changed === 1 ? "call was" : "calls were"} changed because of it.`);
  }
  planStep(current.el.dataset.tool, failed ? "failed" : "done");
  current = null;
}

function describeProgress(ev) {
  switch (ev.event) {
    case "buildings": return state.upload ? `Found ${ev.found} buildings in the photo; checking ${ev.kept}` : `Found ${ev.found} buildings in the box; checking ${ev.kept}`;
    case "photos": return `Photos: ${ev.note}`;
    case "detect": return `Looking for buildings in the photo, piece by piece (${ev.tiles} pieces)`;
    case "imagery": return `${ev.side === "post" ? "After" : "Before"}: ${ev.source}`;
    case "aligned": return `Matched ${ev.matched} buildings between the two photos, ${ev.from_neighbors} more using the houses next door; ${ev.unaligned} couldn't be matched`;
    case "sam":
      if (plan) plan.sam += ev.calls || 0;
      return `Segment Anything 3.1 is outlining ${ev.prompts.join(", ")} in ${ev.calls} images`;
    case "structure_loss": return `Measured ${ev.measured} of ${ev.of} buildings. Mostly gone: ${ev.over_60.join(", ") || "none"}. Partly gone: ${ev.over_25.join(", ") || "none"}`;
    case "flood_source": return ev.error ? ev.error : `${ev.source}: ${ev.elev_ft} ft NAVD88`;
    case "flood": return ev.error ? ev.error : `Flood water reached ${ev.flooded} of ${ev.of} buildings, up to ${ev.max_ft} ft deep`;
    case "debris": return `Debris piles at: ${ev.debris.join(", ") || "none found"}. Roof tarps at: ${ev.tarps.join(", ") || "none found"}`;
    case "assess_plan": return `Judging ${ev.buildings} buildings, worst-looking first: ${ev.first.join(", ")}…`;
    case "assessed": return `Done: ${Object.entries(ev.counts).map(([k, v]) => `${v} ${(LABEL[k] || k).toLowerCase()}`).join(", ")}; ${ev.review} need a visit to confirm`;
    case "building_failed": return `${ev.id} failed: ${ev.error}`;
    case "warning": return `Note: ${ev.text}`;
    default: return null;
  }
}

function handle(ev) {
  switch (ev.kind) {
    case "thought":
      add(div("thought", esc(ev.text)));
      break;
    case "tool":
      startStep(ev.name, ev.args);
      break;
    case "progress": {
      if (ev.event === "building") {
        const grid = current && current.el.querySelector(".drafts");
        if (grid) {
          const c = document.createElement("button");
          c.type = "button";
          c.className = `chip ${ev.category}${ev.needs_human ? " review" : ""}`;
          c.style.setProperty("--c", `var(--${ev.category})`);
          c.textContent = ev.id;
          c.title = `${LABEL[ev.category]} (${ev.confidence})${ev.revisions ? `, revised ${ev.revisions}×` : ""}: ${ev.evidence}`;
          c.addEventListener("click", () => openBuilding(ev.id));
          grid.appendChild(c);
          scroll();
        }
        if (current && ev.trail) {
          current.trails.push(ev.trail);
          if (plan) (plan.trails = plan.trails || []).push(ev.trail);
          if (notable(ev.trail)) stepLine(trailText(ev.id, ev.trail));
        }
        paintBuilding(ev.id, { category: ev.category, needs_human: ev.needs_human, confidence: ev.confidence, evidence: ev.evidence });
      } else {
        const line = describeProgress(ev);
        if (line) stepLine(line);
      }
      break;
    }
    case "tool_result":
      if (ev.name === "get_building" && ev.result && ev.result.id) focusBuilding(ev.result.id);
      // the pages a web search read: listed under the answer, straight from the search
      if (ev.name === "find_help" && ev.result && ev.result.sources) state.sources = (state.sources || []).concat(ev.result.sources);
      endStep(ev.result);
      break;
    case "groups":
      showGroups(ev);
      break;
    case "area":
      state.area = ev.name;
      state.flight = ev.flight;
      setFlight(ev.flight);
      break;
    case "buildings":
      state.area = ev.area;
      // the new area joins the Area menu, picked, named after the place searched
      if (ev.area && ![...$("area").options].some((o) => o.value === ev.area)) {
        const kind = ev.area.startsWith("upload_") ? "your photos" : "your box";
        areaLabels[ev.area] = areaLabels[ev.area] || `${$("place").value.trim() || "New area"}, ${kind}`;
        $("area").insertAdjacentHTML("beforeend", `<option value="${esc(ev.area)}">${esc(areaLabels[ev.area])}</option>`);
        // the server names the place in a moment (from the map's address search): use that name
        const area = ev.area;
        setTimeout(() => fetch("/api/areas").then((r) => r.json()).then((rows) => {
          const row = rows.find((x) => x.name === area);
          const opt = [...$("area").options].find((o) => o.value === area);
          if (row && row.label && opt) opt.textContent = areaLabels[area] = `${row.label}, ${kind}`;
        }).catch(() => {}), 4000);
      }
      if (ev.area) $("area").value = ev.area;
      if (state.upload) {
        // found and laid out: the photos are used; if not found they stay, to drag a box over the spot
        state.upload = null;
        $("upload").textContent = "Use my photos";
        $("upload").classList.remove("on");
      }
      loadBuildings(true);
      if (!state.flight) setOverlay(ev.area);
      break;
    case "message":
      if (ev.area && ev.area !== state.area) { state.area = ev.area; }
      loadBuildings(false).then(() => {
        const el = agentMessage(ev.text);
        const src = (state.sources || []).filter((x) => /^https:\/\//.test(x.url));
        state.sources = null;
        if (src.length) {
          el.insertAdjacentHTML("beforeend", `<p class="sources"><b>Sources (web search):</b></p><ul class="sources">${src.map((x) => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title || x.url)}</a></li>`).join("")}</ul>`);
          scroll();
        }
      });
      break;
    case "error":
      add(div("msg error", esc(ev.text)));
      break;
    case "idle":
      setBusy(false);
      break;
  }
}

function setBusy(b) {
  state.busy = b;
  $("send").disabled = b;
  $("send").textContent = b ? "Working…" : "Send";
}

async function send(e) {
  if (e) e.preventDefault();
  const text = $("input").value.trim();
  if (!text || state.busy) return;
  if (state.box && !state.upload && (!$("storm").value || $("storm").value === EVENT)) {
    add(div("msg error", "A box checks damage in photos taken after a disaster, so it needs one from the Disaster menu. To see how these buildings would hold up before anything happens, turn on the 1-mile grid and click a square instead."));
    if (state.cell) { state.cell.pending = false; state.cell.estimate = false; }  // or the next Send would carry the square too
    return;
  }
  const msg = div("msg user");
  msg.textContent = text;
  if (state.box) msg.insertAdjacentHTML("beforeend", `<span class="boxnote">${state.findUpload ? "+ your photo" : "+ the box on the map"}</span>`);
  add(msg);
  $("input").value = "";
  $("context").textContent = "";
  setBusy(true);
  let code = null;
  if (state.box && state.config.access_code_required) {
    code = stored("landfall-code") || (await askCode());
    // no code: the server replays the nearest finished example instead (mock mode, no AI calls)
  }
  const storm = $("storm").value === EVENT ? null : $("storm").value || null;
  const cell = state.cell && state.cell.pending ? { label: state.cell.label, polygon: state.cell.polygon, storm: $("storm").value || "", estimate: !!state.cell.estimate, upkeep: !!state.cell.upkeep } : null;
  if (state.cell) { state.cell.pending = false; state.cell.estimate = false; state.cell.upkeep = false; }
  const simNow = typeof simContext === "function" ? simContext() : null;  // your own disaster (sim.js), while its panel is open
  const body = { text, cell, sim: simNow, lang: lang(), box: state.box, storm: state.box ? storm : null, access_code: code, upload: state.box && state.upload ? state.upload.id : null, event: state.box && state.upload ? state.upload.event : null };
  if (state.box) { outlines.clearLayers(); state.features = {}; }
  if (state.box && state.upload && !state.findUpload) {
    // the photos are used once; the map shows the area's own copy when it's ready
    state.upload = null;
    $("upload").textContent = "Use my photos";
    $("upload").classList.remove("on");
  }
  state.box = null;
  state.findUpload = false;
  $("context").textContent = "";
  const r = await fetch(`/api/sessions/${state.sid}/turn`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    if (r.status === 403) store("landfall-code", null);
    add(div("msg error", esc((await r.json()).detail || r.statusText)));
    setBusy(false);
  } else if (code) store("landfall-code", code);
}
function askCode() {
  // asked in the chat, not a browser pop-up; resolves with the code, or null if they skip it
  return new Promise((resolve) => {
    const box = add(div("msg agent codeask", `<p>Assessing a new area runs the AI models, which costs money, so this public copy needs an access code. No code? Press Skip to watch a replay of a recorded run instead (no AI models are called).</p>
      <form class="coderow"><input type="password" autocomplete="off" placeholder="Access code" aria-label="Access code"><button class="send" type="submit">Assess</button><button class="linkish" type="button">Skip</button></form>`));
    const form = box.querySelector("form");
    const done = (v) => { form.remove(); resolve(v); };
    form.addEventListener("submit", (e) => { e.preventDefault(); const v = form.querySelector("input").value.trim(); if (v) done(v); });
    form.querySelector(".linkish").addEventListener("click", () => done(null));
    form.querySelector("input").focus();
  });
}
function stored(k) { try { return localStorage.getItem(k); } catch { return null; } }
function store(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* private window */ } }
$("compose").addEventListener("submit", send);
$("input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) send(e); });

// ---------------------------------------------------------------- building card
function focusBuilding(id) {
  const layer = state.features[id];
  if (layer) map.fitBounds(layer.getBounds(), { maxZoom: 19, padding: [120, 120] });
}
async function openBuilding(id) {
  focusBuilding(id);
  const layer = state.features[id];
  const p = layer ? layer.feature.properties : { id };
  const r = await fetch(`/api/areas/${state.area}/buildings/${id}`);
  const a = r.ok ? await r.json() : null;
  // A drawn area lives on the server's disk, which the free host wipes when
  // it restarts (an update, a long idle, running out of memory).
  const gone = !r.ok && !(await fetch("/api/areas").then((x) => x.json()).catch(() => [])).some((x) => x.name === state.area);
  const cat = a ? a.category : p.category;
  const trace = (a && a.trace) || [];
  // every area gets the same rows in the same order; what we can't know there says so
  const us = !(state.spec && state.spec.imagery === "maxar");
  const need = a && a.need;
  const cost = a && a.cost;
  const rows = [
    ["How sure", a && a.confidence != null ? `${Math.round(a.confidence * 100)}%` : "–"],
    ["Judged by", a ? modelName(a.decided_by) : "–"],
    ["Building missing", a && a.structure_loss != null ? `${Math.round(a.structure_loss * 100)}%` : "not measured"],
    ...(a && a.street_photos && a.street_seen ? [["Seen from the street", (a.street_seen.walls || a.street_seen.foundation) ? [a.street_seen.walls ? "walls or siding torn open" : "", a.street_seen.foundation ? "shifted on or off its foundation" : ""].filter(Boolean).join("; ") + " (damage the air can't see)" : "no wall or foundation damage seen"]] : []),
    ["Debris in yard", a && a.debris_share ? `${Math.round(a.debris_share * 100)}%` : "none found"],
    ["Flooded", a && a.flood ? a.flood.label.replace(/^Flooded: /, "yes: ") : a && a.flood_ft != null && a.flood_ft >= 0.5 ? "yes (not counted as damage)" : "no"],
    ["Flood water outside", a && a.flood_ft != null ? `${a.flood_ft.toFixed(1)} ft deep` : us ? "none measured here" : "unknown (not measured here)"],
    ["Built", a && a.built && (a.built.year_built || a.built.block_median_year_built) ? (a.built.year_built ? String(a.built.year_built) : `around ${a.built.block_median_year_built} (typical for the block)`) + (a.built.code_era ? `, ${a.built.code_era}` : "") : us ? "unknown (no property record)" : "unknown (no property records)"],
    ["Made of", a && a.built && a.built.material ? a.built.material + (a.built.material_source && /Inventory/.test(a.built.material_source) ? " (national inventory, often wrong)" : "") : "unknown"],
    ...(a && a.built && a.built.fire && Object.keys(a.built.fire).length ? [["Fire features", Object.entries(a.built.fire).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join("; ") + " (CAL FIRE inspection)"]] : []),
    ["Stands on", a && a.built && a.built.foundation ? a.built.foundation + (a.built.stories ? `, ${a.built.stories} ${a.built.stories === 1 ? "story" : "stories"}` : "") + (a.built.foundation_source && /Inventory/.test(a.built.foundation_source) ? " (national inventory, often wrong)" : "") : "unknown"],
    ["Floor height", a && a.record && a.record.basis ? a.record.basis : us ? "unknown" : "unknown (no property records)"],
    ["Water inside", !us ? "unknown" : need && need.water_inside_ft[1] > 0 ? `${need.water_inside_ft[0].toFixed(1)}–${need.water_inside_ft[1].toFixed(1)} ft (estimate)` : "none"],
    ["Homes", need ? (need.households ? `${need.households}${need.likely_displaced ? ", likely can't live there now" : need.possibly_displaced ? ", may not be able to live there now" : ""}` : "none (not a home)") : "–"],
    ["Repair cost", cost ? (cost.cost_high_usd ? `${usd(cost.cost_low_usd)}–${usd(cost.cost_high_usd)} (building worth ${usd(cost.value_usd)})` : `none seen (building worth ${usd(cost.value_usd)})`) : "–"],
    ["Repairs over half its worth?", !us ? "US rule, not used here" : cost ? (cost.substantial_damage_likely ? "likely: rebuilding may have to meet flood rules" : cost.substantial_damage_possible ? "possibly: rebuilding may have to meet flood rules" : "no") : "–"],
    ...(a && a.demolished ? [["Note", "gone before the disaster (demolished)"]] : []),
  ];
  $("card-body").innerHTML = `
    <h2>Building ${esc(id)} ${cat ? `<span class="pill ${cat}" style="--c:var(--${cat})" title="FEMA category: ${FEMA[cat]}">${LABEL[cat]}</span>` : ""}${a && (a.flood || (a.flood_ft || 0) >= 0.5) ? `<span class="pill" style="--c:var(--flood, #2b6cb0)" title="Flood water stood here. Flooding is stated on its own and not counted in the damage category.">Flooded</span>` : ""}${a && a.needs_human ? `<span class="pill" style="--c:var(--review)" title="A person should visit to confirm">Needs a visit</span>` : ""}</h2>
    <img src="/api/areas/${state.area}/pair/${id}.jpg" alt="Before and after photos of ${esc(id)}">
    <div class="cap"><span>Before${a && a.photos ? ": " + esc(shortSource(a.photos.before)) : ""}</span><span>After${a && a.photos ? ": " + esc(shortSource(a.photos.after)) : ""}</span></div>
    <p>${a ? esc(a.plain || a.evidence) : gone ? "This area was lost when the site restarted. Draw the box again to redo it." : "Not checked yet. The check of this area is still running, or it stopped before it reached this building; the chat shows which step it is on."}</p>
    ${a ? `<dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""}
    ${a ? `<p><a class="packet" href="${packetUrl(state.area, id)}" target="_blank" rel="noopener">Printable page for an insurance or aid claim</a></p>` : ""}
    ${trace.length ? `<div class="trace"><b>How this was decided</b>${a.plain ? `<div class="t">The AI's own note: ${esc(a.evidence)}</div>` : ""}${trace.map(traceRow).join("")}</div>` : ""}`;
  $("card").hidden = false;
}
function modelName(m) {
  const id = String(m || "").split("/").pop();
  if (/spark-open/i.test(id)) return "Muse Spark Open";
  if (/muse-spark/i.test(id)) return "Muse Spark";
  return id || "–";
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function shortSource(s) {
  // "Maxar WV02 2025-10-31 (1030..., 0.49 m)" -> "Maxar, Oct 2025"; "USDA NAIP, 2023-02-15" -> "NAIP, Feb 2023"
  const d = String(s).match(/(\d{4})-(\d{2})-\d{2}/);
  const who = /maxar/i.test(s) ? "Maxar" : /naip/i.test(s) ? "NAIP" : /noaa/i.test(s) ? "NOAA" : String(s).split(" (")[0];
  return d ? `${who}, ${MONTHS[+d[2] - 1]} ${d[1]}` : who;
}
function usd(x) {
  if (x == null) return "?";
  if (x === 0) return "$0";
  return x >= 1e6 ? `$${(x / 1e6).toFixed(1)}M` : `$${Math.round(x / 1e3)}k`;
}
function traceRow(t) {
  if (t.model === "satellite rule") return `<div class="t">Satellite photos aren't sharp enough to be sure, so a person should visit.</div>`;
  if (t.model === "flood rule") return `<div class="t">Flood water stood around it, so it was raised from ${esc(String(t.raised_from).toLowerCase())} to ${esc(String(t.to).toLowerCase())}.</div>`;
  if (t.error) return `<div class="t">${esc(modelName(t.model))}: answer couldn't be read, so it was asked again.</div>`;
  const a = t.answer || {};
  const obj = (t.verifier || []).map((o) => `<div class="obj">Second check: ${esc(o)}</div>`).join("");
  return `<div class="t"><div><b>${esc(modelName(t.model))}</b> said ${esc((LABEL[String(a.category || "").toLowerCase()] || String(a.category || "")).toLowerCase())} (${Math.round((a.confidence || 0) * 100)}% sure)</div>${obj || "<div>Second check: agreed.</div>"}</div>`;
}
$("card-close").addEventListener("click", () => { $("card").hidden = true; });

// ---------------------------------------------------------------- voice
let rec = null;
$("mic").addEventListener("click", async () => {
  if (rec) { rec.stop(); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { $("context").textContent = "Microphone not available."; return; }
  const chunks = [];
  rec = new MediaRecorder(stream);
  rec.ondataavailable = (e) => chunks.push(e.data);
  rec.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    rec = null;
    $("mic").classList.remove("rec");
    $("context").textContent = "Turning your voice into text…";
    try {
      const wav = await toWav16k(new Blob(chunks));
      const r = await fetch("/api/transcribe", { method: "POST", headers: { "content-type": "audio/wav", "x-sample-rate": "16000" }, body: wav });
      const { text } = await r.json();
      $("context").textContent = "";
      if (text) { $("input").value = text; send(); }
      else $("context").textContent = "Didn't catch that.";
    } catch (err) { $("context").textContent = "Couldn't make out the recording. Try again, or type your question."; }
  };
  rec.start();
  $("mic").classList.add("rec");
  $("context").textContent = "Listening… click the mic again to stop.";
});
async function toWav16k(blob) {
  const raw = await new AudioContext().decodeAudioData(await blob.arrayBuffer());
  const off = new OfflineAudioContext(1, Math.ceil(raw.duration * 16000), 16000);
  const src = off.createBufferSource();
  src.buffer = raw; src.connect(off.destination); src.start();
  const pcm = (await off.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + pcm.length * 2), v = new DataView(buf);
  const str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVEfmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, pcm.length * 2, true);
  pcm.forEach((x, i) => v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x)) * 0x7fff, true));
  return new Blob([buf], { type: "audio/wav" });
}

// ---------------------------------------------------------------- start
// area names: the place, "Cedar Key, Florida", once the server has looked it up
const areaLabels = {};
function areaLabel(name) { return areaLabels[name] || (/^upload_/.test(name) ? "Your uploaded photos" : title(name)); }
async function boot() {
  legend();
  // the three lookups don't depend on each other: ask for them together
  const [storms, config, areas] = await Promise.all(["/api/storms", "/api/config", "/api/areas"].map((u) => fetch(u).then((r) => r.json())));
  const year = (s) => s.landfall.slice(0, 4);
  const group = (label, rows) => (rows.length ? `<optgroup label="${label}">${rows.map((s) => `<option value="${s.key}">${esc(s.name)} (${esc(s.where)}, ${year(s)})</option>`).join("")}</optgroup>` : "");
  // the Year menu narrows the Disaster menu to that year's disasters
  const years = [...new Set(storms.map(year))].sort().reverse();
  $("year").innerHTML = `<option value="">All years</option>` + years.map((y) => `<option>${y}</option>`).join("");
  const params = new URLSearchParams(location.search);
  if (years.includes(params.get("year"))) $("year").value = params.get("year");
  const withYear = (q) => q + ($("year").value ? `&year=${$("year").value}` : "");
  function stormMenu() {
    const y = $("year").value;
    const shown = storms.filter((s) => !y || year(s) === y);
    const hurricanes = shown.filter((s) => (s.kind || "hurricane") === "hurricane");
    // nothing picked yet, or a disaster Landfall has no photos of: say so rather than show another one
    const ev = state.event;
    $("storm").innerHTML =
      `<option value="">Search or pick a disaster…</option>` +
      (ev && (!y || ev.year === y) ? `<option value="${EVENT}">${esc(ev.name)} (your photos, ${ev.year})</option>` : "") +
      group("Hurricanes in the US (photos from planes)", hurricanes.filter((s) => s.imagery === "noaa")) +
      group("Hurricanes elsewhere (satellite photos)", hurricanes.filter((s) => s.imagery === "maxar")) +
      [["wildfire", "Wildfires"], ["earthquake", "Earthquakes"], ["flood", "Floods"]].map(([k, label]) => group(label, shown.filter((s) => s.kind === k))).join("");
  }
  function showStorm(key) {
    // the Year menu follows the disaster on the map, so every menu says the same thing
    const s = storms.find((x) => x.key === key);
    if (!s) return showUnknown();
    state.event = null;
    $("year").value = year(s);
    stormMenu();
    $("storm").value = key;
  }
  function showEvent(name, y) {
    // a disaster the uploader described: on the menu for as long as it's on the map
    state.event = { name: name.charAt(0).toUpperCase() + name.slice(1), year: y };
    if (![...$("year").options].some((o) => o.value === y)) $("year").insertAdjacentHTML("beforeend", `<option>${esc(y)}</option>`);
    $("year").value = y;
    stormMenu();
    $("storm").value = EVENT;
  }
  function showUnknown() {
    state.event = null;
    $("year").value = "";
    stormMenu();
    $("storm").value = "";
  }
  state.menus = { showStorm, showEvent, showUnknown };
  stormMenu();
  // the upload form ties photos to a disaster on the menu when one matches
  state.storms = storms;
  state.toStorm = (key) => {
    showStorm(key);
    const s = storms.find((x) => x.key === key);
    if (s.imagery === "noaa") setFlight(null, true);
    else setStormTiles(s);
  };
  state.config = config;
  const at = params.get("at");
  const fit = params.get("fit");
  const pick = at || fit ? null : areas.find((a) => a.name === params.get("area")) || areas.find((a) => a.name === "cedar_key" && a.assessed) || null;
  const session = fetch("/api/sessions", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ area: pick && pick.assessed ? pick.name : null }) }).then((r) => r.json());
  state.area = pick && pick.assessed ? pick.name : null;
  const done = areas.filter((a) => a.assessed);
  // the shipped examples keep their plain names; areas people drew or
  // uploaded say so, numbered when one town has several
  const mine = (a) => /^(box|upload)_/.test(a.name);
  const seen = {};
  done.forEach((a) => {
    const base = a.label || title(a.name);
    if (!mine(a)) {
      areaLabels[a.name] = done.some((b) => b !== a && !mine(b) && (b.label || title(b.name)) === base) ? title(a.name) : base;
      return;
    }
    const kind = a.name.startsWith("upload_") ? "uploaded photos" : "drawn area";
    const k = `${base}|${kind}`;
    seen[k] = (seen[k] || 0) + 1;
    areaLabels[a.name] = `${base}, ${kind}${seen[k] > 1 ? ` ${seen[k]}` : ""}`;
  });
  const opts = (rows) => rows.map((a) => `<option value="${esc(a.name)}">${esc(areaLabel(a.name))}</option>`).join("");
  const ours = done.filter(mine);
  $("area").innerHTML = `<option value="">Pick one…</option><optgroup label="Examples">${opts(done.filter((a) => !mine(a)))}</optgroup>`
    + (ours.length ? `<optgroup label="Added by visitors">${opts(ours)}</optgroup>` : "");
  if (pick) $("area").value = pick.name;
  $("area").addEventListener("change", () => { if ($("area").value) location.search = withYear(`?area=${encodeURIComponent($("area").value)}`); });
  // picking a disaster goes there: its finished example area, else where its photos are
  const KIND_WORDS = {
    hurricane: "hurricane cyclone typhoon storm tropical wind",
    wildfire: "wildfire fire fires burn burned",
    earthquake: "earthquake quake quakes seismic",
    flood: "flood floods flooding flash river rain",
  };
  function matchDisasters(q) {
    const words = q.toLowerCase().split(/[\s,]+/).filter(Boolean);
    const text = (s) => `${s.name} ${s.where} ${year(s)} ${KIND_WORDS[s.kind || "hurricane"] || ""}`.toLowerCase();
    // every word must appear; "floods" also finds "flood"
    const has = (t, w) => t.includes(w) || (w.length > 4 && w.endsWith("s") && t.includes(w.slice(0, -1)));
    return storms.filter((s) => words.every((w) => has(text(s), w))).sort((a, b) => b.landfall.localeCompare(a.landfall));
  }
  function goToStorm(key) {
    const own = done.filter((a) => a.spec && a.spec.storm === key);
    const example = own.find((a) => !/^(box|upload)_/.test(a.name)) || own[0];
    if (example) { location.search = withYear(`?area=${encodeURIComponent(example.name)}`); return; }
    const s = storms.find((x) => x.key === key);
    if (s && s.view && s.view.length) location.search = withYear(`?at=${s.view.join(",")}&storm=${encodeURIComponent(key)}`);
  }
  $("storm").addEventListener("change", () => { if ($("storm").value && $("storm").value !== EVENT) goToStorm($("storm").value); });
  $("year").addEventListener("change", () => {
    stormMenu();
    const first = $("storm").querySelector(`option:not([value=""]):not([value="${EVENT}"])`);
    if ($("year").value && first) goToStorm(first.value);  // the year's newest disaster
  });
  // place search: go there, with the disaster that has photos of it
  $("place-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("place").value.trim();
    const list = $("place-results");
    if (!q) return;
    list.hidden = false;
    // disasters by name, kind, place or year ("Helene", "earthquake", "Spain flood", "2024"),
    // shown at once; places follow when the place search answers
    const hits = matchDisasters(q);
    const name = (key) => (storms.find((x) => x.key === key) || {}).name;
    const render = (rows, tail) => {
      list.innerHTML =
        hits.map((s) => `<li tabindex="0" data-storm="${esc(s.key)}">${esc(s.name)}<small>Disaster · ${esc(s.where)}, ${year(s)}</small></li>`).join("") +
        rows
          .map((p, i) => `<li tabindex="0" data-i="${i}">${esc(p.short || p.label)}<small>${p.disasters.length ? esc(p.disasters.map(name).join(", ")) : "Place · see how its buildings would hold up"}</small></li>`)
          .join("") +
        (tail ? `<li class="note">${tail}</li>` : "");
      list.querySelectorAll("li[tabindex]").forEach((li) => {
        const go = () => {
          if (li.dataset.storm) {
            $("year").value = "";  // the disaster's own year is set when the map opens
            goToStorm(li.dataset.storm);
            return;
          }
          const p = rows[+li.dataset.i];
          // the selected year's disaster if it has one here, else the newest
          const y = $("year").value;
          const key = p.disasters.find((k) => !y || year(storms.find((x) => x.key === k)) === y) || p.disasters[0];
          location.search = withYear(`?fit=${p.bbox.map((v) => v.toFixed(4)).join(",")}&place=${encodeURIComponent(p.short || q)}` + (key ? `&storm=${encodeURIComponent(key)}` : "") + (p.cc ? `&cc=${encodeURIComponent(p.cc)}` : ""));
        };
        li.addEventListener("click", go);
        li.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go(); });
      });
    };
    render([], "Searching places…");
    const r = await fetch(`/api/places?q=${encodeURIComponent(q)}`).catch(() => ({ ok: false }));
    if ($("place").value.trim() !== q) return;  // a newer search took over
    // the same town can come back twice (the town and its boundary): keep one
    let rows = (r.ok ? await r.json() : []).filter((p, i, all) => all.findIndex((o) => (o.short || o.label) === (p.short || p.label)) === i);
    // "earthquake" also names places somewhere; with disasters found, keep only places that have photos
    if (hits.length) rows = rows.filter((p) => p.disasters.length);
    if (!rows.length && !hits.length) { render([], r.ok ? "No place or disaster by that name." : "Search isn't answering; try again in a moment."); return; }
    render(rows, !r.ok && hits.length ? "Place search isn't answering right now." : "");
    if (rows.length + hits.length === 1) list.querySelector("li[tabindex]").click();
  });
  document.addEventListener("click", (e) => { if (!$("place-form").contains(e.target)) $("place-results").hidden = true; });
  if (pick) {
    state.spec = pick.spec;
    if (pick.spec && !pick.spec.storm && pick.spec.event_name) showEvent(pick.spec.event_name, pick.spec.landfall.slice(0, 4));
    else if (pick.spec) showStorm(pick.spec.storm);
    state.flight = pick.spec && pick.spec.noaa_flight;
    setFlight(state.flight);
    if (!state.flight) setOverlay(pick.name);  // start the photo tiles before the outlines
    await loadBuildings(true);
  } else {
    applyLayer();
  }
  const key = params.get("storm");
  if (at) {
    const [la, lo, z] = at.split(",").map(Number);
    map.setView([la, lo], z || 17);
  }
  if (fit) {
    const [w, s, e, n] = fit.split(",").map(Number);
    map.fitBounds([[s, w], [n, e]], { maxZoom: 16 });
    $("place").value = params.get("place") || "";
  }
  if ((at || fit) && key && storms.some((x) => x.key === key)) {
    showStorm(key);
    const s = storms.find((x) => x.key === key);
    if (s.imagery === "noaa") setFlight(null, true);  // every after-storm flight
    else setStormTiles(s);  // the after photos cut for this disaster
  } else if (at || fit) showUnknown();  // a place no disaster here has photos of
  state.sid = (await session).id;
  const ev = new EventSource(`/api/sessions/${state.sid}/events`);
  ev.onmessage = (m) => handle(JSON.parse(m.data));
  if (pick && pick.assessed) {
    agentMessage(introFor(pick));
    suggestions(["Which buildings should be visited first?", "Write a short damage summary", "How many families may have lost their homes?", "Where can people here get help?"]);
  } else if (fit) {
    const place = params.get("place") || "this place";
    const s = storms.find((x) => x.key === key);
    agentMessage(
      s
        ? `Here's ${place}, with photos from after ${/^(Hurricane|Cyclone|Typhoon)/.test(s.name) ? "" : "the "}${s.name} (${year(s)}). Zoom in and draw a box around the buildings you want checked.`
        : params.get("cc") && params.get("cc") !== "us"
        ? `Here's ${place}. Landfall can only estimate damage before a disaster in the United States for now, because that's where it has a record of every building (when and how it was built). It also has no after-disaster photos here. Try a US town or address.`
        : `Here's ${place}. Click any square on the 1-mile grid to see how its buildings would hold up if a hurricane, tornado, earthquake, flood or wildfire hit. No disaster or photos needed. (Landfall has no after-disaster photos here, so drawing a box to check real damage won't work.)`
    );
    if (!s && !gridOn && (params.get("cc") || "us") === "us") { userTurned = true; setGrid(true); }
  } else {
    agentMessage("Search for a place or pick a disaster, then draw a box on the map, and I'll show how badly each building in it was damaged.");
  }
}
boot();
function introFor(pick) {
  // one format for every area: what was drafted, from which photos, and the tally
  const feats = Object.values(state.features).map((l) => l.feature.properties);
  const n = (c) => feats.filter((p) => p.category === c).length;
  const opt = $("storm").selectedOptions[0];
  // a disaster the uploader described isn't on the menu: use their name for it
  const named = pick.spec && !pick.spec.storm && pick.spec.event_name;
  const text = named || (opt ? opt.text : "");
  // "after Hurricane Helene", but "after the Myanmar earthquake"
  const storm = text ? (/^(Hurricane|Cyclone|Typhoon|the )/.test(text) ? "" : "the ") + text : "";
  const kind = pick.spec && pick.spec.imagery;
  const photos = kind === "maxar" ? "satellite photos from before and after"
    : kind === "photos" ? (pick.archive_before ? "your uploaded photo and an archive photo of the spot from before" : pick.uploaded_before ? "your uploaded before and after photos" : "your uploaded photo")
    : "photos taken from planes before and after";
  const tally = ["destroyed", "major", "minor", "affected", "none"].map((c) => `${n(c)} ${c === "none" ? "with no damage seen" : LABEL[c].toLowerCase()}`).join(", ");
  const check = feats.filter((p) => p.needs_human).length;
  return `I've checked **${feats.length} buildings in ${areaLabel(pick.name)}** after ${storm.split(" (")[0] || "the disaster"}, using ${photos}: ${tally}. ${check} should be visited by a person to confirm.`
    + checkedOwnWork(feats) + claimPage(feats, pick.name)
    + "\n\nAsk me anything about it in everyday words, by typing or with the microphone, or draw a new box on the map and I'll check that too.";
}
// what sets the drafts apart, said up front: every call was checked, and some changed because of it
function checkedOwnWork(feats) {
  const tr = feats.filter((p) => p.trail && p.trail.length);
  if (!tr.length) return "";
  const objected = tr.filter((p) => p.trail.some((t) => t.objected)).length;
  const second = tr.filter((p) => p.trail.some((t) => modelName(t.model) === "Muse Spark")).length;
  const first = (p) => (p.trail.find((t) => t.said) || {}).said;
  const changed = tr.filter((p) => first(p) && first(p) !== p.category);
  const sev = (c) => ORDER.indexOf(c);
  const ex = changed.slice().sort((a, b) => Math.max(sev(b.category), sev(first(b))) - Math.max(sev(a.category), sev(first(a))))[0];
  return `\n\n**I checked my own work.** A second check compared each of my calls with the measurements and questioned ${objected}; ${second} hard ones also went to a stronger model for a second opinion. `
    + (ex ? `I changed ${changed.length} ${changed.length === 1 ? "call" : "calls"} because of it, for example ${ex.id}: first ${LABEL[first(ex)].toLowerCase()}, now ${LABEL[ex.category].toLowerCase()}. ` : "")
    + "Click any building to see how its call was made.";
}
function claimPage(feats, area) {
  const worst = feats.filter((p) => p.category).sort((a, b) => ORDER.indexOf(b.category) - ORDER.indexOf(a.category))[0];
  if (!worst || ORDER.indexOf(worst.category) < ORDER.indexOf("minor")) return "";
  return `\n\n**Ready for a claim:** every building has a printable page for an insurance or aid claim, with its photos and the reasons. [Open the page for the most damaged building](${packetUrl(area, worst.id)}).`;
}
function title(name) { return name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()); }

// ---------------------------------------------------------------- language
// Many families in the storm areas speak Spanish or Haitian Creole: the agent
// answers in the chosen language and claim pages open translated (by Muse Spark,
// with the English original linked). The rest of the page stays in English.
const SAID = {
  es: "Ahora respondo en español, y las páginas para reclamos se abren en español. Puede escribir o hablar en español.",
  ht: "Kounye a m ap reponn an kreyòl ayisyen, epi paj pou reklamasyon yo ap louvri an kreyòl. Ou ka ekri oswa pale an kreyòl.",
};
function lang() { return $("lang").value; }
function packetUrl(area, id) {
  return `/api/areas/${encodeURIComponent(area)}/packet/${id}${lang() === "en" ? "" : `?lang=${lang()}`}`;
}
try { const saved = localStorage.getItem("landfall-lang"); if (saved && SAID[saved]) $("lang").value = saved; } catch (e) {}
$("lang").addEventListener("change", () => {
  try { localStorage.setItem("landfall-lang", lang()); } catch (e) {}
  if (SAID[lang()]) agentMessage(SAID[lang()]);
  else agentMessage("I'll answer in English, and claim pages open in English.");
});

// ---------------------------------------------------------------- street-survey areas
// Where a 360-degree street-photo survey is planned (landfall/survey.py): a
// dashed outline, and up close one dot per building with its county record,
// colored by how old the roof is.
const surveyLayer = L.layerGroup().addTo(map);
const surveyDots = L.layerGroup().addTo(map);
let surveyList = null;
const surveyPts = {};
const ROOF_AGE_BINS = [[10, "#2a9d8f", "under 10 years"], [20, "#e9c46a", "10 to 19 years"], [1e9, "#e76f51", "20 years or more"]];
const roofColor = (c) => (c.roof_years_old == null ? "#9aa0a6" : ROOF_AGE_BINS.find(([lim]) => c.roof_years_old < lim)[1]);
function surveyCard(c) {
  const fact = (k, v, src, why) => (v ? `<div class="tfact"><span>${k}</span><b>${esc(String(v))}${src ? ` <em>· ${esc(src)}</em>` : ""}${why ? `<small>${esc(why)}</small>` : ""}</b></div>` : "");
  const kind0 = [c.structure, (c.use || "building").toLowerCase()].filter(Boolean).join(" ");
  const kind = kind0.charAt(0).toUpperCase() + kind0.slice(1);
  return `<div class="tcard">
    <div class="ttitle">${esc(kind)}${c.stories ? ` · ${c.stories} stor${c.stories === 1 ? "y" : "ies"}` : ""}</div>
    ${c.address ? `<div class="taddr">${esc(c.address)}</div>` : ""}
    ${countyFacts(c, fact)}
    ${fact("Flood zone", c.flood_zone, "FEMA", meaning("zone", c.flood_zone))}
    <p class="tnote">Pick the square around it to see its damage odds.</p>
  </div>`;
}
async function drawSurveys() {
  if (!surveyList) {
    surveyList = [];
    const r = await fetch("/api/surveys").catch(() => null);
    surveyList = r && r.ok ? await r.json() : [];
    for (const sv of surveyList) {
      const [w, s0, e, n] = sv.box;
      const rect = L.rectangle([[s0, w], [n, e]], { color: "#7b2cbf", weight: 2, dashArray: "6 6", fill: false, interactive: true });
      const c = sv.counts;
      rect.bindTooltip(`<b>${esc(sv.label)}</b><br>${c.with_building.toLocaleString()} buildings with county records: year built, walls, roofing, roof permits since ${sv.permits_since.slice(0, 4)}, flood zone.${sv.street_reads ? ` ${sv.street_reads.toLocaleString()} read from street photos.` : " Street photos to come."}<br><small>Zoom in to see each building, colored by roof age.</small>`, { sticky: true, direction: "top" });
      surveyLayer.addLayer(rect);
    }
  }
  surveyDots.clearLayers();
  $("survey-key").hidden = true;
  document.body.classList.remove("survey-dots");
  const b = map.getBounds();
  if (map.getZoom() < 16 || state.sim || (typeof sqView !== "undefined" && sqView === "buildings" && groupPoints.getLayers().length)) return;
  for (const sv of surveyList) {
    const [w, s0, e, n] = sv.box;
    if (!b.intersects(L.latLngBounds([[s0, w], [n, e]]))) continue;
    if (!surveyPts[sv.name]) {
      surveyPts[sv.name] = "loading";
      const r = await fetch(`/api/surveys/${sv.name}/buildings`).catch(() => null);
      surveyPts[sv.name] = r && r.ok ? await r.json() : [];
      return drawSurveys();
    }
    if (surveyPts[sv.name] === "loading") continue;
    for (const c of surveyPts[sv.name]) {
      if (!b.contains([c.lat, c.lon])) continue;
      const dot = L.circleMarker([c.lat, c.lon], { renderer: pointRenderer, radius: 4, weight: 1, color: "#111", fillOpacity: 0.9, fillColor: roofColor(c) });
      dot.on("mouseover", (ev) => { dot.setStyle({ radius: 7, weight: 2.5, color: "#fff" }); showCard(surveyCard(c), ev.originalEvent); });
      dot.on("mousemove", (ev) => placeCard(ev.originalEvent));
      dot.on("mouseout", () => { dot.setStyle({ radius: 4, weight: 1, color: "#111" }); hideCard(); });
      dot.on("click", (ev) => { L.DomEvent.stopPropagation(ev); showCard(surveyCard(c), ev.originalEvent); });
      surveyDots.addLayer(dot);
    }
  }
  $("survey-key").hidden = !surveyDots.getLayers().length;
  document.body.classList.toggle("survey-dots", surveyDots.getLayers().length > 0);
}
(() => {
  const key = document.createElement("div");
  key.id = "survey-key";
  key.className = "survey-key";
  key.hidden = true;
  key.innerHTML = `<div><b>Roof age</b> (county permits)</div>` + ROOF_AGE_BINS.map(([, col, t]) => `<span><i style="background:${col}"></i>${t}</span>`).join("") + `<span><i style="background:#9aa0a6"></i>unknown</span>`;
  map.getContainer().appendChild(key);
})();
map.on("moveend", drawSurveys);
drawSurveys();
