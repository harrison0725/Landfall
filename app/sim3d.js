// The 3D view of the picked squares: buildings as blocks as tall as their floors, on the
// satellite photo, and water rising over the real ground (USGS lidar) to a level the user
// sets, so you can watch which houses go under. A "bathtub" fill: water reaches every spot
// lower than the level, levees and all. Uses sim.js's picked squares and results.
"use strict";

const ML_VER = "4.7.1";
const FT = 0.3048;
const STORY_M = 3.3;
const HOUSE_M = 11;  // a building's block, about a house's width (the inventory has points, not outlines)
const DEPTH_BANDS = [[6, "#e63946", "over 6 ft of water"], [2, "#f4a261", "2 to 6 ft"], [0.01, "#ffd166", "under 2 ft (water around it)"], [-1e9, "#f1f1f1", "dry"]];
const v3 = { open: false, map: null, dem: null, level: 0, playing: null, buildings: [], stormLevel: null, canvas: null };

const HELENE_FT = 10.9;  // Helene's peak at the Cedar Key tide gauge, ft above sea level
const box3d = document.createElement("section");
box3d.className = "sim3d";
box3d.hidden = true;
box3d.setAttribute("aria-label", "3D view with rising water");
box3d.innerHTML = `<div id="sim3d-map"></div><div class="sim3d-card" id="sim3d-card"></div>`;
document.querySelector(".map-wrap").appendChild(box3d);

function loadMapLibre() {
  if (window.maplibregl) return Promise.resolve();
  return new Promise((ok, bad) => {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = `https://unpkg.com/maplibre-gl@${ML_VER}/dist/maplibre-gl.css`;
    document.head.appendChild(css);
    const js = document.createElement("script");
    js.src = `https://unpkg.com/maplibre-gl@${ML_VER}/dist/maplibre-gl.js`;
    js.onload = () => ok();
    js.onerror = () => bad(new Error("couldn't load the 3D map library"));
    document.head.appendChild(js);
  });
}
// ground height (ft) under a building: the highest of the grid cells around it, so a house on
// the shore isn't read as standing in the water next to it
function groundAt(lon, lat) {
  const d = v3.dem;
  const [w, s, e, n] = d.bbox;
  const i0 = Math.round(((n - lat) / (n - s)) * (d.h - 1)), j0 = Math.round(((lon - w) / (e - w)) * (d.w - 1));
  let best = null;
  for (let i = i0 - 1; i <= i0 + 1; i++) for (let j = j0 - 1; j <= j0 + 1; j++) {
    if (i < 0 || j < 0 || i >= d.h || j >= d.w) continue;
    const v = d.dft[i * d.w + j];
    if (v != null && (best == null || v > best)) best = v;
  }
  return best == null ? null : best / 10;
}
function blockAround(lon, lat, size = HOUSE_M) {
  const dLat = size / 2 / 111320, dLon = dLat / Math.cos((lat * Math.PI) / 180);
  return [[[lon - dLon, lat - dLat], [lon + dLon, lat - dLat], [lon + dLon, lat + dLat], [lon - dLon, lat + dLat], [lon - dLon, lat - dLat]]];
}
function drawWater() {
  const d = v3.dem, c = v3.canvas, ctx = c.getContext("2d");
  const img = ctx.createImageData(d.w, d.h);
  const lv = v3.level * 10;
  for (let k = 0; k < d.dft.length; k++) {
    const g = d.dft[k];
    if (g == null || g >= lv) continue;
    const depth = (lv - g) / 10;  // ft
    const a = Math.min(0.85, 0.35 + depth / 25);
    img.data[4 * k] = 31; img.data[4 * k + 1] = 111 + Math.max(0, 60 - depth * 6); img.data[4 * k + 2] = 191; img.data[4 * k + 3] = Math.round(a * 255);
  }
  ctx.putImageData(img, 0, 0);
  // the water picture only changes with the level, so the map uploads it once per change
  // instead of every frame (keeps phones cool and the map from redrawing nonstop)
  const src = v3.map && v3.map.getSource("water");
  if (src) { src.play(); clearTimeout(v3.pauseT); v3.pauseT = setTimeout(() => src.pause(), 400); }  // pausing on the next render can come before the picture is uploaded
}
function setLevel(ft) {
  v3.level = Math.round(ft * 10) / 10;
  if (!v3.map || !v3.map.getLayer("water-in")) return;
  drawWater();
  const lv = v3.level;
  const depth = ["-", lv, ["get", "g"]];
  v3.map.setPaintProperty("water-in", "fill-extrusion-height", ["*", FT, ["max", 0, ["min", ["get", "hft"], depth]]]);
  v3.map.setPaintProperty("bldg", "fill-extrusion-color", ["case", ...DEPTH_BANDS.slice(0, -1).flatMap(([lo, col]) => [[">=", depth, lo], col]), DEPTH_BANDS[DEPTH_BANDS.length - 1][1]]);
  card();
}
function counts() {
  const out = DEPTH_BANDS.map(() => 0);
  for (const b of v3.buildings) {
    const dep = b.g == null ? -1e9 : v3.level - b.g;
    out[DEPTH_BANDS.findIndex(([lo]) => dep >= lo)]++;
  }
  return out;
}
function card() {
  const el = $("sim3d-card");
  const c = counts();
  const n = v3.buildings.length;
  const wet = n - c[c.length - 1];
  const noGround = v3.buildings.filter((b) => b.g == null).length;
  el.innerHTML = `<div class="ghead"><b>3D view: rising water</b><button type="button" class="tool" id="sim3d-close">Back to map</button></div>
    <label class="simslider"><span>Water level</span><input type="range" id="sim3d-level" min="0" max="25" step="0.5" value="${v3.level}"><b>${v3.level} ft above sea level</b></label>
    <div class="simrow"><button type="button" class="tool" id="sim3d-play">${v3.playing ? "■ Stop" : "▶ Let it rise"}</button>
      ${v3.stormLevel != null ? `<button type="button" class="tool" id="sim3d-storm">Your ${esc(SIM_KIND[sim.result.kind].name.toLowerCase())}'s water: ${v3.stormLevel} ft</button>` : ""}
      <button type="button" class="tool" id="sim3d-helene">Helene at Cedar Key: 10.9 ft</button></div>
    <p class="simsum">At ${v3.level} ft, <b>${wet.toLocaleString()}</b> of ${n.toLocaleString()} buildings have water around them${c[0] + c[1] ? `, and ${(c[0] + c[1]).toLocaleString()} have 2 ft or more, enough to be above most first floors built on the ground` : ""}.</p>
    <div class="simkey">${DEPTH_BANDS.map(([, col, t], k) => `<span><i style="background:${col}"></i>${t} · ${c[k].toLocaleString()}</span>`).join("")}</div>
    <details class="sqblock"><summary>How this works</summary>
      <p class="gnote">Water fills every spot lower than the level you set, on USGS lidar ground heights (about ${v3.dem.cell_m} m cells). It's a simple fill: it doesn't know about levees, pumps, waves or how long the water stays. "Sea level" is NAVD88, about average sea level; high tide is about 1 to 2 ft above it on the Gulf coast.</p>
      <p class="gnote">Each building is a block about a house wide, as tall as its floors in the national structure inventory; the inventory has points, not outlines. Depth is at the ground, not above the floor: raised houses can stay dry inside.${noGround ? ` ${noGround} buildings have no ground height and count as dry.` : ""}</p>
      <p class="gnote">Drag with two fingers or right-click to tilt and turn the view.</p></details>`;
  $("sim3d-close").addEventListener("click", () => set3d(false));
  const sl = $("sim3d-level");
  sl.addEventListener("input", () => { stopRise(); setLevel(+sl.value); });
  $("sim3d-play").addEventListener("click", () => (v3.playing ? stopRise() : rise()));
  if ($("sim3d-storm")) $("sim3d-storm").addEventListener("click", () => { stopRise(); rise(v3.stormLevel); });
  $("sim3d-helene").addEventListener("click", () => { stopRise(); rise(HELENE_FT); });
}
function stopRise() {
  if (v3.playing) { clearInterval(v3.playing); v3.playing = null; card(); }
}
function rise(to = 20) {
  stopRise();
  let ft = 0;
  setLevel(0);
  v3.playing = setInterval(() => {
    ft = Math.min(to, ft + Math.max(0.1, to / 80));
    setLevel(ft);
    if (ft >= to) stopRise();
  }, 80);
  card();
}
// the water a disaster run gave the buildings, as a level: the middle of ground + depth at the wet ones
function stormLevel() {
  const r = sim.result;
  if (!r || !(r.kind === "flood" || r.kind === "hurricane")) return null;
  const lv = r.points.filter((p) => p.hit && p.hit.water_ft > 0).map((p) => (groundAt(p.lon, p.lat) ?? NaN) + p.hit.water_ft).filter(Number.isFinite).sort((a, b) => a - b);
  return lv.length ? Math.round(lv[Math.floor(lv.length / 2)] * 2) / 2 : null;
}
async function open3d() {
  const all = sim.squares.filter((s) => s.points && s.points.length);
  if (!all.length) { sim.error = "Pick a square with buildings first."; render(); return; }
  // squares spread across a storm's range can be miles apart: show the town with the most
  // buildings and the squares within a few miles of it, so the ground stays sharp
  const mid = (s) => { const r = s.polygons.flat(); return [r.reduce((t, q) => t + q[1], 0) / r.length, r.reduce((t, q) => t + q[0], 0) / r.length]; };
  const main = all.reduce((a, b) => (b.points.length > a.points.length ? b : a));
  const sqs = all.filter((s) => map.distance(mid(s), mid(main)) <= 4 * 1609);
  box3d.hidden = false;
  document.body.classList.add("sim3d-open");
  $("sim3d-card").innerHTML = `<p class="simsum">Getting ground heights from USGS lidar… about 15 seconds.</p><button type="button" class="tool" id="sim3d-close">Back to map</button>`;
  $("sim3d-close").addEventListener("click", () => set3d(false));
  try {
    const [, dem] = await Promise.all([loadMapLibre(), fetch("/api/sim/terrain", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ squares: sqs.map((s) => ({ polygons: s.polygons })) }) })
      .then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || "couldn't get ground heights"); return d; })]);
    if (box3d.hidden) return;
    v3.dem = dem;
  } catch (e) {
    $("sim3d-card").innerHTML = `<p class="simerr">${esc(e.message)}</p><button type="button" class="tool" id="sim3d-close">Back to map</button>`;
    $("sim3d-close").addEventListener("click", () => set3d(false));
    return;
  }
  v3.buildings = [];
  for (const sq of sqs) for (const [x, y, , st] of sq.points) if (!sq.skip.has(`${x},${y}`)) v3.buildings.push({ lon: x, lat: y, g: groundAt(x, y), hft: Math.max(1, st || 1) * STORY_M / FT });
  v3.stormLevel = stormLevel();
  const [w, s, e, n] = v3.dem.bbox;
  v3.canvas = document.createElement("canvas");
  v3.canvas.width = v3.dem.w; v3.canvas.height = v3.dem.h;
  const feats = v3.buildings.map((b) => ({ type: "Feature", properties: { g: b.g ?? 9999, hft: b.hft }, geometry: { type: "Polygon", coordinates: blockAround(b.lon, b.lat) } }));
  // the water inside each block is drawn as a slightly wider block, so it shows through the walls
  const water = v3.buildings.map((b) => ({ type: "Feature", properties: { g: b.g ?? 9999, hft: b.hft }, geometry: { type: "Polygon", coordinates: blockAround(b.lon, b.lat, HOUSE_M + 1.5) } }));
  if (v3.map) { v3.map.remove(); v3.map = null; }
  v3.risen = false;
  const m = new maplibregl.Map({
    container: "sim3d-map", pitch: 60, bearing: -20, maxPitch: 80, attributionControl: { compact: true },
    style: {
      version: 8,
      sources: { photo: { type: "raster", tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"], tileSize: 256, maxzoom: 19, attribution: "Esri World Imagery" } },
      layers: [{ id: "photo", type: "raster", source: "photo" }],
    },
    bounds: [[w, s], [e, n]], fitBoundsOptions: { padding: 40 },
  });
  v3.map = m;
  m.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
  m.on("load", () => {
    m.addSource("water", { type: "canvas", canvas: v3.canvas, coordinates: [[w, n], [e, n], [e, s], [w, s]], animate: false });
    m.addLayer({ id: "water", type: "raster", source: "water", paint: { "raster-opacity": 1, "raster-resampling": "linear" } });
    m.addSource("bldg", { type: "geojson", data: { type: "FeatureCollection", features: feats } });
    m.addSource("bldg-water", { type: "geojson", data: { type: "FeatureCollection", features: water } });
    m.addLayer({ id: "bldg", type: "fill-extrusion", source: "bldg", paint: { "fill-extrusion-color": "#f1f1f1", "fill-extrusion-height": ["*", FT, ["get", "hft"]], "fill-extrusion-opacity": 0.95 } });
    m.addLayer({ id: "water-in", type: "fill-extrusion", source: "bldg-water", paint: { "fill-extrusion-color": "#1f6fbf", "fill-extrusion-height": 0, "fill-extrusion-opacity": 0.55 } });
    setLevel(v3.level || 0);
    // the blocks tell the story best seen from a low angle, zoomed to the buildings
    const bx = v3.buildings.reduce((b, p) => [Math.min(b[0], p.lon), Math.min(b[1], p.lat), Math.max(b[2], p.lon), Math.max(b[3], p.lat)], [180, 90, -180, -90]);
    const phoneView = window.matchMedia("(max-width: 860px)").matches;
    m.setPadding(phoneView ? { top: 20, bottom: 240, left: 0, right: 0 } : { top: 20, bottom: 20, left: 0, right: 390 });  // keep the town clear of the card
    m.fitBounds([[bx[0], bx[1]], [bx[2], bx[3]]], { padding: 30, pitch: 0, bearing: 0, duration: 0 });
    m.jumpTo({ center: [(bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2], zoom: Math.min(17, m.getZoom() + 0.3), pitch: 60, bearing: -20 });
    // show the flood right away instead of a dry town: rise to the run's water, or Helene's
    if (!v3.risen) { v3.risen = true; m.once("idle", () => rise(v3.stormLevel ?? HELENE_FT)); }
  });
  card();
}
function set3d(on) {
  v3.open = on;
  if (on) { open3d(); return; }
  stopRise();
  box3d.hidden = true;
  document.body.classList.remove("sim3d-open");
  if (v3.map) { v3.map.remove(); v3.map = null; }
}
