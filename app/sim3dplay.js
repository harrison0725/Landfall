// "Watch it happen in 3D": the disaster you made, played over the buildings in 3D. Each building
// is a block as tall as its floors, on the satellite photo; it turns from white to its color as
// the storm damages it, and settles lower when the damage is bad. The storm is drawn to its real
// size: a hurricane's wall of cloud around the eye with its bands turning, a tornado's funnel.
// The camera follows the storm in from far away, then comes down to the buildings as it hits.
// Uses sim.js's run (squares) or picked buildings (one building) and sim3d.js's map helpers.
"use strict";

const P3 = { raf: 0, t: 0, end: 1, playing: false, scene: null, last: 0, slow: 0 };
const P3_SECS = 22;  // a whole replay, in seconds
const M_PER_MI = 1609.34;

function circ(lon, lat, rM, n = 72) {
  const k = Math.cos((lat * Math.PI) / 180), out = [];
  for (let i = 0; i <= n; i++) {
    const a = (2 * Math.PI * i) / n;
    out.push([lon + (rM * Math.cos(a)) / (111320 * k), lat + (rM * Math.sin(a)) / 111320]);
  }
  return out;
}
const ring = (lon, lat, r0, r1, n = 72) => [circ(lon, lat, r1, n), circ(lon, lat, r0, n).reverse()];
// a curved band of cloud spiralling in toward the eye, turned by `turn` radians
function arm(lon, lat, rIn, rOut, turn, width) {
  const k = Math.cos((lat * Math.PI) / 180), side = [], other = [];
  for (let i = 0; i <= 24; i++) {
    const f = i / 24, r = rIn + (rOut - rIn) * f, a = turn + f * 3.2, w = width * (1 - 0.75 * f);
    const p = (rr) => [lon + (rr * Math.cos(a)) / (111320 * k), lat + (rr * Math.sin(a)) / 111320];
    side.push(p(r - w / 2)); other.push(p(r + w / 2));
  }
  return [side.concat(other.reverse(), [side[0]])];
}
const fc = (features) => ({ type: "FeatureCollection", features });
const poly = (coordinates, properties = {}) => ({ type: "Feature", properties, geometry: { type: "Polygon", coordinates } });
function milesBetween(a, b) {
  const k = Math.cos((((a[1] + b[1]) / 2) * Math.PI) / 180);
  return Math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 69.05;
}

// ---------------------------------------------------------------- what to play
// the buildings, each with how its damage goes over time; and where the storm is when
function sceneFromRun() {
  const r = sim.result;
  const mid = (pts) => [pts.reduce((t, p) => t + p.lon, 0) / pts.length, pts.reduce((t, p) => t + p.lat, 0) / pts.length];
  const by = new Map();
  for (const p of r.points) { if (!by.has(p.square)) by.set(p.square, []); by.get(p.square).push(p); }
  // the hardest-hit square and the ones within a few miles of it: one town, sharp enough to see
  const main = [...by.values()].reduce((a, b) => (b.reduce((t, p) => t + p.chance_damaged, 0) > a.reduce((t, p) => t + p.chance_damaged, 0) ? b : a));
  const c0 = mid(main);
  const pts = r.points.filter((p) => milesBetween([p.lon, p.lat], c0) <= 3).slice(0, 4000);
  const track = (r.replay.track || []).map((q) => ({ ...q, t: r.kind === "hurricane" ? q.hour : null }));
  const end = Math.max(...pts.map((p) => p.when), r.replay.hours || r.replay.minutes || 0, 0.01);
  if (r.kind === "tornado") {
    // a tornado's track is its drawn path: time runs along it evenly
    const seg = track.slice(1).map((b, i) => milesBetween([track[i].lon, track[i].lat], [b.lon, b.lat]));
    const tot = seg.reduce((a, b) => a + b, 0) || 1;
    let run = 0;
    track.forEach((q, i) => { q.t = (run / tot) * end; run += seg[i] || 0; });
  }
  const blds = pts.map((p) => ({
    lon: p.lon, lat: p.lat, hft: Math.max(1, p.stories || 1) * STORY_M / FT, when: p.when,
    dmg: p.chance_damaged, bad: p.chance_severe || 0, water: (p.hit && p.hit.water_ft) || 0, rainWater: !!(p.hit && p.hit.water_from === "rain"), mine: false,
  }));
  return { kind: r.kind, track, end, blds, picked: [], center: c0, label: `${blds.length.toLocaleString()} buildings near the hardest-hit square` };
}
function sceneFromPicks() {
  const ps = picks.filter((q) => q.data && (q.data.changed || q.data.after) && (q.data.changed || q.data.after).story);
  if (!ps.length) return null;
  const story = (q) => (q.data.changed || q.data.after).story.steps;
  const steps = story(pinned && ps.includes(pinned) ? pinned : ps[0]);
  const track = steps.map((s) => ({ t: s.t, lon: s.lon, lat: s.lat, r74_mi: s.r74_mi, eye_mi: s.eye_mi, width_yd: s.half_mi != null ? s.half_mi * 2 * 1760 : null }));
  const end = Math.max(...ps.map((q) => story(q)[story(q).length - 1].t), 0.01);
  const blds = ps.map((q) => {
    const b = q.data.before;
    return { lon: q.lon, lat: q.lat, hft: Math.max(1, b.stories || 1) * STORY_M / FT, steps: story(q), mine: true, n: picks.indexOf(q) + 1 };
  });
  const c0 = [blds.reduce((t, b) => t + b.lon, 0) / blds.length, blds.reduce((t, b) => t + b.lat, 0) / blds.length];
  return { kind: ps[0].data.kind, track, end, blds, picked: blds.slice(), center: c0, label: `your ${blds.length === 1 ? "building" : `${blds.length} buildings`}` };
}
// a building at time t: its damage so far, bad damage so far, water around it
function bldAt(b, t) {
  if (b.steps) {
    let q = b.steps[0];
    for (const s of b.steps) if (s.t <= t) q = s; else break;
    return { dmg: q.damaged, bad: q.severe, water: q.water_ft || 0, surge: q.surge_ft ?? q.water_ft ?? 0, gust: q.gust_mph, rain: q.rain_in };
  }
  if (b.ctx) return { dmg: 0, bad: 0, water: 0 };
  // from a run: each building's damage lands over the hour before its strongest wind or water
  const ramp = Math.max(0.02, P3.end * 0.04);
  const f = Math.max(0, Math.min(1, (t - (b.when - ramp)) / ramp));
  const w = Math.max(0, 1 - Math.abs(t - b.when) / Math.max(0.1, P3.end * 0.15));
  // rain water rises as the rain adds up and stays; surge comes and goes with the storm
  const water = b.rainWater ? b.water * f : b.water * w;
  return { dmg: b.dmg * f, bad: b.bad * f, water, surge: b.rainWater ? 0 : water };
}
function stormAt(t) {
  const tr = P3.scene.track;
  if (!tr.length) return null;
  let i = 0;
  while (i + 1 < tr.length && tr[i + 1].t <= t) i++;
  const a = tr[i], b = tr[Math.min(i + 1, tr.length - 1)];
  const f = b.t > a.t ? Math.max(0, Math.min(1, (t - a.t) / (b.t - a.t))) : 0;
  const mix = (k) => (a[k] == null ? b[k] : b[k] == null ? a[k] : a[k] + (b[k] - a[k]) * f);
  return { lon: mix("lon"), lat: mix("lat"), mph: mix("mph"), eye: mix("eye_mi"), r74: mix("r74_mi"), r39: mix("r39_mi"), width: mix("width_yd"),
    dir: Math.atan2(b.lat - a.lat, (b.lon - a.lon) * Math.cos((a.lat * Math.PI) / 180)) };
}

// ---------------------------------------------------------------- drawing the storm
function stormFeatures(s, t) {
  const kind = P3.scene.kind;
  if (!s) return { flat: fc([]), tall: fc([]) };
  if (kind === "hurricane") {
    const eye = Math.max(0.5, s.eye || 8) * M_PER_MI, r74 = (s.r74 || 0) * M_PER_MI, r39 = Math.max(r74, (s.r39 || s.r74 * 1.8 || 0) * M_PER_MI);
    const spin = -t * 2.2;  // counterclockwise, as seen from above
    const flat = [poly([circ(s.lon, s.lat, r39 || eye * 4)], { c: "#f4a261", o: 1 }), poly([circ(s.lon, s.lat, r74 || eye * 2.5)], { c: "#c1121f", o: 1 })];
    const tall = [poly(ring(s.lon, s.lat, eye * 0.75, eye * 1.35), { base: 600, top: 9000, c: "#ffffff" })];
    for (let k = 0; k < 5; k++) tall.push(poly(arm(s.lon, s.lat, eye * 1.4, Math.max(eye * 4, r39 * 0.95), spin + (k * 2 * Math.PI) / 5, eye * 0.9), { base: 900, top: 2600, c: "#eef3f8" }));
    return { flat: fc(flat), tall: fc(tall) };
  }
  if (kind === "tornado") {
    const half = Math.max(30, ((s.width || 300) * 0.9144) / 2);
    const flat = [poly([circ(s.lon, s.lat, half * 1.25, 48)], { c: "#7a5c3e", o: 1 })];
    const tall = [];
    // a funnel: stacked rings, narrow at the ground, wide at the cloud, swaying a little
    for (let k = 0; k < 14; k++) {
      const h0 = k * 90, f = k / 13, rr = half * (0.28 + 1.5 * f * f), sway = Math.sin(t * 9 + k * 0.5) * half * 0.12 * f;
      const k2 = Math.cos((s.lat * Math.PI) / 180);
      tall.push(poly(ring(s.lon + sway / (111320 * k2), s.lat, rr * 0.55, rr, 40), { base: h0, top: h0 + 95, c: k > 11 ? "#4a4a4a" : "#7d7d7d" }));
    }
    tall.push(poly([circ(s.lon, s.lat, half * 6, 48)], { base: 1260, top: 1500, c: "#3d3d3d" }));
    return { flat: fc(flat), tall: fc(tall) };
  }
  return { flat: fc([]), tall: fc([]) };
}
// streaks of wind blowing through the town, around the eye (counterclockwise, turned in a little)
function windFeatures(s, t, strength) {
  const sc = P3.scene, out = [];
  if (!s || strength <= 0.02) return fc(out);
  const [cx, cy] = sc.center, k = Math.cos((cy * Math.PI) / 180), span = 0.012;
  let ang;
  if (sc.kind === "tornado") ang = Math.atan2(cy - s.lat, (cx - s.lon) * k) + Math.PI / 2;
  else ang = Math.atan2(cy - s.lat, (cx - s.lon) * k) + Math.PI / 2 + 0.35;
  const dx = Math.cos(ang), dy = Math.sin(ang), len = 0.0012 + 0.0025 * strength;
  for (let i = 0; i < 90; i++) {
    const a = ((i * 0.6180339) % 1) - 0.5, b = ((i * 0.7548776) % 1) - 0.5;
    const along = (((t * (8 + 30 * strength) + i * 0.37) % 1) - 0.5) * 2 * span;
    const x = cx + (a * 2 * span * -dy + along * dx) / k, y = cy + a * 2 * span * dx + along * dy + b * 0.002;
    out.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[x, y], [x + (dx * len) / k, y + dy * len]] } });
  }
  return fc(out);
}
// how windy the town is now, 0 to 1 (for the streaks and the sky; the numbers come from the run)
function windiness(s, t) {
  const sc = P3.scene;
  if (!s) return 0;
  if (sc.picked.length) { const g = bldAt(sc.picked[0], t).gust || 0; return Math.max(0, Math.min(1, (g - 35) / 95)); }
  const d = milesBetween([s.lon, s.lat], sc.center);
  if (sc.kind === "tornado") { const half = ((s.width || 300) / 1760) / 2; return d < half * 4 ? Math.max(0, 1 - d / (half * 4)) : 0; }
  const reach = Math.max(s.r39 || 0, (s.r74 || 0) * 1.8, 1), eye = s.eye || 10;
  if (d < eye * 0.6) return 0.25;  // calm in the eye
  return Math.max(0, Math.min(1, d < eye * 1.4 ? 1 : 1 - (d - eye * 1.4) / Math.max(1, reach - eye * 1.4)));
}

// ---------------------------------------------------------------- the map
async function open3dPlay() {
  const sc = sim.test === "one" ? sceneFromPicks() : sim.result ? sceneFromRun() : null;
  if (!sc || !(sc.kind === "hurricane" || sc.kind === "tornado")) {
    sim.error = "Watch in 3D is for hurricanes and tornadoes. Run one first, or pick a building.";
    render();
    return;
  }
  stopPlay && simPlay && stopPlay(false);
  stopPinPlay && stopPinPlay();
  P3.scene = sc;
  P3.end = sc.end;
  P3.t = 0;
  P3.lastB = null;
  P3.wet = null; P3.ponds = null;
  P3.closest = sc.track.reduce((a, q) => (milesBetween([q.lon, q.lat], sc.center) < milesBetween([a.lon, a.lat], sc.center) ? q : a), sc.track[0] || { t: 0, lon: 0, lat: 0 }).t;
  v3.open = true;
  v3.mode = "play";
  if (!$("p3-rain")) { const d = document.createElement("div"); d.id = "p3-rain"; d.className = "p3-rain"; box3d.insertBefore(d, $("sim3d-card")); }
  $("p3-rain").hidden = false;
  $("p3-rain").style.opacity = 0;
  box3d.hidden = false;
  document.body.classList.add("sim3d-open");
  $("sim3d-card").innerHTML = `<p class="simsum">Loading the 3D map…</p><button type="button" class="tool" id="sim3d-close">Back to map</button>`;
  $("sim3d-close").addEventListener("click", close3dPlay);
  try { await loadMapLibre(); } catch (e) {
    $("sim3d-card").innerHTML = `<p class="simerr">${esc(e.message)}</p><button type="button" class="tool" id="sim3d-close">Back to map</button>`;
    $("sim3d-close").addEventListener("click", close3dPlay);
    return;
  }
  if (box3d.hidden) return;
  // with picked buildings, their neighbors stand around them (grey, not tested)
  if (sc.picked.length) {
    const [cx, cy] = sc.center, d = 0.004;
    try {
      const r = await fetch(`/api/sim/points?w=${cx - d}&s=${cy - d}&e=${cx + d}&n=${cy + d}`);
      const j = await r.json();
      for (const [x, y, , st] of j.points || []) if (!sc.blds.some((b) => Math.abs(b.lon - x) < 2e-5 && Math.abs(b.lat - y) < 2e-5)) sc.blds.push({ lon: x, lat: y, hft: Math.max(1, st || 1) * STORY_M / FT, ctx: true });
    } catch { /* the picked buildings alone are enough */ }
    if (box3d.hidden) return;
  }
  if (v3.map) { v3.map.remove(); v3.map = null; }
  const m = new maplibregl.Map({
    container: "sim3d-map", pitch: 50, bearing: 0, maxPitch: 80, attributionControl: { compact: true }, center: sc.center, zoom: 9,
    style: {
      version: 8,
      sources: { photo: { type: "raster", tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"], tileSize: 256, maxzoom: 19, attribution: "Esri World Imagery" } },
      layers: [{ id: "photo", type: "raster", source: "photo" }],
    },
  });
  v3.map = m;
  m.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
  // you can look around while it plays; the camera stops steering once you do
  const userMoved = (e) => { if (e.originalEvent) P3.free = true; };
  m.on("movestart", userMoved);
  m.on("load", () => {
    const feats = sc.blds.map((b, i) => ({ type: "Feature", id: i, properties: { hft: b.hft, mine: b.mine ? 1 : 0 }, geometry: { type: "Polygon", coordinates: blockAround(b.lon, b.lat, b.mine ? 14 : HOUSE_M) } }));
    // water only around the buildings it reaches
    const wet = (b) => (b.steps ? b.steps.some((q) => q.water_ft > 0) : b.water > 0);
    const waterF = sc.blds.map((b, i) => (b.ctx || !wet(b) ? null : { type: "Feature", id: i, properties: {}, geometry: { type: "Polygon", coordinates: blockAround(b.lon, b.lat, (b.mine ? 14 : HOUSE_M) + 4) } })).filter(Boolean);
    m.addSource("trail", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: sc.track.map((q) => [q.lon, q.lat]) } } });
    m.addLayer({ id: "trail", type: "line", source: "trail", paint: { "line-color": "#ffffff", "line-width": 2, "line-dasharray": [3, 3], "line-opacity": 0.8 } });
    m.addSource("storm-flat", { type: "geojson", data: fc([]) });
    m.addLayer({ id: "storm-flat", type: "fill", source: "storm-flat", paint: { "fill-color": ["get", "c"], "fill-opacity": 0.16 } });
    m.addSource("bwater", { type: "geojson", data: fc(waterF) });
    m.addLayer({ id: "bwater", type: "fill-extrusion", source: "bwater", paint: { "fill-extrusion-color": ["case", [">", ["coalesce", ["feature-state", "w"], 0], 0.05], "#1f6fbf", "rgba(31,111,191,0)"], "fill-extrusion-opacity": 0.6, "fill-extrusion-height": ["*", FT, ["coalesce", ["feature-state", "w"], 0]] } });
    m.addSource("bldg", { type: "geojson", data: fc(feats) });
    m.addLayer({ id: "bldg", type: "fill-extrusion", source: "bldg", paint: {
      "fill-extrusion-color": ["to-color", ["coalesce", ["feature-state", "col"], "#f1f1f1"]],
      // badly damaged buildings settle lower, as if roofs and walls came down
      "fill-extrusion-height": ["*", FT, ["get", "hft"], ["-", 1, ["*", 0.55, ["coalesce", ["feature-state", "bad"], 0]]]],
      "fill-extrusion-opacity": 0.95,
    } });
    m.addSource("wind", { type: "geojson", data: fc([]) });
    m.addLayer({ id: "wind", type: "line", source: "wind", paint: { "line-color": "#ffffff", "line-width": 2, "line-opacity": 0.55 } });
    m.addSource("storm-tall", { type: "geojson", data: fc([]) });
    m.addLayer({ id: "storm-tall", type: "fill-extrusion", source: "storm-tall", paint: { "fill-extrusion-color": ["get", "c"], "fill-extrusion-base": ["get", "base"], "fill-extrusion-height": ["get", "top"], "fill-extrusion-opacity": sc.kind === "tornado" ? 0.75 : 0.42 } });
    // a tall marker over your buildings, so you can see where they are while the storm is far off
    m.addSource("beacon", { type: "geojson", data: fc([poly([circ(sc.center[0], sc.center[1], 1800, 32)], {})]) });
    m.addLayer({ id: "beacon", type: "fill-extrusion", source: "beacon", paint: { "fill-extrusion-color": "#ffd166", "fill-extrusion-height": 30000, "fill-extrusion-opacity": 0.85 } });
    P3.free = false;
    // the whole path first, then play
    const all = sc.track.map((q) => [q.lon, q.lat]).concat([sc.center]);
    const bx = all.reduce((b, p) => [Math.min(b[0], p[0]), Math.min(b[1], p[1]), Math.max(b[2], p[0]), Math.max(b[3], p[1])], [180, 90, -180, -90]);
    const phoneView = window.matchMedia("(max-width: 860px)").matches;
    m.setPadding(phoneView ? { top: 20, bottom: 230, left: 0, right: 0 } : { top: 20, bottom: 20, left: 0, right: 390 });
    m.fitBounds([[bx[0], bx[1]], [bx[2], bx[3]]], { padding: 40, pitch: 45, duration: 0 });
    P3.wide = { center: m.getCenter().toArray(), zoom: m.getZoom() };
    // the storm's water needs the ground's heights (about 15 s the first time): wait for them,
    // up to 25 s, so the replay doesn't reach the surge before the water can show
    const water = loadWater(sc);
    frame(0);
    m.once("idle", async () => {
      if (P3.needsWater) {
        const el = $("p3-when");
        if (el) el.textContent = "Getting ground heights for the water…";
        await Promise.race([water, new Promise((ok) => setTimeout(ok, 25000))]);
      }
      if (!box3d.hidden && v3.mode === "play" && P3.scene === sc && !P3.playing) start3d();
    });
  });
  card3d();
}
// the storm's water over the real ground (USGS lidar): every spot lower than the water level at
// that moment, where the level is the middle of ground + water at the wet buildings. Rain water
// stands in each rain-flooded building's own low ground: every spot within a quarter mile of it
// lower than its water, the same fill the server uses for its number
const POND_M = 400;
async function loadWater(sc) {
  const surgeWet = (b) => (b.steps ? b.steps.some((q) => (q.surge_ft ?? q.water_ft) > 0) : b.water > 0 && !b.rainWater);
  const rainWet = (b) => (b.steps ? b.steps.some((q) => (q.water_ft || 0) > (q.surge_ft ?? q.water_ft ?? 0)) : b.water > 0 && b.rainWater);
  const wetB = sc.blds.filter((b) => !b.ctx && surgeWet(b));
  const pondB = sc.blds.filter((b) => !b.ctx && rainWet(b));
  P3.needsWater = wetB.length + pondB.length > 0;
  if (!P3.needsWater) return;
  const [cx, cy] = sc.center, d = 0.006, k = Math.cos((cy * Math.PI) / 180);
  const box = [[[cx - d / k, cy - d], [cx + d / k, cy - d], [cx + d / k, cy + d], [cx - d / k, cy + d], [cx - d / k, cy - d]]];
  let dem;
  try {
    const r = await fetch("/api/sim/terrain", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ squares: [{ polygons: box }] }) });
    if (!r.ok) return;
    dem = await r.json();
  } catch { return; }
  const m = v3.map;
  if (!m || P3.scene !== sc || !m.getLayer("bldg")) return;
  v3.dem = dem;
  for (const b of wetB.concat(pondB)) b.g = groundAt(b.lon, b.lat);
  P3.wet = wetB.filter((b) => b.g != null);
  P3.ponds = pondB.filter((b) => b.g != null);
  const [w, s_, e, n] = dem.bbox;
  v3.canvas = document.createElement("canvas");
  v3.canvas.width = dem.w; v3.canvas.height = dem.h;
  v3.level = 0;
  m.addSource("water", { type: "canvas", canvas: v3.canvas, coordinates: [[w, n], [e, n], [e, s_], [w, s_]], animate: false });
  m.addLayer({ id: "water", type: "raster", source: "water", paint: { "raster-opacity": 1, "raster-resampling": "linear" } }, "bwater");
  P3.lastLevel = null; P3.lastKey = null;
  frame(P3.t);
}
function waterLevel(t) {
  if (!P3.wet || !P3.wet.length) return 0;
  const lv = P3.wet.map((b) => { const w = bldAt(b, t).surge; return w > 0 ? b.g + w : -1e9; }).filter((x) => x > -1e8).sort((a, b) => a - b);
  return lv.length >= Math.max(1, P3.wet.length * 0.1) ? lv[Math.floor(lv.length / 2)] : 0;
}
// rain water at a building at time t (ft above its ground): the part of its water the surge doesn't explain
function pondAt(b, t) {
  const v = bldAt(b, t);
  return v.water > (v.surge || 0) + 0.05 ? v.water : 0;
}
// the water picture: the sea's level everywhere, raised to each rain pond's level near its building
function drawPlayWater(sea, ponds) {
  const d = v3.dem, c = v3.canvas, ctx = c.getContext("2d");
  const lv = new Float32Array(d.w * d.h).fill(sea * 10);
  if (ponds.length) {
    const [w, s, e, n] = d.bbox, cell = d.cell_m || 20, r = Math.max(1, Math.round(POND_M / cell));
    for (const [b, ft] of ponds) {
      const top = (b.g + ft) * 10;
      const i0 = Math.round(((n - b.lat) / (n - s)) * (d.h - 1)), j0 = Math.round(((b.lon - w) / (e - w)) * (d.w - 1));
      for (let i = Math.max(0, i0 - r); i <= Math.min(d.h - 1, i0 + r); i++) {
        for (let j = Math.max(0, j0 - r); j <= Math.min(d.w - 1, j0 + r); j++) {
          const kk = i * d.w + j;
          if ((i - i0) ** 2 + (j - j0) ** 2 <= r * r && top > lv[kk]) lv[kk] = top;
        }
      }
    }
  }
  const img = ctx.createImageData(d.w, d.h);
  for (let k = 0; k < d.dft.length; k++) {
    const g = d.dft[k];
    if (g == null || g >= lv[k]) continue;
    const depth = (lv[k] - g) / 10; // ft
    const a = Math.min(0.85, 0.35 + depth / 25);
    img.data[4 * k] = 31; img.data[4 * k + 1] = 111 + Math.max(0, 60 - depth * 6); img.data[4 * k + 2] = 191; img.data[4 * k + 3] = Math.round(a * 255);
  }
  ctx.putImageData(img, 0, 0);
  // upload the picture once per change, not every frame
  const src = v3.map && v3.map.getSource("water");
  if (src) { src.play(); clearTimeout(v3.pauseT); v3.pauseT = setTimeout(() => src.pause(), 400); }  // pausing on the next render can come before the picture is uploaded
}
function close3dPlay() {
  stop3d();
  v3.mode = null;
  set3d(false);
}
function stop3d() {
  if (P3.raf) cancelAnimationFrame(P3.raf);
  P3.raf = 0; P3.playing = false;
}
function start3d() {
  stop3d();
  if (P3.t >= P3.end) { P3.t = 0; P3.free = false; }
  P3.playing = true;
  let t0 = 0, from = P3.t;
  const step = (now) => {
    if (!P3.playing || !v3.map) return;
    if (!t0) t0 = now;
    P3.t = Math.min(P3.end, from + ((now - t0) / 1000 / P3_SECS) * P3.end);
    frame(P3.t);
    if (P3.t < P3.end) P3.raf = requestAnimationFrame(step);
    else { P3.playing = false; P3.raf = 0; card3d(); }
  };
  P3.raf = requestAnimationFrame(step);
  card3d();
}
// one moment: the storm, the buildings, the water, the camera, the card
function frame(t) {
  const m = v3.map, sc = P3.scene;
  if (!m || !m.getSource("bldg")) return;
  const s = stormAt(t), wind = windiness(s, t);
  const rain = $("p3-rain");
  if (rain) { rain.style.opacity = Math.max(0, ((wind - 0.3) / 0.7) * 0.7).toFixed(2); rain.style.setProperty("--fall", `${(0.9 - 0.6 * wind).toFixed(2)}s`); }
  const sf = stormFeatures(s, t);
  m.getSource("storm-flat").setData(sf.flat);
  m.getSource("storm-tall").setData(sf.tall);
  m.getSource("wind").setData(windFeatures(s, t, wind));
  let dmg = 0, bad = 0;
  // the buildings change slowly next to the storm: repaint them a few hundred times a replay, not every frame
  const paint = P3.lastB == null || Math.abs(t - P3.lastB) >= P3.end / 400 || t >= P3.end || t === 0;
  if (paint) P3.lastB = t;
  sc.blds.forEach((b, i) => {
    if (b.ctx) return;
    const v = bldAt(b, t);
    dmg += v.dmg; bad += v.bad;
    if (!paint) return;
    m.setFeatureState({ source: "bldg", id: i }, { col: v.dmg < 0.005 ? "#f1f1f1" : chanceColor(v.dmg), bad: v.bad });
    if (v.water || b.wasWet) { m.setFeatureState({ source: "bwater", id: i }, { w: v.water }); b.wasWet = v.water > 0; }
  });
  if ((P3.wet || P3.ponds) && v3.canvas && m.getSource("water")) {
    const lv = Math.round(waterLevel(t) * 5) / 5;
    const ponds = (P3.ponds || []).map((b) => [b, Math.round(pondAt(b, t) * 5) / 5]).filter(([, ft]) => ft > 0);
    const key = lv + "|" + ponds.map(([, ft]) => ft).join(",");
    const nowMs = performance.now();
    // many buildings' ponds rise at different moments in a big run: redraw at most 5 times a second
    if (key !== P3.lastKey && (nowMs - (P3.lastDraw || 0) > 200 || t >= P3.end || !P3.playing)) {
      P3.lastKey = key; P3.lastDraw = nowMs; P3.lastLevel = lv; v3.level = lv;
      drawPlayWater(lv, ponds);
    }
  }
  P3.now = { s, wind, dmg, bad, t, level: P3.wet && P3.wet.length ? P3.lastLevel : null };
  // the camera: wide while the storm is coming, down among the buildings as it hits, a slow turn after
  if (!P3.free) {
    const d = s ? milesBetween([s.lon, s.lat], sc.center) : 0;
    // in close once the storm's damaging winds are about to arrive
    const near = sc.kind === "tornado" ? ((s && s.width) || 300) / 1760 * 3 + 1.5 : Math.max(((s && s.eye) || 10) * 2.2, Math.min((s && s.r74) || 30, 45));
    const f = Math.max(0, Math.min(1, (near * 1.3 - d) / (near * 0.8)));
    // once the storm is at its closest, the camera stays with the buildings
    const k = t >= P3.closest || t >= P3.end ? 1 : f;
    const ease = k * k * (3 - 2 * k);
    const close = { center: sc.center, zoom: sc.kind === "tornado" ? 16 : sc.picked.length ? 17.2 : 15.6 };
    const c = [P3.wide.center[0] + (close.center[0] - P3.wide.center[0]) * ease, P3.wide.center[1] + (close.center[1] - P3.wide.center[1]) * ease];
    m.setLayoutProperty("beacon", "visibility", ease > 0.5 ? "none" : "visible");
    m.jumpTo({ center: c, zoom: P3.wide.zoom + (close.zoom - P3.wide.zoom) * ease, pitch: 45 + 17 * ease, bearing: -20 * ease + (ease > 0.95 ? (t / P3.end) * 40 : 0) });
  }
  card3dNow();
}
function card3d() {
  const sc = P3.scene;
  const el = $("sim3d-card");
  if (!sc) return;
  const name = SIM_KIND[sc.kind] ? SIM_KIND[sc.kind].name.toLowerCase() : "storm";
  el.innerHTML = `<div class="ghead"><b>Watch it happen in 3D</b><button type="button" class="tool" id="sim3d-close">Back to map</button></div>
    <p class="hint p3-intro">Your ${esc(name)} over ${esc(sc.label)}. Each block is a building, as tall as its floors; it turns to its color as damage comes, and sinks lower when the damage is bad.</p>
    <p class="simpin-when" id="p3-when"></p>
    <div id="p3-now"></div>
    <input type="range" id="p3-t" min="0" max="1000" step="1" value="${Math.round((P3.t / P3.end) * 1000)}" aria-label="Moment, from before to after">
    <div class="simrow"><button type="button" class="tool" id="p3-play">${P3.playing ? "■ Pause" : P3.t >= P3.end ? "▶ Watch again" : P3.t > 0 ? "▶ Keep going" : "▶ Play"}</button>
      <button type="button" class="tool" id="p3-cam">${P3.free ? "Follow the storm again" : "Drag the map to look around"}</button></div>
    <div class="simkey p3-key"><span><i style="background:#f1f1f1"></i>no damage yet</span><span><i style="background:${chanceColor(0.3)}"></i>30%</span><span><i style="background:${chanceColor(0.7)}"></i>70%+ chance of damage</span><span><i style="background:#1f6fbf"></i>water</span></div>
    <details class="sqblock"><summary>How this works</summary>
      <p class="gnote">The storm's size and path are the same ones the 2D replay uses. ${sc.picked.length ? "Your picked buildings' damage and water follow their own moment-by-moment numbers; the grey blocks around them are neighbors, not tested." : "Each building's damage arrives at the moment its wind or water was strongest, and its water rises and falls around that moment."} The wind streaks and cloud bands are drawn to show direction and strength, not measured. "Water" is the storm surge's level in feet above average sea level, filled over USGS lidar ground heights: every spot lower than it is under water. Rain water is drawn the way it is counted: around a building the rain floods, every spot within a quarter mile lower than its water is under water.</p>
      <p class="gnote">Each building is a block about a house wide (the national structure inventory has points, not outlines). Drag with two fingers or right-click to tilt and turn.</p></details>`;
  $("sim3d-close").addEventListener("click", close3dPlay);
  $("p3-play").addEventListener("click", () => { if (P3.playing) { stop3d(); card3d(); } else start3d(); });
  $("p3-cam").addEventListener("click", () => { if (P3.free) { P3.free = false; frame(P3.t); card3d(); } });
  const sl = $("p3-t");
  sl.addEventListener("input", () => { stop3d(); P3.t = (+sl.value / 1000) * P3.end; frame(P3.t); const b = $("p3-play"); if (b) b.textContent = "▶ Keep going"; });
  card3dNow();
}
function card3dNow() {
  const sc = P3.scene, n = P3.now, w = $("p3-when"), el = $("p3-now");
  if (!sc || !w || !el || !n) return;
  w.textContent = timeWords(sc.kind, n.t, P3.end);
  const sl = $("p3-t");
  if (sl && P3.playing) sl.value = Math.round((n.t / P3.end) * 1000);
  const s = n.s, d = s ? milesBetween([s.lon, s.lat], sc.center) : null;
  const tile = (k, v) => `<div class="pt"><span>${k}</span><b>${v}</b></div>`;
  const tiles = [];
  if (n.level) tiles.push(tile("Water", `${n.level} ft`));
  if (s && s.mph) tiles.push(tile(sc.kind === "hurricane" ? "Storm" : "Tornado", `${Math.round(s.mph)} mph`));
  if (d != null) tiles.push(tile(sc.kind === "hurricane" ? "Eye" : "Funnel", `${d < 1 ? d.toFixed(1) : Math.round(d)} mi away`));
  const mine = sc.blds.filter((b) => !b.ctx);
  if (sc.picked.length) {
    const rows = sc.picked.map((b) => { const v = bldAt(b, n.t); return `<div class="trow"><span>${sc.picked.length > 1 ? `Building ${b.n}` : "Damage so far"}</span><span class="tbar"><i style="width:${Math.max(2, Math.round(v.dmg * 100))}%;background:${chanceColor(v.dmg)}"></i></span><b>${pctOf(v.dmg)}</b></div>`; }).join("");
    const v0 = bldAt(sc.picked[0], n.t);
    tiles.push(tile("Gusts", `${v0.gust ?? 0} mph`));
    if (v0.rain != null) tiles.push(tile("Rain so far", `${v0.rain} in`));
    if (v0.water > (v0.surge || 0)) tiles.push(tile("Rain water", `${v0.water} ft`));
    el.innerHTML = `<div class="pts">${tiles.join("")}</div>${rows}`;
  } else {
    el.innerHTML = `<div class="pts">${tiles.join("")}</div>
      <p class="simsum">About <b>${Math.round(n.dmg).toLocaleString()}</b> of ${mine.length.toLocaleString()} buildings damaged so far${n.bad >= 0.5 ? `, ${Math.round(n.bad).toLocaleString()} badly` : ""}.</p>`;
  }
  const cam = $("p3-cam");
  if (cam) cam.textContent = P3.free ? "Follow the storm again" : "Drag the map to look around";
}
// open the plain 3D view again closes this one
const _set3d = set3d;
set3d = function (on) {  // eslint-disable-line no-func-assign
  stop3d();
  if ($("p3-rain")) $("p3-rain").hidden = true;
  v3.mode = null;
  return _set3d(on);
};
