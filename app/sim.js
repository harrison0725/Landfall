// Make your own disaster: pick a kind, draw where it goes and how strong it is
// along the way, pick the squares (and buildings) to test, and run it. The
// server works out the wind, shaking or water at each building and its odds
// (landfall/simulate.py). Uses app.js's map, grid and helpers.
"use strict";

const SIM_KIND = {
  hurricane: { name: "Hurricane", moves: true, blurb: "Moves along a path. Set its top wind at each point: it can grow stronger or weaker as it goes.", tap: "Tap the map from where it starts to where it ends." },
  tornado: { name: "Tornado", moves: true, blurb: "Moves along a narrow path. Set its top wind and how wide it is at each point.", tap: "Tap the map from where it touches down to where it lifts." },
  earthquake: { name: "Earthquake", moves: false, blurb: "Starts where the fault breaks. Set how big it is; shaking fades with distance.", tap: "Tap where the fault breaks. Tap again to make the break longer, as in big earthquakes." },
  flood: { name: "Flood", moves: false, blurb: "Water stands this deep where you put it and fills every lower spot nearby.", tap: "Tap where the water is, like a river or bay. Tap more spots along a river; each can have its own depth." },
};
// Saffir-Simpson categories (1-minute wind, mph) and EF levels (3-second gust, mph)
const HU_CATS = [[157, "Category 5", "#7a1f3d"], [130, "Category 4", "#c1121f"], [111, "Category 3", "#e85d04"], [96, "Category 2", "#f48c06"], [74, "Category 1", "#ffba08"], [39, "Tropical storm", "#4cc9f0"], [0, "Tropical depression", "#8ecae6"]];
const EF_LEVELS = [[201, "EF5", "#7a1f3d"], [166, "EF4", "#c1121f"], [136, "EF3", "#e85d04"], [111, "EF2", "#f48c06"], [86, "EF1", "#ffba08"], [65, "EF0", "#4cc9f0"], [0, "Below EF0", "#8ecae6"]];
const levelOf = (kind, mph) => (kind === "tornado" ? EF_LEVELS : HU_CATS).find(([lo]) => mph >= lo);
const QUAKE_WORDS = [[8, "great"], [7, "major"], [6, "strong"], [5, "moderate"], [0, "light"]];
const SIM_MAX_SQUARES = 20;

const sim = {
  open: false, kind: null, path: [], squares: [], mode: "path", result: null, running: false, stale: false, error: null, test: "squares",
  forward: 14, size: "average", rain: "typical", magnitude: 6.8, ground: "firm", reach: 2, sel: 0, builtYear: null, whatIf: new Set(), y2050: false,
};
const simLayer = L.layerGroup().addTo(map);      // path, markers, bands
const simSqLayer = L.layerGroup().addTo(map);    // picked squares and their buildings
const simDots = L.layerGroup().addTo(map);       // results
// result dots get their own pane above the path, squares and replay, so nothing covers them
map.createPane("simdots").style.zIndex = 640;
const simDotRenderer = L.canvas({ padding: 0.3, pane: "simdots" });
const simAnim = L.layerGroup().addTo(map);       // the replay marker
let simRerun = null;
let simPlay = null;

const simPanel = document.createElement("section");
simPanel.className = "simpanel";
simPanel.id = "sim";
simPanel.hidden = true;
simPanel.setAttribute("aria-label", "Make your own disaster");
document.querySelector(".map-wrap").appendChild(simPanel);
const simBtn = document.createElement("button");
simBtn.type = "button";
simBtn.id = "simbtn";
simBtn.className = "tool";
simBtn.textContent = "Make a disaster";
simBtn.title = "Make up a hurricane, tornado, earthquake or flood and see what it would do to the buildings you pick";
simBtn.setAttribute("aria-pressed", "false");
$("grid").after(simBtn);

function newPoint(ll) {
  const prev = sim.path[sim.path.length - 1];
  const base = { lon: +ll.lng.toFixed(5), lat: +ll.lat.toFixed(5) };
  if (sim.kind === "hurricane") return { ...base, mph: prev ? prev.mph : 150, auto: !!prev };
  if (sim.kind === "tornado") return { ...base, mph: prev ? prev.mph : 150, width_yd: prev ? prev.width_yd : 400, auto: !!prev };
  if (sim.kind === "flood") return { ...base, depth_ft: prev ? prev.depth_ft : 5 };
  return base;
}
// fill in the predicted strength at every point the user hasn't set themselves, from the
// first point's strength and where the path goes (landfall weakens a hurricane)
let predictTimer = null, predictSeq = 0;
function predictPath(now) {
  if (!sim.kind || !SIM_KIND[sim.kind].moves || sim.path.length < 2) return;
  clearTimeout(predictTimer);
  predictTimer = setTimeout(async () => {
    const seq = ++predictSeq, kind = sim.kind, path = sim.path.slice();
    try {
      const r = await fetch("/api/sim/predict", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ kind, start_mph: path[0].mph, forward_mph: sim.forward, path: path.map((p) => ({ lon: p.lon, lat: p.lat })) }) });
      if (!r.ok || seq !== predictSeq || sim.kind !== kind) return;
      const d = await r.json();
      let moved = false;
      path.forEach((p, i) => {
        if (d.land && d.land.length > i) p.land = d.land[i];
        if (i > 0 && p.auto && d.mph[i] != null && p.mph !== d.mph[i]) { p.mph = d.mph[i]; moved = true; }
      });
      sim.predictNote = d.note || null;
      sim.landfall = d.landfall || null;
      if (moved) changed(); else render();
    } catch (e) { /* keep the strengths as they are */ }
  }, now ? 0 : 350);
}
function strengthText(p) {
  if (sim.kind === "hurricane") return `${p.mph} mph · ${levelOf("hurricane", p.mph)[1]}`;
  if (sim.kind === "tornado") return `${p.mph} mph · ${levelOf("tornado", p.mph)[1]} · ${p.width_yd} yd wide`;
  if (sim.kind === "flood") return `${p.depth_ft} ft of water`;
  return "";
}
function pointName(i) {
  const n = sim.path.length;
  if (sim.kind === "earthquake") return i === 0 ? "Fault breaks here" : "…and to here";
  if (sim.kind === "flood") return n === 1 ? "Water here" : `Spot ${i + 1}`;
  return i === 0 ? "Start" : i === n - 1 ? "End" : `Point ${i + 1}`;
}

// ---------------------------------------------------------------- drawing on the map
// miles out from the eye where the winds reach hurricane force (74 mph), from the same wind
// profile the run uses (simulate.reach_mi): Willoughby and Rahn radius of strongest wind, wind
// falling off as one over the square root of distance beyond it
function reachMi(mph, lat) {
  const kt = mph / 1.15078, vm = Math.max(kt - (0.5 * sim.forward) / 1.15078, 0);
  if (vm <= 64) return 0;
  const rm = (46.4 * Math.exp(-0.0155 * kt * 0.5144 + 0.0169 * Math.abs(lat))) / 1.852 * ({ small: 0.6, average: 1, large: 1.6 }[sim.size] || 1);
  return Math.min(rm * (vm / 64) ** 2, 250) * 1.15078;
}
function bandPolygon(pts, halfMiles) {
  // a band around a path, half-width (miles) at each point, for the tornado
  const out = [], back = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
    const k = Math.cos((pts[i].lat * Math.PI) / 180);
    const dx = (b.lon - a.lon) * k, dy = b.lat - a.lat, L0 = Math.hypot(dx, dy) || 1;
    const nx = -dy / L0, ny = dx / L0, h = halfMiles[i] / 69.17;
    out.push([pts[i].lat + ny * h, pts[i].lon + (nx * h) / k]);
    back.unshift([pts[i].lat - ny * h, pts[i].lon - (nx * h) / k]);
  }
  return out.concat(back);
}
function drawPath() {
  simLayer.clearLayers();
  const pts = sim.path;
  if (!pts.length) return;
  const ll = pts.map((p) => [p.lat, p.lon]);
  if (sim.kind === "tornado" && pts.length > 1) {
    simLayer.addLayer(L.polygon(bandPolygon(pts, pts.map((p) => p.width_yd / 1760 / 2)), { color: "#c1121f", weight: 1, fillColor: "#c1121f", fillOpacity: 0.18, interactive: false }));
  }
  if (sim.kind === "flood") {
    const reachM = sim.reach * MILE_M;
    for (const p of pts) simLayer.addLayer(L.circle([p.lat, p.lon], { radius: reachM, color: "#3f7fbf", weight: 1, dashArray: "4 4", fillColor: "#3f7fbf", fillOpacity: 0.06, interactive: false }));
    if (pts.length > 1) simLayer.addLayer(L.polyline(ll, { color: "#3f7fbf", weight: 5, opacity: 0.8, interactive: false }));
  }
  if (sim.kind === "earthquake" && pts.length > 1) simLayer.addLayer(L.polyline(ll, { color: "#6a4c93", weight: 5, opacity: 0.9, interactive: false }));
  if (sim.kind === "hurricane" && pts.length > 1) {
    // how far out its winds reach hurricane force: the buildings in here are the ones at risk
    const reach = pts.map((p) => reachMi(p.mph, p.lat));
    if (Math.max(...reach) > 0) simLayer.addLayer(L.polygon(bandPolygon(pts, reach), { color: "#c1121f", weight: 1.5, dashArray: "6 6", fillColor: "#c1121f", fillOpacity: 0.07, interactive: false }));
  }
  if (sim.kind === "hurricane" || sim.kind === "tornado") {
    for (let i = 0; i + 1 < pts.length; i++) {
      // each stretch shaded by its strength, from one point's color to the next
      const steps = 8;
      for (let s = 0; s < steps; s++) {
        const t0 = s / steps, t1 = (s + 1) / steps, mph = pts[i].mph + (pts[i + 1].mph - pts[i].mph) * (t0 + t1) / 2;
        const at = (t) => [pts[i].lat + (pts[i + 1].lat - pts[i].lat) * t, pts[i].lon + (pts[i + 1].lon - pts[i].lon) * t];
        simLayer.addLayer(L.polyline([at(t0), at(t1)], { color: "#fff", weight: 8, opacity: 0.8, interactive: false }));
        simLayer.addLayer(L.polyline([at(t0), at(t1)], { color: levelOf(sim.kind, mph)[2], weight: 5, opacity: 1, interactive: false }));
      }
    }
  }
  pts.forEach((p, i) => {
    const label = sim.kind === "earthquake" ? (i === 0 ? `M${sim.magnitude.toFixed(1)}` : "") : sim.kind === "flood" ? `${p.depth_ft} ft` : `${p.mph} mph`;
    const color = sim.kind === "hurricane" || sim.kind === "tornado" ? levelOf(sim.kind, p.mph)[2] : sim.kind === "flood" ? "#3f7fbf" : "#6a4c93";
    const icon = L.divIcon({ className: "simpt", html: `<span class="dot" style="background:${color}">${i + 1}</span>${label ? `<span class="lab">${label}</span>` : ""}`, iconSize: [26, 26], iconAnchor: [13, 13] });
    const m = L.marker([p.lat, p.lon], { icon, draggable: true, keyboard: false, zIndexOffset: 1000, title: `${pointName(i)}: drag to move` });
    m.on("dragend", () => { const q = m.getLatLng(); p.lat = +q.lat.toFixed(5); p.lon = +q.lng.toFixed(5); changed(); predictPath(true); });
    m.on("click", () => { sim.sel = i; render(); const row = simPanel.querySelector(`[data-pt="${i}"]`); if (row) row.scrollIntoView({ block: "nearest" }); });
    simLayer.addLayer(m);
  });
}
// ---------------------------------------------------------------- the town over time
// A year slider: only the buildings standing by that year show, colored by when they were
// built (the building rules they went up under), and with a disaster run, the damage adds up
// for the town as it was then. Only buildings standing today are on record.
const ERAS = [[2002, "#2a9d8f", "2002 or later", "today's stronger codes (Florida's statewide code from 2002)"],
  [1976, "#e9c46a", "1976 to 2001", "after flood-zone rules for raised floors, before today's codes"],
  [0, "#e76f51", "before 1976", "before flood-zone rules and modern wind codes"]];
const NO_YEAR = "#9a9a9a";
const NOW_YEAR = new Date().getFullYear();
const eraOf = (y) => (y ? ERAS.find(([lo]) => y >= lo) : null);
const standing = (y) => sim.year == null || !y || y <= sim.year;
function townPoints() {
  // [lon, lat, year] of every building in the picked squares that's being tested
  const out = [];
  for (const sq of sim.squares) for (const q of sq.points || []) if (!sq.skip.has(`${q[0]},${q[1]}`)) out.push(q);
  return out;
}
function firstYear() {
  const ys = townPoints().map((q) => q[2]).filter((y) => y && y > 1800);
  return ys.length ? Math.max(1850, Math.floor(Math.min(...ys) / 10) * 10) : 1900;
}
function timeSummary() {
  const pts = townPoints();
  const y = sim.year ?? NOW_YEAR;
  const known = pts.filter((q) => q[2]);
  const up = known.filter((q) => q[2] <= y);
  const unknown = pts.length - known.length;
  const share = (lo) => up.filter((q) => eraOf(q[2])[0] === lo).length;
  let t = `<b>${y}</b>: ${up.length.toLocaleString()} of the ${known.length.toLocaleString()} buildings with a known year were standing.`;
  if (up.length) t += ` ${ERAS.filter(([lo]) => share(lo)).map(([lo, , label]) => `${Math.round((100 * share(lo)) / up.length)}% built ${label}`).join(", ")}.`;
  const r = sim.result;
  if (r && !sim.stale) {
    const ps = r.points.filter((p) => p.year_built && p.year_built <= y);
    const dm = ps.reduce((a, p) => a + p.chance_damaged, 0), bd = ps.reduce((a, p) => a + p.chance_severe, 0);
    const avg = ps.length ? dm / ps.length : 0;
    const all = r.points.filter((p) => p.year_built);
    const today = all.length ? all.reduce((a, p) => a + p.chance_damaged, 0) / all.length : 0;
    t += ` <span class="simtime-hit">If your ${SIM_KIND[r.kind].name.toLowerCase()} hit the town as it was then: about ${Math.round(dm).toLocaleString()} of them likely damaged (${pctOf(avg)} each on average) and ${Math.round(bd).toLocaleString()} badly.`
      + (sim.year != null && all.length ? ` Today's buildings: ${pctOf(today)} each on average.` : "") + `</span>`;
  }
  if (unknown) t += ` <span class="simtime-unk">${unknown.toLocaleString()} buildings have no year on record; they show at every year, in grey.</span>`;
  return t;
}
// "what if they had all been built in ...?": the same disaster on the same buildings with another year built
const BUILT_PRESETS = [[1965, "Before 1976"], [1990, "1976 to 2001"], [2015, "2002 or later"]];
const eraWords = (y) => { const e = eraOf(y); return e ? e[3] : ""; };
function builtBlock() {
  const y = sim.builtYear;
  return `<div class="simtime simbuilt"><h5>When were they built?</h5>
    <div class="seg simseg" role="group" aria-label="Year built"><button type="button" data-built="real" class="${y == null ? "on" : ""}" aria-pressed="${y == null}">Their real years</button><button type="button" data-built="pick" class="${y != null ? "on" : ""}" aria-pressed="${y != null}">Pick a year for all</button></div>
    ${y != null ? `<div class="simtime-row"><input type="range" id="sim-built" min="1900" max="${NOW_YEAR}" step="1" value="${y}" aria-label="Year built"><b id="sim-built-v">${y}</b></div>
      <div class="simrow heljump">${BUILT_PRESETS.map(([v, t]) => `<button type="button" class="linkish" data-builtto="${v}">${t}</button>`).join("")}</div>
      <p class="hint" id="sim-built-era">Built under: ${esc(eraWords(y))}. The result shows the same disaster on their real years next to it.</p>`
    : `<p class="hint">Pretend every building you picked went up in one year, to see how much older or newer building rules change the damage.</p>`}</div>`;
}
// the square panel's "what if they were built differently?" switches (hazards.WHAT_IF), here for
// your own disaster; the run puts them on every building picked
const SIM_WHATIF = [
  ["hip", "Hip roofs", "a roof that slopes down on all four sides, instead of a gable roof", ["hurricane"]],
  ["metal", "Metal roofs", "metal panels instead of asphalt shingles or tile", ["hurricane"]],
  ["shutters", "Storm shutters", "every window and glass door covered, garage door braced", ["hurricane"]],
  ["raised", "Floors 3 ft higher", "the first floor raised 3 feet", ["hurricane", "flood"]],
  ["code", "Built to today's code", "every building rebuilt now, to the current code", ["hurricane", "flood"]],
];
function changesBlock(r) {
  const k = r.kind, opts = SIM_WHATIF.filter((w) => w[3].includes(k));
  if (!opts.length) return "";
  return `<div class="simchanges"><h5>Change things and see</h5>
    <p class="hint">Turn these on to rerun the same ${SIM_KIND[k].name.toLowerCase()} on the same buildings.</p>
    <div class="simswitches">${opts.map(([id, label, means]) => `<button type="button" class="simswitch ${sim.whatIf.has(id) ? "on" : ""}" data-whatif="${id}" aria-pressed="${sim.whatIf.has(id)}" title="${esc(means)}"><b>${label}</b><span>${esc(means)}</span></button>`).join("")}</div>
    ${k === "hurricane" ? `<div class="seg simseg" role="group" aria-label="Climate"><button type="button" data-y2050="0" class="${!sim.y2050 ? "on" : ""}" aria-pressed="${!sim.y2050}">Today's climate</button><button type="button" data-y2050="1" class="${sim.y2050 ? "on" : ""}" aria-pressed="${sim.y2050}">Climate of 2050</button></div>
      <p class="hint">2050: higher seas and slightly stronger hurricane winds (NOAA and IPCC middle estimates).</p>` : ""}</div>`;
}
function builtCompare(r) {
  if (!r.as_built) return "";
  const a = r.as_built, n = (v) => Math.floor(v + 0.5).toLocaleString();
  const line = (label, now, was, fmt) => {
    const d = now - was, same = Math.abs(d) < Math.max(0.5, Math.abs(was) * 0.02);
    return `<div class="simcmp"><span>${label}</span><b>${fmt(now)}</b><small>${same ? "about the same as" : d > 0 ? "more than" : "fewer than"} ${fmt(was)} as they really are${r.climate_2050 ? ", today" : ""}</small></div>`;
  };
  const what = [];
  if (r.built_year) what.push(`all built in ${r.built_year}`);
  const names = SIM_WHATIF.filter(([id]) => (r.what_if || []).includes(id)).map(([, label]) => label.toLowerCase());
  if (names.length) what.push(`with ${names.length > 1 ? names.slice(0, -1).join(", ") + " and " + names.at(-1) : names[0]}`);
  if (r.climate_2050) what.push(`in 2050's climate (sea ${r.rise_ft} ft higher)`);
  const water = r.water_inside != null && a.water_inside != null && (r.what_if || []).includes("raised") ? line("Water inside", r.water_inside, a.water_inside, n) : "";
  const title = (r.built_year ? "If they were " : "") + what.join(", ");
  return `<div class="simcompare"><h5>${esc(title[0].toUpperCase() + title.slice(1))}</h5>
    ${r.built_year ? `<p class="gnote">${esc(eraWords(r.built_year))}</p>` : ""}
    ${line("Likely damaged", r.expected_damaged, a.expected_damaged, n)}
    ${line("Badly damaged", r.expected_badly, a.expected_badly, n)}
    ${r.repair_dollars != null && a.repair_dollars != null ? line("Repairs", r.repair_dollars, a.repair_dollars, money).replace("fewer than", "less than") : ""}
    ${water}</div>`;
}
function timeBlock() {
  if (!townPoints().length) return "";
  const lo = firstYear(), y = sim.year ?? NOW_YEAR;
  return `<div class="simtime"><h5>The town over time</h5>
    <p class="hint">Slide back in time: only buildings standing by that year show, colored by when they were built.</p>
    <div class="simtime-row"><button type="button" class="tool" id="sim-grow" aria-label="${sim.growing ? "Stop" : "Play the town growing"}">${sim.growing ? "■" : "▶"}</button>
      <input type="range" id="sim-year" min="${lo}" max="${NOW_YEAR}" step="1" value="${Math.max(lo, y)}" aria-label="Year"><b id="sim-year-v">${y}</b></div>
    <div class="simkey">${ERAS.map(([, c, label]) => `<span><i style="background:${c}"></i>${label}</span>`).join("")}<span><i style="background:${NO_YEAR}"></i>year unknown</span></div>
    <p class="gnote" id="sim-time-sum">${timeSummary()}</p>
    <p class="hint">Only buildings still standing today are on record: ones torn down or destroyed before now don't show.</p></div>
    <button type="button" class="tool sim3dbtn" id="sim-3d">See them in 3D with rising water</button>`;
}
function setYear(y) {
  sim.year = y >= NOW_YEAR ? null : y;
  const v = $("sim-year-v");
  if (v) v.textContent = String(sim.year ?? NOW_YEAR);
  const sl = $("sim-year");
  if (sl && +sl.value !== y) sl.value = y;
  const sum = $("sim-time-sum");
  if (sum) sum.innerHTML = timeSummary();
  if (sim.result) showSimDots(Infinity); else drawSquares();
}
let growTimer = null;
function grow() {
  if (growTimer) { clearInterval(growTimer); growTimer = null; sim.growing = false; render(); return; }
  const lo = firstYear();
  let y = sim.year == null || sim.year >= NOW_YEAR - 1 ? lo : sim.year;
  sim.growing = true;
  render();
  const step = Math.max(1, Math.round((NOW_YEAR - lo) / 90));  // about 9 seconds start to end
  setYear(y);
  growTimer = setInterval(() => {
    y = Math.min(NOW_YEAR, y + step);
    setYear(y);
    if (y >= NOW_YEAR) { clearInterval(growTimer); growTimer = null; sim.growing = false; render(); }
  }, 100);
}

function drawSquares() {
  simSqLayer.clearLayers();
  if (sim.test === "one") return;  // one building: only it is on the map
  for (const sq of sim.squares) {
    for (const ring of sq.polygons) simSqLayer.addLayer(L.polygon(ring.map(([x, y]) => [y, x]), { color: "#ff9f1c", weight: 3, fill: true, fillOpacity: 0.04, interactive: false }));
    if (sim.result) continue;  // the results' dots take their place
    for (const [x, y, yr] of sq.points || []) {
      if (!standing(yr)) continue;
      const out = sq.skip.has(`${x},${y}`);
      const era = eraOf(yr);
      const dot = L.circleMarker([y, x], { renderer: pointRenderer, radius: 4, weight: 1.2, color: out ? "#888" : "#111", fillColor: out ? "#fff" : era ? era[1] : NO_YEAR, fillOpacity: out ? 0.2 : 0.9 });
      dot.on("click", (e) => {
        if (sim.mode !== "squares") return;  // a path point goes here instead (the map's click)
        L.DomEvent.stopPropagation(e);
        const k = `${x},${y}`;
        if (sq.skip.has(k)) sq.skip.delete(k); else sq.skip.add(k);
        drawSquares(); render();
      });
      simSqLayer.addLayer(dot);
    }
  }
}

// ---------------------------------------------------------------- picking squares
// the grid square under a spot, with every part of it (a land-survey section can be split by water)
function simSquareAt(ll) {
  const f = squareAt(ll);
  if (!f) return null;
  const feat = gridFeats.find((g) => g.properties.label === f.label && g.geometry.type === "MultiPolygon");
  return { label: f.label, polygons: feat ? feat.geometry.coordinates.map((poly) => poly[0]) : [f.polygon] };
}
async function loadSquare(sq) {
  sq.loading = true; sq.error = null; render();
  try {
    const r = await fetch("/api/sim/buildings", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ label: sq.label, polygons: sq.polygons, kind: sim.kind }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "couldn't list the buildings");
    sq.points = d.points.map(([x, y, yr, st]) => [+x.toFixed(5), +y.toFixed(5), yr || null, st || null]);
    sq.count = d.buildings;
  } catch (e) { sq.error = e.message; }
  sq.loading = false;
  if (sim.squares.includes(sq)) { drawSquares(); render(); }
}
function toggleSquare(found) {
  const at = sim.squares.findIndex((s) => s.label === found.label);
  if (at >= 0) { sim.squares.splice(at, 1); clearResult(); drawSquares(); render(); return; }
  if (sim.squares.length >= SIM_MAX_SQUARES) { sim.error = `Up to ${SIM_MAX_SQUARES} squares at a time. Tap a picked square to take it out.`; render(); return; }
  const sq = { label: found.label, polygons: found.polygons, points: null, count: null, skip: new Set() };
  sim.squares.push(sq);
  sim.error = null;
  clearResult();
  drawSquares();
  loadSquare(sq);
}
// a hurricane or tornado: squares of land all across its damaging range, not only under the eye.
// The server finds the first squares with buildings in one go (a quick count from the structure
// inventory); their full building details then load several at a time while Run is already on.
async function squaresInRange() {
  const job = { total: 0, checked: 0, empty: 0 };
  sim.finding = job; sim.error = null; sim.pickNote = null; render();
  let d = null;
  try {
    const r = await fetch("/api/sim/range", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ kind: sim.kind, size: sim.size, forward_mph: sim.forward, pick: SIM_MAX_SQUARES - sim.squares.length,
        path: sim.path.map((p) => ({ lon: p.lon, lat: p.lat, mph: p.mph, width_yd: p.width_yd })) }) });
    d = r.ok ? await r.json() : null;
  } catch (e) { d = null; }
  if (sim.finding !== job) return;
  sim.finding = null;
  if (!d) { squaresAlongPath(); return; }  // fall back to the squares under the path
  const have = new Set(sim.squares.map((s) => s.label));
  const add = d.squares.filter((q) => !have.has(q.label)).slice(0, SIM_MAX_SQUARES - sim.squares.length);
  if (!add.length) {
    sim.error = sim.kind === "hurricane" && !Math.max(0, ...d.reach_mi) ? "At this strength its winds never reach hurricane force (74 mph). Make it stronger, or tap squares yourself."
      : d.squares.length || sim.squares.length ? `Already ${sim.squares.length} squares picked (the most at a time).`
      : `None of the ${d.checked || 0} squares of land in its range has buildings on record. Draw it over or near a town, or tap squares yourself.`;
    render(); return;
  }
  const sqs = add.map((q) => ({ label: q.label, polygons: q.polygons, count: q.count, points: null, skip: new Set() }));
  sim.squares.push(...sqs);
  clearResult(); drawSquares();
  const far = Math.max(...add.map((q) => q.miles)), n = sim.squares.length;
  const reach = Math.round(Math.max(...d.reach_mi));
  sim.pickNote = `Picked ${n} square${n === 1 ? "" : "s"} with buildings ${far >= 2 ? `spread across its range, from the eye's path out to ${Math.round(far)} miles` : "near the eye's path; the rest of its range had none on record"}` +
    (sim.kind === "hurricane" ? ` (its hurricane-force winds reach about ${reach} miles out).` : ".") + " Tap a square to take it out, or tap others to add them.";
  render();
  const queue = sqs.slice();
  const worker = async () => { while (queue.length) { const sq = queue.shift(); if (sim.squares.includes(sq)) await loadSquare(sq); } };
  await Promise.all(Array.from({ length: 6 }, worker));
}
function squaresAlongPath() {
  // a moving disaster: every square its path crosses; an earthquake or flood: the squares nearest
  // where it is. Only squares the grid shows on screen can be picked.
  const pts = sim.path;
  const seen = new Set(sim.squares.map((s) => s.label));
  const add = [];
  const visit = (lat, lng) => {
    const f = simSquareAt(L.latLng(lat, lng));
    if (f && !seen.has(f.label)) { seen.add(f.label); add.push(f); }
  };
  const moves = SIM_KIND[sim.kind].moves;
  if (moves) {
    for (let i = 0; i + 1 < pts.length; i++) {
      const miles = map.distance([pts[i].lat, pts[i].lon], [pts[i + 1].lat, pts[i + 1].lon]) / MILE_M;
      const n = Math.max(2, Math.ceil(miles * 6));
      for (let s = 0; s <= n; s++) visit(pts[i].lat + (pts[i + 1].lat - pts[i].lat) * s / n, pts[i].lon + (pts[i + 1].lon - pts[i].lon) * s / n);
    }
  } else {
    const dLat = MILE_M / 111320;
    for (const p of pts) {
      const dLon = dLat / Math.cos((p.lat * Math.PI) / 180);
      for (let a = -3; a <= 3; a += 0.5) for (let b = -3; b <= 3; b += 0.5) visit(p.lat + a * dLat, p.lon + b * dLon);
    }
    const far = (f) => {
      const ring = f.polygons.flat(), c = ring.reduce((t, [x, y]) => [t[0] + x / ring.length, t[1] + y / ring.length], [0, 0]);
      return Math.min(...pts.map((p) => map.distance([p.lat, p.lon], [c[1], c[0]])));
    };
    add.sort((x, y) => far(x) - far(y));
    add.splice(4);  // the closest few: shaking and water are strongest there
  }
  if (moves && sim.landfall && add.length > 1) {
    // a path drawn in from the sea: start looking where it comes ashore, then go on inland, then back out
    const c = (f) => { const ring = f.polygons.flat(); return ring.reduce((t, [x, y]) => [t[0] + x / ring.length, t[1] + y / ring.length], [0, 0]); };
    const [lx, ly] = sim.landfall;
    let k = 0, best = Infinity;
    add.forEach((f, i) => { const [x, y] = c(f), d = map.distance([y, x], [ly, lx]); if (d < best) { best = d; k = i; } });
    k = Math.max(0, k - 2);
    add.splice(0, add.length, ...add.slice(k), ...add.slice(0, k).reverse());
  }
  if (!add.length) { sim.error = `No squares on screen ${moves ? "along the path" : "near it"}. Zoom out a little so the grid shows, or tap squares yourself.`; render(); return; }
  pickWithBuildings(add);
}
// check the squares in order and keep the first ones that have buildings: a path drawn in from
// the sea crosses many squares of open water first (those answer quickly, with nothing in them)
async function pickWithBuildings(cands) {
  const most = cands.limit || 80;
  const job = { total: Math.min(cands.length, most), checked: 0, empty: 0 };
  sim.finding = job; sim.error = null; sim.pickNote = null; render();
  const queue = cands.slice(0, most);
  const worker = async () => {
    while (queue.length && sim.finding === job && sim.squares.length < SIM_MAX_SQUARES) {
      const f = queue.shift();
      if (sim.squares.some((s) => s.label === f.label)) { job.checked++; continue; }
      let d = null;
      try {
        const r = await fetch("/api/sim/buildings", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ label: f.label, polygons: f.polygons, kind: sim.kind }) });
        d = r.ok ? await r.json() : null;
      } catch (e) { d = null; }
      job.checked++;
      if (sim.finding !== job) return;
      if (d && d.buildings > 0 && sim.squares.length < SIM_MAX_SQUARES) {
        sim.squares.push({ label: f.label, polygons: f.polygons, count: d.buildings, skip: new Set(), points: d.points.map(([x, y, yr, st]) => [+x.toFixed(5), +y.toFixed(5), yr || null, st || null]) });
        clearResult(); drawSquares();
      } else if (d) job.empty++;
      render();
    }
  };
  await Promise.all([worker(), worker(), worker(), worker(), worker(), worker()]);
  if (sim.finding !== job) return;
  sim.finding = null;
  if (!sim.squares.length) sim.error = `None of the ${job.checked} squares ${SIM_KIND[sim.kind].moves ? "along the path" : "near it"} has buildings on record (it's water or empty land there). Draw it over a town, or tap squares in a town yourself.`;
  else if (job.empty) sim.pickNote = `Picked ${sim.squares.length} square${sim.squares.length === 1 ? "" : "s"} with buildings; skipped ${job.empty} with none (water or empty land).`;
  render();
}

// ---------------------------------------------------------------- the panel
function slider(id, label, value, min, max, step, text) {
  return `<label class="simslider"><span>${label}</span><input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${value}"><b id="${id}-v">${text}</b></label>`;
}
function pointRows() {
  if (!sim.path.length) return `<p class="gnote">${SIM_KIND[sim.kind].tap}</p>`;
  return sim.path.map((p, i) => {
    let ctl = "";
    if (sim.kind === "hurricane") ctl = slider(`sp-mph-${i}`, "Top wind", p.mph, 40, 200, 5, strengthText(p));
    if (sim.kind === "tornado") ctl = slider(`sp-mph-${i}`, "Top wind", p.mph, 65, 230, 5, `${p.mph} mph · ${levelOf("tornado", p.mph)[1]}`) + slider(`sp-w-${i}`, "Width", p.width_yd, 50, 2600, 50, `${p.width_yd} yd`);
    if (sim.kind === "flood") ctl = slider(`sp-d-${i}`, "Water", p.depth_ft, 1, 25, 0.5, `${p.depth_ft} ft deep`);
    const tag = i === 0 && SIM_KIND[sim.kind].moves && sim.path.length > 1 ? `<span class="simtag">sets the rest</span>`
      : p.auto ? `<span class="simtag auto">predicted${p.land === true ? " · over land" : p.land === false ? " · over water" : ""}</span>`
      : i > 0 && SIM_KIND[sim.kind].moves ? `<button type="button" class="linkish simtag" data-repredict="${i}">your setting · predict again</button>` : "";
    return `<div class="simpt-row${i === sim.sel ? " sel" : ""}" data-pt="${i}"><div class="simpt-head"><span class="num">${i + 1}</span><b>${pointName(i)}</b>${tag}<button type="button" class="linkish" data-del="${i}" aria-label="Remove point ${i + 1}">Remove</button></div>${ctl}</div>`;
  }).join("");
}
function kindSettings() {
  if (sim.kind === "hurricane") return `${slider("sp-fwd", "Moves at", sim.forward, 4, 40, 1, `${sim.forward} mph`)}
    <p class="hint">Most hurricanes move 6 to 28 mph. A slow storm keeps its strength longer over each place.</p>
    <div class="seg simseg" role="group" aria-label="Storm size">${["small", "average", "large"].map((s) => `<button type="button" data-size="${s}" class="${s === sim.size ? "on" : ""}" aria-pressed="${s === sim.size}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("")}</div>
    <p class="hint">Size: how far out its strongest winds reach.</p>
    <div class="seg simseg" role="group" aria-label="How much rain">${[["typical", "Typical rain"], ["wet", "Very wet"], ["record", "Record rain"]].map(([w, t]) => `<button type="button" data-rain="${w}" class="${w === sim.rain ? "on" : ""}" aria-pressed="${w === sim.rain}">${t}</button>`).join("")}</div>
    <p class="hint">Rain: typical for a storm this strong and fast (the middle of 50 measured Florida storm rains), very wet (more than 3 storms in 4, like Ian at Orlando, 13 in), or record (more than 19 in 20, like Milton at St. Petersburg, 19 in). Slow storms drop more. Rain that the storm drains can't carry stands in the low ground.</p>`;
  if (sim.kind === "earthquake") return `${slider("sp-mag", "Magnitude", sim.magnitude, 4.5, 8.5, 0.1, `${sim.magnitude.toFixed(1)} · ${QUAKE_WORDS.find(([lo]) => sim.magnitude >= lo)[1]}`)}
    <div class="seg simseg" role="group" aria-label="Ground">${[["rock", "Rock"], ["firm", "Firm soil"], ["soft", "Soft soil"]].map(([g, t]) => `<button type="button" data-ground="${g}" class="${g === sim.ground ? "on" : ""}" aria-pressed="${g === sim.ground}">${t}</button>`).join("")}</div>
    <p class="hint">Soft ground shakes harder than rock. Each step up in magnitude is about 30 times more energy.</p>`;
  if (sim.kind === "flood") return `${slider("sp-reach", "Spreads up to", sim.reach, 0.25, 6, 0.25, `${sim.reach} miles`)}
    <p class="hint">Water fills every spot lower than its surface within this distance, using USGS ground heights.</p>`;
  return "";
}
function tiles(r) {
  const tile = (cls, big, lab, sub, share) => `<div class="tile ${cls}"><div class="big">${big}</div><div class="lab">${lab}</div>${sub ? `<div class="sub">${sub}</div>` : ""}${share != null ? `<div class="tbar"><i style="width:${Math.max(2, Math.round(share * 100))}%"></i></div>` : ""}</div>`;
  const n = r.buildings || 1;
  const rng = (x) => (x ? `likely ${x[0].toLocaleString()} to ${x[1].toLocaleString()}` : "");
  let h = tile("", Math.round(r.expected_damaged).toLocaleString(), "likely damaged", rng(r.damaged_range), r.expected_damaged / n)
    + tile("bad", Math.round(r.expected_badly).toLocaleString(), "badly damaged or destroyed", rng(r.badly_range), r.expected_badly / n);
  if (r.repair_dollars != null) h += tile("money", money(r.repair_dollars), "repairs", r.rebuild_value ? `of ${money(r.rebuild_value)} to rebuild them all` : "", r.rebuild_value ? r.repair_dollars / r.rebuild_value : null);
  if (r.water_inside != null) h += tile("wet", Math.round(r.water_inside).toLocaleString(), "with water inside", "flooding, not counted as damage", r.water_inside / n);
  return `<div class="tiles">${h}</div>`;
}
function strongestText(kind, s) {
  if (!s) return "";
  if (kind === "hurricane") return `Strongest at the buildings: gusts up to ${s.gust_mph} mph${s.water_ft ? `, storm surge up to ${s.water_ft} ft above the ground` : ", no storm surge"}.`;
  if (kind === "tornado") return s.gust_mph ? `Strongest at the buildings: ${s.gust_mph} mph gusts.` : "The path misses every building you picked.";
  if (kind === "earthquake") return `Strongest at the buildings: ${s.shaking} shaking (${s.pga_g.toFixed(2)} g).`;
  return s.water_ft ? `Deepest water at a building: ${s.water_ft} ft above the ground.` : "The water doesn't reach any building you picked.";
}
const SIM_ASKS = {
  hurricane: ["Which buildings should be fixed first?", "Why are some squares hit harder than others?", "What change would save the most buildings?"],
  tornado: ["Which buildings are most at risk?", "Why do so few buildings get badly damaged?", "Would a safe room or stronger roof help here?"],
  earthquake: ["Which buildings are most at risk?", "Why does the damage change from square to square?", "What retrofit would help most?"],
  flood: ["Which buildings get water inside?", "Would raising the floors help?", "Why are some buildings dry?"],
};
// what the chat's assistant gets about your disaster when you ask while the panel is open (landfall/session.py)
function simContext() {
  const r = sim.result;
  if (!sim.open || !r || sim.stale) return null;
  const by = (key) => {
    const g = {};
    for (const p of r.points) {
      const k = p[key] ?? "unknown";
      const e = (g[k] = g[k] || { buildings: 0, likely_damaged: 0, likely_badly: 0 });
      e.buildings++; e.likely_damaged += p.chance_damaged; e.likely_badly += p.chance_severe;
    }
    return Object.fromEntries(Object.entries(g).map(([k, v]) => [k, { buildings: v.buildings, likely_damaged: Math.round(v.likely_damaged), likely_badly: Math.round(v.likely_badly) }]));
  };
  const worst = r.points.slice().sort((a, b) => b.chance_damaged - a.chance_damaged).slice(0, 15).map((p) => ({
    lat: p.lat, lon: p.lon, square: r.squares[p.square] && r.squares[p.square].label, chance_damaged: p.chance_damaged, chance_badly: p.chance_severe,
    year_built: p.year_built, code_era: p.code_era, walls: p.material, foundation: p.foundation, stories: p.stories, flood_zone: p.flood_zone,
    who: p.occupancy, repair_dollars: p.dollars, hit: p.hit }));
  return {
    kind: r.kind, settings: r.settings, path: (r.path || []).map((p) => ({ lat: p.lat, lon: p.lon, mph: p.mph, width_yd: p.width_yd, depth_ft: p.depth_ft })),
    summary: r.summary, totals: { buildings: r.buildings, likely_damaged: r.expected_damaged, damaged_range: r.damaged_range, likely_badly: r.expected_badly,
      badly_range: r.badly_range, repair_dollars: r.repair_dollars, rebuild_value: r.rebuild_value, water_inside: r.water_inside },
    strongest: r.strongest, squares: r.squares.map((q) => ({ label: q.label, buildings: q.buildings, likely_damaged: q.expected_damaged, likely_badly: q.expected_badly, repair_dollars: q.repair_dollars })),
    by_code_era: by("code_era"), by_walls: by("material"), by_foundation: by("foundation"), by_who_lives_there: by("occupancy"),
    most_likely_damaged: worst,
    changes: { built_year: r.built_year || null, what_if: r.what_if || [], climate_2050: !!r.climate_2050, compared_with_as_they_are: r.as_built || null },
    notes: r.notes,
  };
}
function resultBlock() {
  const r = sim.result;
  if (!r || sim.test === "one") return "";
  const sqs = r.squares.length > 1 ? `<div class="simsqs">${r.squares.map((s, k) => `<div class="simsq"${s.buildings ? ` role="button" tabindex="0" data-sq="${k}" title="Zoom to this square's buildings"` : ""}><b>${esc(s.label)}</b><span>${s.buildings ? `${Math.round(s.expected_damaged).toLocaleString()} of ${s.buildings.toLocaleString()} likely damaged${s.repair_dollars != null ? ` · ${money(s.repair_dollars)}` : ""}` : "no buildings on record"}</span></div>`).join("")}</div><p class="hint">Tap a square to zoom in on its buildings. Each dot is one building: hover or tap it to see how it did.</p>` : "";
  return `<div class="simres${sim.stale ? " stale" : ""}">
    <h4>What happens</h4>
    ${sim.stale ? `<p class="gnote">You changed it. Updating…</p>` : ""}
    <p class="simsum">${esc(r.summary)}</p>
    ${tiles(r)}
    ${builtCompare(r)}
    ${changesBlock(r)}
    <p class="gnote">${esc(strongestText(r.kind, r.strongest))}</p>
    ${sqs}
    <div class="simask"><h5>Ask about it</h5><div class="suggest">${SIM_ASKS[r.kind].map((q) => `<button type="button" data-ask="${esc(q)}">${esc(q)}</button>`).join("")}</div>
      <p class="hint">Or type your own question in the chat. The assistant sees this disaster and its result.</p></div>
    <div class="simrow simplays"><button type="button" class="tool simplay" id="sim-play">${simPlay ? "Stop" : "▶ Watch it happen"}</button>
      ${r.kind === "hurricane" || r.kind === "tornado" ? `<button type="button" class="tool simplay" id="sim-play3d">▶ Watch it in 3D</button>` : ""}</div>
    <div class="simkey">${[[0.05, "under 10%"], [0.2, "10-30%"], [0.45, "30-60%"], [0.8, "60% or more"]].map(([v, t]) => `<span><i style="background:${chanceColor(v)}"></i>${t}</span>`).join("")}<span>chance of damage, each dot a building</span></div>
    <details class="sqblock"><summary>How this works</summary>${r.notes.map((t) => `<p class="gnote">${esc(t)}</p>`).join("")}
      <p class="gnote">"Likely damaged" adds up each building's chance, so two buildings at 50% count as one. The range shows how far off these curves were at surveyed places, and is wider for disasters not yet checked against a survey. Repairs: each building's expected repair share times its rebuild cost (the structure only).</p>
      <p class="gnote">Building facts are from the national structure inventory and, in Florida, the county tax roll; they can be wrong.</p></details>
  </div>`;
}
function render() {
  lookMode();
  if (!sim.open) return;
  if (hel.on) { simPanel.innerHTML = heleneHtml(); wireHelene(); return; }
  const k = sim.kind;
  const counted = sim.squares.reduce((t, s) => t + (s.count ? s.count - s.skip.size : 0), 0);
  const need = k && SIM_KIND[k].moves ? 2 : 1;
  const ready = k && !sim.finding && sim.path.length >= need && sim.squares.length && sim.squares.every((s) => s.count != null || s.error);
  simPanel.innerHTML = `<div class="ghead"><b>Make your own disaster</b><button type="button" class="linkish simmini" id="sim-mini" aria-expanded="${!sim.mini}">${sim.mini ? "Show panel" : "Show map"}</button><button type="button" class="close" id="sim-close" aria-label="Close">×</button></div>
    <div class="simstep"><h4><span>1</span>Pick a disaster</h4>
      <div class="simkinds" role="group" aria-label="Disaster">${Object.entries(SIM_KIND).map(([id, d]) => `<button type="button" data-kind="${id}" class="${id === k ? "on" : ""}" aria-pressed="${id === k}">${d.name}</button>`).join("")}</div>
      ${k ? `<p class="hint">${SIM_KIND[k].blurb}</p>` : `<p class="gnote">Wildfires aren't here yet: there's no model of how a fire spreads between houses.</p>`}
      <button type="button" class="tool simreal" id="sim-helene">Or watch a real one: Hurricane Helene at Cedar Key, step by step</button></div>
    ${k ? `<div class="simstep"><h4><span>2</span>${SIM_KIND[k].moves ? "Draw its path" : "Put it on the map"}</h4>
      <div class="seg simseg" role="group" aria-label="What a tap on the map does"><button type="button" data-mode="path" class="${sim.mode === "path" ? "on" : ""}" aria-pressed="${sim.mode === "path"}">Tap adds ${SIM_KIND[k].moves ? "path points" : "spots"}</button><button type="button" data-mode="squares" class="${sim.mode === "squares" ? "on" : ""}" aria-pressed="${sim.mode === "squares"}">Tap picks squares</button><button type="button" data-mode="one" class="${sim.mode === "one" ? "on" : ""}" aria-pressed="${sim.mode === "one"}">Tap a building</button><button type="button" data-mode="look" class="${sim.mode === "look" ? "on" : ""}" aria-pressed="${sim.mode === "look"}">Tap to look</button></div>
      ${sim.mode === "look" ? `<p class="hint">Taps work like the rest of the map: a building opens its card, a grid square opens its panel (if it hits, over the years, warmer seas), and the search, menus and photo buttons all work. Your disaster stays as it is.</p>` : ""}
      <div class="simpts">${pointRows()}</div>
      ${SIM_KIND[k].moves && sim.path.length > 1 && sim.predictNote ? `<p class="gnote">${esc(sim.predictNote)} Drag any point's slider to set it yourself.</p>` : ""}
      ${sim.path.length ? `<div class="simrow"><button type="button" class="linkish" id="sim-undo">Undo last point</button><button type="button" class="linkish" id="sim-clearpath">Clear</button></div>` : ""}
      ${kindSettings()}</div>
    <div class="simstep"><h4><span>3</span>Pick what to test</h4>
      <div class="seg simseg" role="group" aria-label="What to test"><button type="button" data-test="one" class="${sim.test === "one" ? "on" : ""}" aria-pressed="${sim.test === "one"}">One building</button><button type="button" data-test="squares" class="${sim.test === "squares" ? "on" : ""}" aria-pressed="${sim.test === "squares"}">Squares of buildings</button></div>
      ${sim.test === "one" ? oneBlock(need) : `
      <p class="hint">${sim.mode === "squares" ? "Tap squares on the 1-mile grid. Tap a building's dot to leave it out; tap a picked square again to remove it." : "Switch to “Tap picks squares” above, or let the path pick them."}</p>
      ${sim.finding ? `<p class="simsum" role="status">${!sim.finding.total ? "Finding the land in its range…" : `Finding squares with buildings… checked ${sim.finding.checked} of ${sim.finding.total}`}${sim.finding.empty ? `, ${sim.finding.empty} empty so far` : ""}.</p>` : ""}
      ${sim.path.length && !sim.finding ? `<button type="button" class="tool" id="sim-along">Pick squares ${SIM_KIND[k].moves ? "in its range" : "nearest to it"}</button>` : ""}
      ${sim.pickNote ? `<p class="hint">${esc(sim.pickNote)}</p>` : ""}
      ${sim.squares.length ? `<ul class="simpicked">${sim.squares.map((s, i) => `<li><b>${esc(s.label)}</b><span>${s.loading ? "finding buildings…" : s.error ? esc(s.error) : `${(s.count - s.skip.size).toLocaleString()} buildings${s.skip.size ? ` (${s.skip.size} left out)` : ""}`}</span><button type="button" class="linkish" data-unpick="${i}" aria-label="Remove ${esc(s.label)}">Remove</button></li>`).join("")}</ul>` : ""}
      ${builtBlock()}
      ${timeBlock()}`}</div>
    ${sim.test === "one" ? "" : `<div class="simstep"><button type="button" class="send simgo" id="sim-run" ${ready && !sim.running && counted ? "" : "disabled"}>${sim.running ? "Running…" : `Run the ${SIM_KIND[k].name.toLowerCase()}${counted ? ` on ${counted.toLocaleString()} buildings` : ""}`}</button>
      ${ready && !counted && !sim.running ? `<p class="simerr">The squares you picked have no buildings on record (water or empty land). Remove them and pick squares in a town.</p>` : ""}
      ${!ready && !sim.running ? `<p class="hint">${sim.finding ? "Finding squares with buildings first…" : sim.path.length < need ? (need === 2 ? "Needs at least two path points." : "Needs a spot on the map.") : !sim.squares.length ? "Needs at least one square of buildings." : "Waiting for the buildings in your squares…"}</p>` : ""}</div>`}` : ""}
    ${sim.error ? `<p class="simerr" role="alert">${esc(sim.error)}</p>` : ""}
    ${resultBlock()}`;
  wire();
}
function wire() {
  $("sim-close").addEventListener("click", () => setSim(false));
  $("sim-mini").addEventListener("click", () => { sim.mini = !sim.mini; simPanel.classList.toggle("mini", sim.mini); render(); });
  simPanel.querySelectorAll("[data-kind]").forEach((b) => b.addEventListener("click", () => {
    if (sim.kind === b.dataset.kind) return;
    sim.kind = b.dataset.kind; sim.path = []; sim.sel = 0; sim.mode = "path"; sim.error = null; sim.finding = null;
    clearResult(); drawPath(); render();
  }));
  simPanel.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  simPanel.querySelectorAll("[data-test]").forEach((b) => b.addEventListener("click", () => setTest(b.dataset.test)));
  simPanel.querySelectorAll("[data-size]").forEach((b) => b.addEventListener("click", () => { sim.size = b.dataset.size; changed(); }));
  simPanel.querySelectorAll("[data-rain]").forEach((b) => b.addEventListener("click", () => { sim.rain = b.dataset.rain; changed(); }));
  simPanel.querySelectorAll("[data-ground]").forEach((b) => b.addEventListener("click", () => { sim.ground = b.dataset.ground; changed(); }));
  simPanel.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => { sim.path.splice(+b.dataset.del, 1); sim.sel = Math.max(0, sim.path.length - 1); changed(); predictPath(true); }));
  simPanel.querySelectorAll("[data-unpick]").forEach((b) => b.addEventListener("click", () => { sim.squares.splice(+b.dataset.unpick, 1); clearResult(); drawSquares(); render(); }));
  simPanel.querySelectorAll("[data-pt]").forEach((row) => row.addEventListener("focusin", () => { sim.sel = +row.dataset.pt; }));
  const live = (id, fn, text) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener("input", () => { fn(+el.value); $(`${id}-v`).textContent = text(); drawPath(); markStale(); });
    el.addEventListener("change", () => changed());
  };
  sim.path.forEach((p, i) => {
    live(`sp-mph-${i}`, (v) => { p.mph = v; if (i > 0) p.auto = false; else predictPath(); }, () => (sim.kind === "tornado" ? `${p.mph} mph · ${levelOf("tornado", p.mph)[1]}` : strengthText(p)));
    live(`sp-w-${i}`, (v) => { p.width_yd = v; }, () => `${p.width_yd} yd`);
    live(`sp-d-${i}`, (v) => { p.depth_ft = v; }, () => `${p.depth_ft} ft deep`);
  });
  live("sp-fwd", (v) => { sim.forward = v; predictPath(); }, () => `${sim.forward} mph`);
  simPanel.querySelectorAll("[data-repredict]").forEach((b) => b.addEventListener("click", () => { sim.path[+b.dataset.repredict].auto = true; predictPath(true); }));
  live("sp-mag", (v) => { sim.magnitude = v; }, () => `${sim.magnitude.toFixed(1)} · ${QUAKE_WORDS.find(([lo]) => sim.magnitude >= lo)[1]}`);
  live("sp-reach", (v) => { sim.reach = v; }, () => `${sim.reach} miles`);
  const on = (id, fn) => { const el = $(id); if (el) el.addEventListener("click", fn); };
  on("sim-undo", () => { sim.path.pop(); sim.sel = Math.max(0, sim.path.length - 1); changed(); });
  on("sim-clearpath", () => { sim.path = []; sim.sel = 0; sim.finding = null; changed(); });
  on("sim-along", () => { const go = SIM_KIND[sim.kind].moves ? squaresInRange : squaresAlongPath; if (!gridOn) { setGrid(true); setTimeout(go, 1200); } else go(); });
  on("sim-run", () => runSim());
  on("sim-play", () => (simPlay ? stopPlay(true) : play()));
  on("sim-play3d", () => open3dPlay());
  simPanel.querySelectorAll("[data-sq]").forEach((el) => {
    const go = () => zoomToSquare(+el.dataset.sq);
    el.addEventListener("click", go);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
  on("sim-grow", () => grow());
  on("sim-3d", () => set3d(true));
  simPanel.querySelectorAll("[data-built]").forEach((b) => b.addEventListener("click", () => {
    const y = b.dataset.built === "real" ? null : sim.builtYear ?? 1965;
    if (y === sim.builtYear) return;
    sim.builtYear = y; changed();
  }));
  simPanel.querySelectorAll("[data-builtto]").forEach((b) => b.addEventListener("click", () => { sim.builtYear = +b.dataset.builtto; changed(); }));
  const bs = $("sim-built");
  if (bs) {
    bs.addEventListener("input", () => { sim.builtYear = +bs.value; $("sim-built-v").textContent = bs.value; $("sim-built-era").textContent = `Built under: ${eraWords(sim.builtYear)}. The result shows the same disaster on their real years next to it.`; markStale(); });
    bs.addEventListener("change", () => changed());
  }
  simPanel.querySelectorAll("[data-ask]").forEach((b) => b.addEventListener("click", () => {
    if (state.busy) return;
    $("input").value = b.dataset.ask;
    send();
    if (window.matchMedia("(max-width: 860px)").matches && document.querySelector(".shell.bigmap")) $("mapsize").click();  // phone: show the chat
  }));
  simPanel.querySelectorAll("[data-whatif]").forEach((b) => b.addEventListener("click", () => {
    const id = b.dataset.whatif;
    if (sim.whatIf.has(id)) sim.whatIf.delete(id); else sim.whatIf.add(id);
    changed();
  }));
  simPanel.querySelectorAll("[data-y2050]").forEach((b) => b.addEventListener("click", () => {
    const v = b.dataset.y2050 === "1";
    if (v !== sim.y2050) { sim.y2050 = v; changed(); }
  }));
  on("sim-helene", () => setHelene(true));
  const ys = $("sim-year");
  if (ys) ys.addEventListener("input", () => setYear(+ys.value));
}
function setMode(m) {
  sim.mode = m;
  setTimeout(drawTapPoints, 0);
  if (m === "one" && sim.test !== "one") return setTest("one");
  if (m === "squares" && sim.test === "one") return setTest("squares");
  if (m === "squares" && !gridOn) { userTurned = true; setGrid(true); }
  lookMode();
  render();
}
// one building, or squares of them: the map shows only what's being tested
function setTest(t) {
  sim.test = t;
  setTimeout(drawTapPoints, 0);
  if (t === "one") {
    sim.mode = "one";
    // on a phone the panel steps down so there's map to tap
    if (window.matchMedia("(max-width: 860px)").matches && !sim.mini) { sim.mini = true; simPanel.classList.add("mini"); }
  }
  else { if (sim.mode === "one") sim.mode = "squares"; unpin(); }
  if (sim.mode === "squares" && !gridOn) { userTurned = true; setGrid(true); }
  drawSquares();
  showSimDots(Infinity);
  lookMode();
  render();
}
function oneBlock(need) {
  const ok = sim.path.length >= need;
  return `<p class="hint">${!ok ? (need === 2 ? "Draw the path first (at least two points), then tap any building in its range." : "Put it on the map first, then tap any building near it.")
    : sim.mode !== "one" ? "Switch to “Tap a building” above, then tap any building." : "Tap any buildings in its range (zoom in to see the roofs). Each opens on its own: before, after, moment by moment, and built differently."}</p>
    ${picks.length ? `<p class="gnote">Testing ${picks.length} building${picks.length > 1 ? "s" : ""}. Tap more to add them (up to ${PIN_MAX}); tap a number on the map to see that one.</p>` : ""}`;
}
// "Tap to look": the rest of the app's map taps (building cards, the grid square panel) and tools
// work while the disaster stays put. The square panel opens where this panel is, so this one steps
// aside until it closes.
function lookMode() {
  const look = sim.open && sim.mode === "look";
  state.sim = sim.open && !look;
  document.body.classList.toggle("sim-look", look);
}
const simBack = document.createElement("button");
simBack.type = "button"; simBack.className = "tool simback"; simBack.hidden = true; simBack.textContent = "← Back to your disaster";
document.body.appendChild(simBack);
simBack.addEventListener("click", () => { $("groups").hidden = true; });
new MutationObserver(() => {
  const groupsOpen = !$("groups").hidden;
  if (!sim.open) { simBack.hidden = true; return; }
  simPanel.hidden = groupsOpen;
  simBack.hidden = !groupsOpen;
  if (!groupsOpen) setTimeout(() => map.invalidateSize(), 50);
}).observe($("groups"), { attributes: true, attributeFilter: ["hidden"] });
function markStale() {
  if (sim.result && !sim.stale) { sim.stale = true; const el = simPanel.querySelector(".simres"); if (el) el.classList.add("stale"); }
}
// anything changed: redraw, and once there are results, run again shortly
function changed() {
  sim.error = null;
  drawPath();
  repin();
  if (sim.result) { sim.stale = true; clearTimeout(simRerun); simRerun = setTimeout(() => runSim(), 500); }
  render();
}
function clearResult() {
  stopPlay(false);
  sim.result = null; sim.stale = false;
  simDots.clearLayers();
  unpin();
}

// ---------------------------------------------------------------- running it
function runBody() {
  return {
    kind: sim.kind, path: sim.path, forward_mph: sim.forward, size: sim.size, rain: sim.rain, magnitude: sim.magnitude, ground: sim.ground, reach_mi: sim.reach, built_year: sim.builtYear, what_if: [...sim.whatIf], climate_2050: sim.y2050,
    squares: sim.squares.filter((s) => !s.error).map((s) => ({ label: s.label, polygons: s.polygons, skip: [...s.skip].map((k) => k.split(",").map(Number)) })),
  };
}
async function runSim() {
  if (sim.running) { sim.again = true; return; }
  sim.running = true; sim.error = null; render();
  const body = runBody();
  try {
    const r = await fetch("/api/sim/run", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "That didn't run. Try again.");
    stopPlay(false);
    const first = !sim.result;
    sim.result = d; sim.stale = false;
    sim.scrollToResult = first;
    drawSquares();
    showSimDots(Infinity);
    repin();
  } catch (e) { sim.error = e.message; sim.stale = false; }
  sim.running = false;
  render();
  if (sim.scrollToResult) { sim.scrollToResult = false; const el = simPanel.querySelector(".simres"); if (el) el.scrollIntoView({ block: "start", behavior: "smooth" }); }
  if (sim.again) { sim.again = false; runSim(); }
}
function hitText(kind, p) {
  const h = p.hit || {};
  if (kind === "hurricane") {
    const why = { "straight in": "the wind blew in off the water", "along the shore": "the wind blew along the shore", "out to sea": "the wind blew out to sea" }[h.wind_in];
    const rainy = h.rain_in != null ? `; ${h.rain_in} in of rain` : "";
    if (h.water_from === "rain") return `Gusts here: ${h.gust_mph} mph${rainy}; ${h.rain_water === "creek" ? `the creek nearby rises with the rain from the ground upstream and stands ${h.water_ft} ft deep here` : `rain water ${h.water_ft} ft deep here, more than the storm drains carry, filling the dip it sits in`}`;
    return `Gusts here: ${h.gust_mph} mph${rainy}${h.water_ft ? `; storm surge ${h.water_ft} ft above the ground${why ? ` (${why})` : ""}` : why === "the wind blew out to sea" ? "; no storm surge: the wind blew out to sea" : ""}`;
  }
  if (kind === "tornado") return h.outside ? "Outside the tornado's path" : `Gusts here: ${h.gust_mph} mph`;
  if (kind === "earthquake") return `${h.shaking[0].toUpperCase() + h.shaking.slice(1)} shaking (${h.pga_g.toFixed(2)} g), ${h.miles} miles from the fault`;
  return h.water_ft ? `Water ${h.water_ft} ft above the ground here` : h.ground_ft == null ? "Ground height unknown" : "Water doesn't reach this building";
}
function simCard(p) {
  const r = sim.result;
  const bar = (v) => `<span class="tbar"><i style="width:${Math.max(2, Math.round((v || 0) * 100))}%;background:${chanceColor(v)}"></i></span>`;
  const row = (label, v) => `<div class="trow"><span>${label}</span>${bar(v)}<b>${pctOf(v)}</b></div>`;
  const title = [p.material ? p.material.charAt(0).toUpperCase() + p.material.slice(1) : "Building", p.stories ? `${p.stories} stor${p.stories === 1 ? "y" : "ies"}` : ""].filter(Boolean).join(" · ");
  const fact = (k, v, why) => (v ? `<div class="tfact"><span>${k}</span><b>${esc(String(v))}${why ? `<small>${esc(why)}</small>` : ""}</b></div>` : "");
  return `<div class="tcard">
    <div class="ttitle">${esc(title)}</div>
    <div class="tsub">In your ${SIM_KIND[r.kind].name.toLowerCase()}</div>
    <p class="tnote">${esc(hitText(r.kind, p))}</p>
    ${row("Damage", p.chance_damaged)}${row("Bad damage", p.chance_severe)}${p.flooded ? row("Water inside", p.flooded) : ""}
    ${p.dollars ? `<div class="tmoney">Likely repairs: <b>${money(p.dollars)}</b> <span>of ${money(p.value)} to rebuild</span></div>` : ""}
    <div class="tsub">About this building</div>
    ${fact("Built", r.built_year ? `${r.built_year} (your pick; really ${p.real_year_built || "year unknown"})` : p.year_built || "year unknown")}
    ${fact("Building code era", p.code_era || "unknown", meaning("era", p.code_era || "year built unknown"))}
    ${fact("Walls", p.material || "unknown", meaning("material", p.material))}
    ${fact("Foundation", p.foundation || "unknown", meaning("foundation", p.foundation))}
  </div>`;
}
function showSimDots(upTo) {
  simDots.clearLayers();
  const r = sim.result;
  if (!r || sim.test === "one") return;
  for (const p of r.points) {
    if (!standing(r.built_year ? p.real_year_built : p.year_built)) continue;
    const reached = p.when <= upTo;
    const dot = L.circleMarker([p.lat, p.lon], { pane: "simdots", renderer: simDotRenderer, radius: 4.5, weight: 1, color: "#111", fillOpacity: reached ? 0.95 : 0.35, fillColor: reached ? chanceColor(p.chance_damaged) : "#d9d9d9" });
    dot.on("mouseover", (e) => { dot.setStyle({ radius: 8, weight: 2.5, color: "#fff" }).bringToFront(); showCard(simCard(p), e.originalEvent); });
    dot.on("mousemove", (e) => placeCard(e.originalEvent));
    dot.on("mouseout", () => { dot.setStyle({ radius: 4.5, weight: 1, color: "#111" }); hideCard(); });
    dot.on("click", (e) => { L.DomEvent.stopPropagation(e); hideCard(); pin(p); });
    dot.addTo(simDots);
  }
}

function worstSquare(r) {
  let best = -1, most = -1;
  r.squares.forEach((q, k) => { if (q.buildings && (q.expected_damaged || 0) > most) { most = q.expected_damaged || 0; best = k; } });
  return best;
}
function zoomToSquare(k) {
  const r = sim.result;
  if (!r) return;
  const pts = r.points.filter((p) => k < 0 || p.square === k);
  if (!pts.length) return;
  const phone = window.matchMedia("(max-width: 860px)").matches;
  map.flyToBounds(L.latLngBounds(pts.map((q) => [q.lat, q.lon])), { duration: 1.2, maxZoom: 16, ...(phone ? { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.round(innerHeight * 0.45)] } : { paddingTopLeft: [30, 30], paddingBottomRight: [400, 30] }) });
}

// ---------------------------------------------------------------- one building
// "Tap a building" mode (or tap a dot after a run): one building, anywhere in the storm's range,
// before the disaster and after it, moment by moment in between, and built differently if you like.
// Only that building: the other buildings' dots and the totals step aside while you look at it.
const simPin = document.createElement("section");
simPin.className = "simpin";
simPin.hidden = true;
simPin.setAttribute("aria-label", "One building");
document.querySelector(".map-wrap").appendChild(simPin);
const simPinLayer = L.layerGroup().addTo(map);
const simGhost = L.layerGroup().addTo(map);
// Several buildings can be picked; the card shows them all in a list and one (the "pinned" one)
// in full. The built-differently switches, the moment and the play are shared by all of them.
const pinOpts = { whatIf: new Set(), builtYear: null, t: Infinity, ticking: null };
const PIN_MAX = 12;
let picks = [];      // { lat, lon, square, data, loading, error, seq }
let pinned = null;   // the one shown in full
let pinTimer = null;
function mkPick(lat, lon, square) {
  const q = { lat, lon, square, data: null, loading: true, error: null, seq: 0 };
  for (const k of ["whatIf", "builtYear", "t", "ticking"]) Object.defineProperty(q, k, { get: () => pinOpts[k], set: (v) => { pinOpts[k] = v; } });
  return q;
}
const near = (q, lat, lon) => Math.abs(q.lat - lat) < 2e-5 && Math.abs(q.lon - lon) < 2e-5;

function pinBody(q) {
  return { ...runBody(), what_if: [...pinOpts.whatIf], built_year: pinOpts.builtYear, at: { lon: q.lon, lat: q.lat }, ...(q.square ? { square: q.square } : {}) };
}
function pin(p) {
  // a dot from a run: the run's own square sets the scene, as in the run
  const sq = runBody().squares[p.square];
  openPin(p.lat, p.lon, sq ? { label: sq.label, polygons: sq.polygons } : null);
}
// a tap on a building: add it to the picked ones (or show it, if it's picked already)
function openPin(lat, lon, square) {
  const had = picks.find((q) => near(q, lat, lon));
  if (had) { pinned = had; drawPinMark(); drawPin(); return; }
  if (picks.length >= PIN_MAX) { pinned.error = null; sim.error = `Up to ${PIN_MAX} buildings at a time. Take one out (×) to add another.`; render(); return; }
  if (!picks.length) pinOpts.t = Infinity;
  const q = mkPick(lat, lon, square);
  picks.push(q);
  pinned = q;
  document.body.classList.add("sim-pinned");
  drawPinMark();
  drawPin();
  fetchPin(q);
}
function removePick(q) {
  picks = picks.filter((x) => x !== q);
  if (!picks.length) { unpin(); return; }
  if (pinned === q) pinned = picks[picks.length - 1];
  drawPinMark();
  drawPin();
  if (sim.test === "one") render();
}
// test every picked building again (the disaster or the switches changed)
function fetchAll() { for (const q of picks) fetchPin(q); }
async function fetchPin(me = pinned) {
  if (!me) return;
  const seq = ++me.seq;
  me.loading = true; me.error = null;
  if (me === pinned) drawPin(); else drawPinList();
  try {
    const res = await fetch("/api/sim/one", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(pinBody(me)) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.detail || "Couldn't test this building. Try again.");
    if (seq !== me.seq || !picks.includes(me)) return;
    const dup = picks.find((x) => x !== me && near(x, d.before.lat, d.before.lon));
    if (dup) { picks = picks.filter((x) => x !== me); if (pinned === me) pinned = dup; drawPinMark(); drawPin(); return; }
    me.data = d;
    me.lat = d.before.lat; me.lon = d.before.lon; // snap to the building found
    me.square = d.square;
  } catch (e) {
    if (seq !== me.seq || !picks.includes(me)) return;
    me.error = e.message;
  }
  me.loading = false;
  if (me !== pinned) { drawPinMark(); drawPinList(); return; }
  if (me.data && !me.focused) {
    // keep the building in view, clear of its card
    me.focused = true;
    const pt = map.latLngToContainerPoint([me.lat, me.lon]), phone = window.matchMedia("(max-width: 860px)").matches;
    if (phone ? pt.y > map.getSize().y * 0.42 : pt.x < 350) focusPin();
  }
  drawPinMark();
  drawPin();
  showSimDots(Infinity);
  if (sim.test === "one") render();
}
// "Tap a building": the buildings on record on screen, as small white rings to tap
const simTapLayer = L.layerGroup().addTo(map);
let tapTimer = null, tapSeq = 0;
function drawTapPoints() {
  clearTimeout(tapTimer);
  simTapLayer.clearLayers();
  if (!sim.open || sim.mode !== "one") return;
  if (pinned && pinned.ticking) return;
  if (map.getZoom() < 15) { simTapLayer.addLayer(L.marker(map.getCenter(), { interactive: false, icon: L.divIcon({ className: "simtaphint", html: "<span>Zoom in to see the buildings</span>", iconSize: [0, 0] }) })); return; }
  tapTimer = setTimeout(async () => {
    const seq = ++tapSeq, bb = map.getBounds().pad(0.1);
    try {
      const r = await fetch(`/api/sim/points?w=${bb.getWest()}&s=${bb.getSouth()}&e=${bb.getEast()}&n=${bb.getNorth()}`);
      const d = await r.json();
      if (seq !== tapSeq || !r.ok || sim.mode !== "one") return;
      simTapLayer.clearLayers();
      for (const [x, y] of d.points) {
        const m = L.circleMarker([y, x], { pane: "simdots", renderer: simDotRenderer, radius: 5, weight: 2, color: "#fff", fillColor: "#111", fillOpacity: 0.35 });
        m.on("click", (e) => { L.DomEvent.stopPropagation(e); openPin(y, x, null); render(); });
        m.on("mouseover", () => m.setStyle({ radius: 8, fillOpacity: 0.7 }));
        m.on("mouseout", () => m.setStyle({ radius: 5, fillOpacity: 0.35 }));
        simTapLayer.addLayer(m);
      }
    } catch { /* the rings are a help; a tap on the map still finds the nearest building */ }
  }, 350);
}
map.on("moveend", drawTapPoints);
// the disaster changed: test the same building again (a moment later, in case more changes come)
function repin() {
  if (!picks.length) return;
  clearTimeout(pinTimer);
  pinTimer = setTimeout(fetchAll, 500);
}
function unpin() {
  const was = !!pinned;
  stopPinPlay();
  pinned = null;
  picks = [];
  pinOpts.whatIf = new Set(); pinOpts.builtYear = null;
  document.body.classList.remove("sim-pinned");
  simPin.hidden = true;
  simPinLayer.clearLayers();
  simGhost.clearLayers();
  if (was && sim.result && !simPlay) showSimDots(Infinity);
  if (was) render();
}
// each picked building gets its number on the map, colored by its chance of damage; tap to show it
function pickChance(q, t = Infinity) {
  const sh = q.data && (q.data.changed || q.data.after);
  if (!sh) return null;
  if (t === Infinity || !sh.story) return sh.point.chance_damaged;
  const st = sh.story.steps;
  let v = 0;
  for (const x of st) if (x.t <= t) v = x.damaged; else break;
  return v;
}
function drawPinMark() {
  simPinLayer.clearLayers();
  picks.forEach((q, i) => {
    const c = pickChance(q, pinOpts.t), on = q === pinned;
    const m = L.marker([q.lat, q.lon], { pane: "simdots", zIndexOffset: on ? 1000 : 0, icon: L.divIcon({ className: `simpick${on ? " on" : ""}`, iconSize: [0, 0], html: `<span style="background:${c == null ? "#555" : chanceColor(c)}">${i + 1}</span>` }) });
    m.on("click", (e) => { L.DomEvent.stopPropagation(e); pinned = q; drawPinMark(); drawPin(); });
    m.addTo(simPinLayer);
  });
}
const pinShown = () => pinned && pinned.data && (pinned.data.changed || pinned.data.after);
function pinEnd() {
  const st = pinShown() && pinShown().story;
  return st && st.steps.length ? Math.max(st.steps[st.steps.length - 1].t, 0.01) : 1;
}
function pinStep(t) {
  const st = pinShown() && pinShown().story && pinShown().story.steps;
  if (!st || !st.length) return null;
  let lo = 0;
  for (let i = 0; i < st.length; i++) if (st[i].t <= t) lo = i; else break;
  return st[lo];
}
// the replay (or the card's own play) is at time t
function pinAt(t) {
  if (!pinned) return;
  pinned.t = t;
  updatePin();
}
function timeWords(kind, t, end) {
  const tt = Math.min(t, end);
  if (kind === "hurricane") return tt <= 0 ? "Before the storm" : tt >= end ? "After the storm" : `Hour ${tt.toFixed(tt < 10 ? 1 : 0)} of ${Math.round(end)}`;
  if (kind === "tornado") return tt <= 0 ? "Before the tornado" : tt >= end ? "After the tornado" : `Minute ${tt.toFixed(1)} of ${end.toFixed(1)}`;
  return "";
}
function pinChart(story, end, base) {
  const st = story.steps, W = 300, H = 56, G = 6;
  const x = (t) => ((Math.min(t, end) / end) * W).toFixed(1);
  const line = (rows, vals, top, y0 = 0) => rows.map((q, i) => `${i ? "L" : "M"}${x(q.t)},${(y0 + H - (vals(q) / top) * (H - 4)).toFixed(1)}`).join("");
  const topW = Math.max(60, ...st.map((q) => q.gust_mph || 0)) * 1.1;
  const topF = Math.max(3, ...st.map((q) => q.water_ft || 0)) * 1.1;
  const hasWater = st.some((q) => q.water_ft > 0);
  const peakW = Math.max(...st.map((q) => q.gust_mph || 0)), peakF = Math.max(...st.map((q) => q.water_ft || 0));
  const y0 = H + G;
  const area = `M0,${y0 + H}` + st.map((q) => `L${x(q.t)},${(y0 + H - q.damaged * (H - 4)).toFixed(1)}`).join("") + `L${W},${(y0 + H - st[st.length - 1].damaged * (H - 4)).toFixed(1)}L${W},${y0 + H}Z`;
  return `<svg viewBox="0 0 ${W} ${y0 + H}" class="simpinchart" aria-hidden="true">
    <text x="2" y="10" class="ck">wind gusts, up to ${peakW} mph${hasWater ? ` <tspan class="cw">· water, up to ${peakF} ft</tspan>` : ""}</text>
    <path d="${line(st, (q) => q.gust_mph || 0, topW)}" class="cl wind"/>${hasWater ? `<path d="${line(st, (q) => q.water_ft || 0, topF)}" class="cl water"/>` : ""}
    <path d="${area}" class="ca"/>${base ? `<path d="${line(base.steps, (q) => q.damaged, 1, y0)}" class="cl asbuilt"/>` : ""}
    <path d="${line(st, (q) => q.severe, 1, y0)}" class="cl bad"/>
    <text x="2" y="${y0 + 10}" class="ck cd">chance of damage so far <tspan class="cb">· bad damage</tspan>${base ? ` <tspan class="cg">· as built</tspan>` : ""}</text>
    <line x1="0" x2="${W}" y1="${y0 + H}" y2="${y0 + H}" class="cz"/>
    <line id="simpin-cur" x1="0" x2="0" y1="0" y2="${y0 + H}" class="cc"/></svg>`;
}
function pinCompare(d) {
  const a = d.after && d.after.point, c = d.changed && d.changed.point;
  if (!a) return "";
  const cell = (v, f) => (v == null ? "–" : f(v));
  const row = (label, k, f) => `<tr><th>${label}</th><td>${cell(a[k], f)}</td>${c ? `<td><b>${cell(c[k], f)}</b></td>` : ""}</tr>`;
  return `<table class="simpintab"><thead><tr><th></th><th>${c ? "As built" : "After"}</th>${c ? "<th>Built differently</th>" : ""}</tr></thead><tbody>
    ${row("Damage", "chance_damaged", pctOf)}${row("Bad damage", "chance_severe", pctOf)}
    ${a.dollars != null ? row("Likely repairs", "dollars", money) : ""}${a.flooded != null ? row("Water inside", "flooded", pctOf) : ""}</tbody></table>`;
}
function pinSwitches(d) {
  const k = d.kind, opts = SIM_WHATIF.filter((w) => w[3].includes(k));
  const years = [null, 1965, 1990, 2005, NOW_YEAR];
  const yearWords = (y) => (y == null ? "Real year" : String(y));
  return `<div class="simchanges"><h5>What if ${picks.length > 1 ? "these buildings were" : "this building was"} built differently?</h5>
    ${opts.length ? `<div class="simswitches">${opts.map(([id, label, means]) => `<button type="button" class="simswitch ${pinned.whatIf.has(id) ? "on" : ""}" data-pinwhatif="${id}" aria-pressed="${pinned.whatIf.has(id)}" title="${esc(means)}"><b>${label}</b><span>${esc(means)}</span></button>`).join("")}</div>` : ""}
    ${k !== "tornado" ? `<div class="seg simseg simyears" role="group" aria-label="Year built">${years.map((y) => `<button type="button" data-pinyear="${y ?? ""}" class="${pinned.builtYear === y ? "on" : ""}" aria-pressed="${pinned.builtYear === y}">${yearWords(y)}</button>`).join("")}</div>
      <p class="hint">Built in another year: the building code of that year${pinned.builtYear ? ` (${esc(eraWords(pinned.builtYear))})` : ""}.</p>` : `<p class="hint">Tornado damage here doesn't change with the year built.</p>`}</div>`;
}
// the picked buildings, one row each, and what they add up to
function pinListHtml() {
  if (picks.length < 2) return `<p class="hint simpin-more">Tap more buildings to add them and compare.</p>`;
  const t = pinOpts.t, live = t !== Infinity && t < pinEnd();
  const rows = picks.map((q, i) => {
    const b = q.data && q.data.before, a = q.data && q.data.after && q.data.after.point, c = q.data && q.data.changed && q.data.changed.point;
    const name = b ? [b.material ? b.material.charAt(0).toUpperCase() + b.material.slice(1) : "Building", b.year_built ? b.year_built : ""].filter(Boolean).join(", ") : q.error ? "not found" : "testing…";
    const now = pickChance(q, t);
    const val = q.error ? "–" : !a ? "…" : live ? `${pctOf(now)} so far` : c ? `${pctOf(a.chance_damaged)} → <b>${pctOf(c.chance_damaged)}</b>` : `<b>${pctOf(a.chance_damaged)}</b>`;
    return `<li class="${q === pinned ? "on" : ""}"><button type="button" class="simpick-row" data-pick="${i}"><i style="background:${now == null ? "#888" : chanceColor(now)}">${i + 1}</i><span>${esc(name)}</span><em>${val}</em></button><button type="button" class="linkish" data-unpick-b="${i}" aria-label="Take out building ${i + 1}">×</button></li>`;
  }).join("");
  const done = picks.filter((q) => q.data && q.data.after);
  const sum = (f) => done.reduce((s_, q) => s_ + (f(q) || 0), 0);
  const asb = sum((q) => q.data.after.point.chance_damaged), chg = done.some((q) => q.data.changed) ? sum((q) => (q.data.changed || q.data.after).point.chance_damaged) : null;
  const dol = sum((q) => q.data.after.point.dollars), dolc = chg != null ? sum((q) => (q.data.changed || q.data.after).point.dollars) : null;
  const n1 = (v) => (v < 10 ? v.toFixed(1) : Math.round(v).toString());
  const total = done.length ? `<p class="simpick-sum">Of these ${done.length}: about <b>${n1(chg ?? asb)}</b> likely damaged${chg != null ? ` (as built: ${n1(asb)})` : ""}${dol ? `, repairs about <b>${money(dolc ?? dol)}</b>${dolc != null ? ` (as built: ${money(dol)})` : ""}` : ""}.</p>` : "";
  return `<ul class="simpicks">${rows}</ul>${total}`;
}
function drawPinList() {
  const el = simPin.querySelector("#simpin-list");
  if (!el) return;
  el.innerHTML = pinListHtml();
  wirePinList();
}
function wirePinList() {
  simPin.querySelectorAll("[data-pick]").forEach((el) => el.addEventListener("click", () => { pinned = picks[+el.dataset.pick]; drawPinMark(); drawPin(); }));
  simPin.querySelectorAll("[data-unpick-b]").forEach((el) => el.addEventListener("click", () => removePick(picks[+el.dataset.unpickB])));
}
// when a building comes out unharmed, say why in numbers and what would change it
function whyNone(d, shown) {
  const p = shown.point, h = p.hit || {};
  if (p.chance_damaged >= 0.01) return "";
  const st = shown.story && shown.story.steps;
  let msg;
  if (d.kind === "tornado") {
    const close = st && st.reduce((a, q) => (q.miles < a.miles ? q : a), st[0]);
    msg = close ? `The tornado passes ${close.miles < 1 ? `${Math.round(close.miles * 1760)} yards` : `${close.miles.toFixed(1)} miles`} from this building, and its path is only about ${Math.round(close.half_mi * 2 * 1760)} yards wide there, so its winds never reach it. Drag the path over the building, or make the tornado wider.`
      : "The tornado's winds never reach this building. Drag the path over it, or make it wider.";
  } else if (d.kind === "hurricane") {
    msg = `Gusts here reach only ${h.gust_mph || 0} mph${h.water_ft ? ` and the water ${h.water_ft} ft` : `, no storm surge reaches it${h.rain_in != null ? `, and its ${h.rain_in} in of rain is no more than the storm drains carry` : ""}`}. Buildings start to get damaged at about 60 to 70 mph gusts. Make the storm stronger near here, move its path closer, or slow it down and make it wetter for more rain.`;
  } else if (d.kind === "earthquake") {
    msg = `The shaking here is ${h.shaking || "too weak"}, too weak to damage this building. Make the earthquake bigger or move it closer.`;
  } else {
    msg = h.water_ft ? `The water is ${h.water_ft} ft deep here, not high enough to reach the first floor.` : "The water doesn't reach this building. Make the flood deeper or move it closer.";
  }
  return `<p class="simpin-zero">${esc(msg)}</p>`;
}
function drawPin() {
  if (!pinned) { simPin.hidden = true; return; }
  const d = pinned.data, b = d && d.before;
  const title = !b ? "A building" : [b.material ? b.material.charAt(0).toUpperCase() + b.material.slice(1) : "Building", b.stories ? `${b.stories} stor${b.stories === 1 ? "y" : "ies"}` : ""].filter(Boolean).join(" · ");
  const kindName = SIM_KIND[sim.kind] ? SIM_KIND[sim.kind].name.toLowerCase() : "disaster";
  const shown = pinShown();
  let body = "";
  if (pinned.error) body = `<p class="gnote">${esc(pinned.error)}</p>`;
  else if (!d) body = `<p class="gnote">Testing this building in your ${esc(kindName)}…</p>`;
  else {
    const moving = !!(shown && shown.story);
    const fact = (k, v) => (v ? `<div class="tfact"><span>${k}</span><b>${esc(String(v))}</b></div>` : "");
    body = `
    <div class="simba"><div class="simba-col"><span class="simba-h">Before</span>
      <b>Standing, no damage</b>${b.value ? `<small>${money(b.value)} to rebuild</small>` : ""}</div>
      <div class="simba-col"><span class="simba-h">After</span>
      <b style="color:${chanceColor(shown.point.chance_damaged)}">${pctOf(shown.point.chance_damaged)} chance of damage</b><small>${esc(shown.reached ? hitText(d.kind, shown.point) : `Out of the ${kindName}'s damaging reach. ${hitText(d.kind, shown.point)}`)}</small></div></div>
    ${whyNone(d, shown)}
    ${moving ? `<p class="simpin-when" id="simpin-when"></p>
      <div class="simpin-now" id="simpin-now"></div>
      ${pinChart(shown.story, pinEnd(), d.changed && d.after.story)}
      <input type="range" id="simpin-t" min="0" max="1000" step="1" aria-label="Moment, from before to after">
      <div class="simpin-btns"><button type="button" class="tool" id="simpin-play">${pinned.ticking || simPlay ? "■ Stop" : "▶ Watch it happen to this building"}</button>
        <button type="button" class="tool" id="simpin-3d">▶ Watch it in 3D</button></div>` : ""}
    ${pinCompare(d)}
    ${pinSwitches(d)}
    <details class="simpin-about"><summary>About this building</summary>
      ${fact("Built", b.year_built ? `${b.year_built}${b.year_source ? ` (${b.year_source})` : ""}` : "year unknown")}
      ${fact("Building code era", b.code_era || "unknown")}${fact("Walls", b.material || "unknown")}${fact("Foundation", b.foundation || "unknown")}
      ${fact("Who lives there", b.occupancy)}${fact("Flood zone", b.flood_zone)}${fact("Around it", b.green)}</details>`;
  }
  simPin.innerHTML = `<div class="ghead"><b>${picks.length > 1 ? `Your ${picks.length} buildings` : esc(title)}</b><button type="button" class="close" id="simpin-x" aria-label="Close">×</button></div>
    <div id="simpin-list">${pinListHtml()}</div>
    ${picks.length > 1 ? `<h5 class="simpin-which"><i style="background:${pickChance(pinned) == null ? "#888" : chanceColor(pickChance(pinned))}">${picks.indexOf(pinned) + 1}</i>${esc(title)}</h5>` : ""}
    ${b ? `<p class="hint simpin-facts">${esc([b.year_built ? `built ${b.year_built}` : "year built unknown", b.code_era, b.foundation, b.occupancy].filter(Boolean).join(" · "))}</p>` : ""}
    ${pinned.loading && d ? `<p class="gnote">Updating…</p>` : ""}${body}`;
  simPin.hidden = false;
  simPin.querySelector("#simpin-x").addEventListener("click", unpin);
  wirePinList();
  const pb = simPin.querySelector("#simpin-play");
  if (pb) pb.addEventListener("click", () => {
    if (pinned.ticking) { stopPinPlay(); updatePin(); return; }
    if (simPlay) { stopPlay(true); return; }
    // with a run on the map, the whole replay; otherwise this building's own
    if (sim.result && sim.mode !== "one" && !pinned.whatIf.size && pinned.builtYear == null) play(); else pinPlay();
  });
  const p3 = simPin.querySelector("#simpin-3d");
  if (p3) p3.addEventListener("click", () => open3dPlay());  // the picked buildings, or the whole run
  const sl = simPin.querySelector("#simpin-t");
  if (sl) sl.addEventListener("input", () => { if (simPlay) stopPlay(true); stopPinPlay(); pinned.t = (+sl.value / 1000) * pinEnd(); updatePin(true); });
  simPin.querySelectorAll("[data-pinwhatif]").forEach((el) => el.addEventListener("click", () => {
    const id = el.dataset.pinwhatif;
    if (pinned.whatIf.has(id)) pinned.whatIf.delete(id); else pinned.whatIf.add(id);
    fetchAll();
  }));
  simPin.querySelectorAll("[data-pinyear]").forEach((el) => el.addEventListener("click", () => {
    const y = el.dataset.pinyear ? +el.dataset.pinyear : null;
    if (y === pinned.builtYear) return;
    pinned.builtYear = y;
    fetchAll();
  }));
  updatePin();
}
function updatePin(fromSlider) {
  if (!pinned || !pinShown() || !pinShown().story || simPin.hidden) return;
  const d = pinned.data, end = pinEnd(), t = Math.min(pinned.t, end);
  const q = pinStep(t) || pinShown().story.steps[0];
  const when = simPin.querySelector("#simpin-when"), now = simPin.querySelector("#simpin-now");
  if (!when || !now) return;
  when.textContent = timeWords(d.kind, t, end);
  const tile = (k, v, sub) => `<div class="pt"><span>${k}</span><b>${v}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
  const tiles = [tile("Wind gusts", `${q.gust_mph} mph`)];
  if (d.kind === "hurricane") {
    const fromRain = q.surge_ft != null && q.water_ft > q.surge_ft;
    tiles.push(tile(fromRain ? "Rain water" : "Storm surge", q.water_ft ? `${q.water_ft} ft` : "none", q.water_ft ? "above the ground" : ""));
    if (q.rain_in != null) tiles.push(tile("Rain so far", `${q.rain_in} in`));
  }
  tiles.push(tile(d.kind === "hurricane" ? "Eye" : "Tornado", `${q.miles < 1 ? q.miles.toFixed(1) : Math.round(q.miles)} mi away`));
  const bar = (v) => `<span class="tbar"><i style="width:${Math.max(2, Math.round((v || 0) * 100))}%;background:${chanceColor(v)}"></i></span>`;
  now.innerHTML = `<div class="pts">${tiles.join("")}</div>
    <div class="trow"><span>Damage so far</span>${bar(q.damaged)}<b>${pctOf(q.damaged)}</b></div>
    <div class="trow"><span>Bad damage</span>${bar(q.severe)}<b>${pctOf(q.severe)}</b></div>`;
  const cur = simPin.querySelector("#simpin-cur");
  if (cur) { const xx = ((t / end) * 300).toFixed(1); cur.setAttribute("x1", xx); cur.setAttribute("x2", xx); }
  const sl = simPin.querySelector("#simpin-t");
  if (sl && !fromSlider) sl.value = Math.round((t / end) * 1000);
  const pb = simPin.querySelector("#simpin-play");
  if (pb) pb.textContent = pinned.ticking || simPlay ? "■ Stop" : "▶ Watch it happen to this building";
  if (picks.length > 1) { drawPinList(); drawPinMark(); }
  if (fromSlider || pinned.ticking) { if (sim.result && sim.mode !== "one") showSimDots(t); drawGhost(t < end ? q : null); }
  else if (!simPlay) drawGhost(null);
}
// the storm where it is at that moment, from the building's own story
function drawGhost(q) {
  simGhost.clearLayers();
  if (!q || q.lat == null) return;
  const kind = pinned && pinned.data && pinned.data.kind;
  const r = kind === "hurricane" ? (q.r74_mi || 0) * MILE_M : (q.half_mi || 0) * MILE_M;
  if (r > 0) L.circle([q.lat, q.lon], { radius: r, color: "#c1121f", weight: 2, fillColor: "#c1121f", fillOpacity: 0.14, interactive: false }).addTo(simGhost);
  if (q.eye_mi) L.circle([q.lat, q.lon], { radius: q.eye_mi * MILE_M, color: "#fff", weight: 2, fill: false, interactive: false }).addTo(simGhost);
  L.circleMarker([q.lat, q.lon], { radius: 5, color: "#fff", weight: 2, fillColor: "#c1121f", fillOpacity: 1, interactive: false }).addTo(simGhost);
}
// the card's own replay: this building from before to after, with the storm drawn as it passes
function pinPlay() {
  stopPinPlay();
  const end = pinEnd(), secs = 10;
  let t0 = 0;
  pinned.ticking = requestAnimationFrame(function step(now) {
    if (!pinned || !pinned.ticking) return;
    if (!t0) t0 = now;
    pinned.t = Math.min(1, (now - t0) / 1000 / secs) * end;
    updatePin();
    if (pinned.t < end) pinned.ticking = requestAnimationFrame(step);
    else { pinned.ticking = null; simGhost.clearLayers(); updatePin(); drawPinMark(); focusPin(); }
  });
  // the storm comes from far away: show the building and the storm's path around it
  const st = pinShown().story.steps;
  const pts = st.filter((q) => q.miles < 60).map((q) => [q.lat, q.lon]).concat(picks.map((q) => [q.lat, q.lon]));
  const phone = window.matchMedia("(max-width: 860px)").matches;
  map.fitBounds(L.latLngBounds(pts), { maxZoom: 14, ...(phone ? { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.round(innerHeight * 0.55)] } : { paddingTopLeft: [350, 30], paddingBottomRight: [400, 30] }) });
  updatePin();
}
// back to the building, close enough to see it and its neighbors
function focusPin() {
  if (!pinned) return;
  const phone = window.matchMedia("(max-width: 860px)").matches;
  let bb = L.latLng(pinned.lat, pinned.lon).toBounds(300);
  for (const q of picks) bb = bb.extend([q.lat, q.lon]);
  map.flyToBounds(bb, { duration: 1.2, maxZoom: 17, ...(phone ? { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.round(innerHeight * 0.55)] } : { paddingTopLeft: [350, 30], paddingBottomRight: [400, 30] }) });
}
function stopPinPlay() {
  if (pinned && pinned.ticking) { cancelAnimationFrame(pinned.ticking); pinned.ticking = null; }
  simGhost.clearLayers();
}

// ---------------------------------------------------------------- the replay
function stopPlay(redraw) {
  if (simPlay) { cancelAnimationFrame(simPlay.raf); simPlay = null; }
  simAnim.clearLayers();
  if (!map.hasLayer(simLayer)) map.addLayer(simLayer);
  if (redraw && sim.result) { showSimDots(Infinity); render(); }
  if (pinned) updatePin();
}
// the storm drawn to its real size: a spinning cloud for a hurricane, a funnel for a tornado
const STORM_SVG = `<svg viewBox="-100 -100 200 200" aria-hidden="true">
  <defs><radialGradient id="sgCloud"><stop offset="0" stop-color="#fff" stop-opacity="0.95"/><stop offset="0.55" stop-color="#eef3f8" stop-opacity="0.6"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>
  <g class="spin">
    <circle r="96" fill="url(#sgCloud)" opacity="0.55"/>
    ${[0, 72, 144, 216, 288].map((r) => `<path transform="rotate(${r})" d="M 8 -6 C 40 -30 80 -10 96 30 C 70 0 40 -12 10 6 Z" fill="#fff" opacity="0.8"/>`).join("")}
    <circle r="16" fill="none" stroke="#fff" stroke-width="9" opacity="0.95"/>
  </g>
  <circle r="7" fill="#1d3557" opacity="0.65"/>
</svg>`;
const FUNNEL_SVG = `<svg viewBox="-50 -50 100 100" aria-hidden="true"><g class="spin">
  <circle r="46" fill="rgb(230 230 230 / 0.35)" stroke="#fff" stroke-width="4" stroke-dasharray="12 8"/>
  <circle r="31" fill="rgb(90 90 90 / 0.55)" stroke="#eee" stroke-width="4" stroke-dasharray="16 6"/>
  <circle r="15" fill="#2b2b2b" stroke="#fff" stroke-width="2"/>
  ${[0, 90, 180, 270].map((r) => `<rect transform="rotate(${r}) translate(38 -4)" width="9" height="7" fill="#8a5a2b" stroke="#fff" stroke-width="1"/>`).join("")}
</g></svg>`;
const QUAKE_M_S = 3500;  // shaking spreads about 3.5 km a second
const metersPx = (lat, lon, m) => {
  // how many screen pixels a distance in meters is, here and at this zoom
  const a = map.latLngToContainerPoint([lat, lon]), b = map.latLngToContainerPoint([lat + m / 111320, lon]);
  return Math.abs(a.y - b.y);
};
function sizeIcon(marker, px) {
  const el = marker.getElement();
  if (!el) return;
  el.style.width = el.style.height = `${px}px`;
  el.style.marginLeft = el.style.marginTop = `${-px / 2}px`;
}
function play() {
  const r = sim.result;
  if (!r) return;
  stopPlay(false);
  const track = r.replay.track || [];
  if (!track.length) return;
  const end = Math.max(...r.points.map((p) => p.when), r.replay.hours || r.replay.minutes || r.replay.seconds || 0, 0.01);
  const secs = r.kind === "hurricane" ? 12 : 9;
  const moving = r.kind === "hurricane" || r.kind === "tornado";
  // the plotted points step aside so the storm itself is what you see
  map.removeLayer(simLayer);
  const ll = track.map((q) => [q.lat, q.lon]);
  const parts = {};
  if (moving) {
    L.polyline(ll, { color: "#fff", weight: 2, opacity: 0.7, dashArray: "6 6", interactive: false }).addTo(simAnim);
    if (r.kind === "hurricane") {
      parts.gale = L.circle(ll[0], { radius: 1, color: "#f4a261", weight: 1.5, dashArray: "5 5", fillColor: "#f4a261", fillOpacity: 0.1, interactive: false }).addTo(simAnim);
      parts.trail = L.polygon([], { stroke: false, fillColor: "#c1121f", fillOpacity: 0.22, interactive: false }).addTo(simAnim);
      if (track[0].r74_mi) L.circle(ll[0], { radius: track[0].r74_mi * MILE_M, stroke: false, fillColor: "#c1121f", fillOpacity: 0.22, interactive: false }).addTo(simAnim);
      parts.hurr = L.circle(ll[0], { radius: 1, color: "#c1121f", weight: 2, fillColor: "#c1121f", fillOpacity: 0.16, interactive: false }).addTo(simAnim);
      parts.wall = L.circle(ll[0], { radius: 1, color: "#fff", weight: 2, fill: false, interactive: false }).addTo(simAnim);
    } else {
      parts.trail = L.polygon([], { color: "#fff", weight: 1.5, fillColor: "#c1121f", fillOpacity: 0.4, interactive: false }).addTo(simAnim);
    }
    parts.icon = L.marker(ll[0], { icon: L.divIcon({ className: `simvortex ${r.kind}`, html: r.kind === "hurricane" ? STORM_SVG : FUNNEL_SVG, iconSize: [60, 60] }), interactive: false, zIndexOffset: 1900 }).addTo(simAnim);
    parts.lab = L.marker(ll[0], { icon: L.divIcon({ className: "simstorm", html: `<span class="lab"></span>`, iconSize: [0, 0] }), interactive: false, zIndexOffset: 2000 }).addTo(simAnim);
  } else if (r.kind === "earthquake") {
    if (ll.length > 1) L.polyline(ll, { color: "#6a4c93", weight: 5, opacity: 0.9, interactive: false }).addTo(simAnim);
    parts.felt = L.circle(ll[0], { radius: 1, stroke: false, fillColor: "#6a4c93", fillOpacity: 0.12, interactive: false }).addTo(simAnim);
    parts.waves = [0, 1, 2].map(() => L.circle(ll[0], { radius: 1, color: "#6a4c93", weight: 3, fill: false, interactive: false }).addTo(simAnim));
  } else {
    parts.water = ll.map((q) => L.circle(q, { radius: 1, color: "#1f6fbf", weight: 2, fillColor: "#3f7fbf", fillOpacity: 0.3, interactive: false }).addTo(simAnim));
  }
  // where the storm is at time t (hurricane: by hour; tornado: by share of the path)
  const segs = track.slice(1).map((b, i) => map.distance(ll[i], [b.lat, b.lon]));
  const total = segs.reduce((x, y) => x + y, 0) || 1;
  const along = (t) => {
    let i = 0, f = 0;
    if (r.kind === "hurricane") {
      while (i + 1 < track.length && track[i + 1].hour <= t) i++;
      const a = track[i], b = track[Math.min(i + 1, track.length - 1)];
      f = b.hour > a.hour ? Math.min(1, (t - a.hour) / (b.hour - a.hour)) : 0;
    } else {
      let d = (t / end) * total;
      while (i < segs.length - 1 && d > segs[i]) { d -= segs[i]; i++; }
      f = segs[i] ? Math.min(1, d / segs[i]) : 0;
    }
    const a = track[i], b = track[Math.min(i + 1, track.length - 1)], mix = (k) => (a[k] ?? 0) + ((b[k] ?? 0) - (a[k] ?? 0)) * f;
    return { i, lat: mix("lat"), lon: mix("lon"), mph: mix("mph"), eye: mix("eye_mi"), r74: mix("r74_mi"), r39: mix("r39_mi"), width: mix("width_yd") };
  };
  const draw = (t) => {
    const at = along(t), here = [at.lat, at.lon];
    if (r.kind === "hurricane") {
      const done = track.slice(0, at.i + 1).concat([{ lat: at.lat, lon: at.lon, r74_mi: at.r74 }]);
      parts.trail.setLatLngs(done.length > 1 ? bandPolygon(done, done.map((q) => q.r74_mi)) : []);
      parts.gale.setLatLng(here).setRadius(Math.max(1, at.r39 * MILE_M));
      parts.hurr.setLatLng(here).setRadius(Math.max(1, at.r74 * MILE_M));
      parts.wall.setLatLng(here).setRadius(Math.max(1, at.eye * MILE_M));
      parts.icon.setLatLng(here);
      sizeIcon(parts.icon, Math.max(44, Math.min(2400, 2 * metersPx(at.lat, at.lon, Math.max(at.r74, at.eye * 2) * MILE_M))));
      parts.lab.setLatLng(here);
      const lab = parts.lab.getElement() && parts.lab.getElement().querySelector(".lab");
      if (lab) lab.innerHTML = `Hour ${Math.round(t)} · <b>${Math.round(at.mph)} mph</b> ${esc((levelOf("hurricane", at.mph) || [])[1] || "")}<br><span>Hurricane-force wind ${Math.round(at.r74)} mi out · strong wind ${Math.round(at.r39)} mi</span>`;
    } else if (r.kind === "tornado") {
      const done = track.slice(0, at.i + 1).concat([{ lat: at.lat, lon: at.lon, width_yd: at.width }]);
      parts.trail.setLatLngs(done.length > 1 ? bandPolygon(done, done.map((q) => q.width_yd / 1760 / 2)) : []);
      parts.icon.setLatLng(here);
      sizeIcon(parts.icon, Math.max(46, Math.min(600, metersPx(at.lat, at.lon, at.width * 0.9144) * 1.15)));
      parts.lab.setLatLng(here);
      const lab = parts.lab.getElement() && parts.lab.getElement().querySelector(".lab");
      const ef = (levelOf("tornado", at.mph) || [])[1] || "";
      if (lab) lab.innerHTML = `<b>${Math.round(at.mph)} mph</b> ${esc(ef)}<br><span>${Math.round(at.width)} yards wide</span>`;
    } else if (r.kind === "earthquake") {
      const m = t * QUAKE_M_S;
      parts.felt.setRadius(Math.max(1, m));
      parts.waves.forEach((w, k) => { const rad = m - k * 6 * QUAKE_M_S; w.setRadius(Math.max(1, rad)).setStyle({ opacity: rad > 0 ? 0.9 - k * 0.25 : 0 }); });
    } else {
      const reach = (r.replay.reach_mi || 1) * MILE_M, f = Math.min(1, t / end);
      parts.water.forEach((c) => c.setRadius(Math.max(1, f * reach)));
    }
  };
  let lastShown = -1, t0 = 0;
  const step = (now) => {
    if (!t0) t0 = now;
    const t = Math.min(1, (now - t0) / 1000 / secs) * end;
    draw(t);
    pinAt(t);
    const shown = Math.floor((t / end) * 60);
    if (shown !== lastShown) { lastShown = shown; showSimDots(t); }
    if (t < end) simPlay.raf = requestAnimationFrame(step);
    else {
      simPlay = null;
      showSimDots(Infinity);
      pinAt(Infinity);
      setTimeout(() => {
        if (simPlay) return;
        simAnim.clearLayers();
        if (!map.hasLayer(simLayer)) map.addLayer(simLayer);
        render();
        // back to the buildings, to see how each one did
        // (the hardest-hit square, close enough that each dot is its own building)
        // (or the building you're following)
        if (pinned && sim.open) {
          const phone = window.matchMedia("(max-width: 860px)").matches;
          map.flyToBounds(L.latLng(pinned.lat, pinned.lon).toBounds(300), { duration: 1.2, maxZoom: 17, ...(phone ? { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.round(innerHeight * 0.55)] } : { paddingTopLeft: [350, 30], paddingBottomRight: [400, 30] }) });
        }
        else if (moving && sim.open && r.points.length) zoomToSquare(worstSquare(r));
      }, 1500);
    }
  };
  simPlay = { raf: 0 };
  simGhost.clearLayers();
  showSimDots(-1);
  pinAt(0);
  render();
  // show the whole path and the storm's reach, then play
  if (moving) {
    const pad = (q) => (r.kind === "hurricane" ? (q.r74_mi || 0) * 1609 : 400);
    let bounds = L.latLngBounds(ll);
    for (const q of track) bounds = bounds.extend(L.latLng(q.lat, q.lon).toBounds(2 * pad(q)));
    const phone = window.matchMedia("(max-width: 860px)").matches;
    map.fitBounds(bounds, phone ? { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.round(innerHeight * 0.45)], animate: false } : { paddingTopLeft: [30, 30], paddingBottomRight: [400, 30], animate: false });
  }
  draw(0);
  simPlay.raf = requestAnimationFrame(step);
}

// ---------------------------------------------------------------- opening and the map
let simHidGroups = false;
function setSim(on) {
  sim.open = on;
  lookMode();
  simPanel.hidden = !on;
  simBtn.classList.toggle("on", on);
  simBtn.setAttribute("aria-pressed", String(on));
  document.body.classList.toggle("sim-open", on);
  // quick taps to place points would otherwise zoom the map in
  if (on) map.doubleClickZoom.disable(); else map.doubleClickZoom.enable();
  setTimeout(drawTapPoints, 0);
  if (on) {
    // the square panel sits in the same place
    simHidGroups = !$("groups").hidden;
    $("groups").hidden = true;
    hideCard();
    map.closePopup();
    cellLayer.clearLayers();
    if (window.matchMedia("(max-width: 860px)").matches && !document.querySelector(".shell.bigmap")) $("mapsize").click();
    render();
  } else {
    stopPlay(false);
    if (hel.on) setHelene(false);
    simLayer.clearLayers(); simSqLayer.clearLayers(); simDots.clearLayers(); simTapLayer.clearLayers(); unpin();
    if (simHidGroups) $("groups").hidden = false;
  }
  setTimeout(() => map.invalidateSize(), 50);
}
simBtn.addEventListener("click", () => {
  setSim(!sim.open);
  if (sim.open) { drawPath(); drawSquares(); if (sim.result) showSimDots(Infinity); }
});
map.on("click", (e) => {
  if (!sim.open || !sim.kind || hel.on || sim.mode === "look" || state.drawing) return;
  const t = e.originalEvent && e.originalEvent.target;
  if (t && t.closest && t.closest(".leaflet-marker-icon, .leaflet-popup, .leaflet-control")) return;
  if (sim.mode === "one") {
    if (sim.path.length < (SIM_KIND[sim.kind].moves ? 2 : 1)) { sim.error = "Draw the disaster first, then tap a building."; render(); return; }
    openPin(e.latlng.lat, e.latlng.lng, null);
    render();
    return;
  }
  if (sim.mode === "squares") {
    if (!f) { sim.error = gridOn ? "That spot isn't in a grid square on screen. Try zooming in a little." : "Turn on the 1-mile grid to pick squares."; render(); return; }
    toggleSquare(f);
    return;
  }
  if (sim.path.length >= 40) return;
  sim.path.push(newPoint(e.latlng));
  sim.sel = sim.path.length - 1;
  changed();
  predictPath(true);
  const row = simPanel.querySelector(`[data-pt="${sim.sel}"]`);
  if (row) row.scrollIntoView({ block: "nearest" });
});
