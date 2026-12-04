// Watch a real storm: Hurricane Helene at Cedar Key, step by step. The storm's
// track (NHC best track), the water and wind measured at the town's tide gauge
// every 6 minutes, the before and after photos, and the 771 buildings rated after
// the storm, each showing its damage once the water reached its floor.
// Data: /api/sim/helene (landfall/simulate.py, scripts/build_helene_replay.py).
// Lives in the "Make a disaster" panel (sim.js) and uses app.js's map and helpers.
"use strict";

const CEDAR_KEY = [29.137, -83.035];
const hel = { on: false, data: null, h: 0, timer: null, photo: "auto", markers: [], inset: null, error: null };
const helLayer = L.layerGroup();
// overall damage in the survey (0-6), in the words the rest of Landfall uses
const HEL_DAMAGE = [
  [6, "#7a1f3d", "destroyed"], [4, "#e63946", "badly damaged"], [2, "#f4a261", "damaged"], [1, "#f1d36b", "slight damage"], [0, "#ffffff", "no damage"],
];
const helDamage = (ds) => HEL_DAMAGE.find(([lo]) => ds >= lo);
const helCat = (mph) => HU_CATS.find(([lo]) => mph >= lo);

function helTime(h) {
  // replay hours from the start (UTC) to the town's clock (EDT, UTC-4)
  const d = new Date(Date.parse(hel.data.start) + (h - 4) * 3600e3);
  const day = d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" });
  return `${day}, ${time}`;
}
function helAt(arr, h) {
  const k = Math.max(0, Math.min(arr.length - 1, Math.round(h / (hel.data.step_min / 60))));
  for (let d = 0; d < 10; d++) { if (arr[k - d] != null) return arr[k - d]; if (arr[k + d] != null) return arr[k + d]; }
  return null;
}
function helEye(h) {
  const t = hel.data.track;
  if (h <= t[0].h) return t[0];
  for (let i = 1; i < t.length; i++) if (h <= t[i].h) {
    const a = t[i - 1], b = t[i], f = (h - a.h) / (b.h - a.h);
    return { lat: a.lat + f * (b.lat - a.lat), lon: a.lon + f * (b.lon - a.lon), mph: Math.round((a.mph + f * (b.mph - a.mph)) / 5) * 5 };
  }
  return t[t.length - 1];
}
function helMiles(a, b) {
  const k = Math.PI / 180, x = (b.lon - a.lon) * k * Math.cos(((a.lat + b.lat) / 2) * k), y = (b.lat - a.lat) * k;
  return 3959 * Math.hypot(x, y);
}
function helDir(from, to) {
  const ang = (Math.atan2((to.lon - from.lon) * Math.cos((from.lat * Math.PI) / 180), to.lat - from.lat) * 180) / Math.PI;
  return ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"][Math.round(((ang + 360) % 360) / 45) % 8];
}
const helPeakH = () => (Date.parse(hel.data.peak.at.replace(" ", "T")) - Date.parse(hel.data.start)) / 3600e3;
const helGustH = () => (Date.parse(hel.data.strongest_gust.at.replace(" ", "T")) - Date.parse(hel.data.start)) / 3600e3;
// when a building's damage shows: when the water reached its first floor, or for
// buildings the water never reached, at the strongest gust (the survey only says how it ended up)
const helShowAt = (b) => (b.damage < 1 ? Infinity : b.inside_h != null ? b.inside_h : helGustH());

// ---------------------------------------------------------------- the panel
function heleneHtml() {
  const d = hel.data;
  const head = `<div class="ghead"><b>Helene at Cedar Key, step by step</b><button type="button" class="linkish simmini" id="sim-mini" aria-expanded="${!sim.mini}">${sim.mini ? "Show panel" : "Show map"}</button><button type="button" class="close" id="sim-close" aria-label="Close">×</button></div>`;
  const back = `<button type="button" class="linkish" id="hel-back">← Make your own disaster instead</button>`;
  if (!d) return `${head}${back}<p class="${hel.error ? "simerr" : "simsum"}">${hel.error ? esc(hel.error) : "Loading the storm, the tide gauge and the 771 buildings…"}</p>`;
  const dmg = d.buildings.filter((b) => b.damage >= 2).length, bad = d.buildings.filter((b) => b.damage >= 4).length;
  return `${head}${back}
    <p class="hint">Hurricane Helene came ashore 60 miles north of Cedar Key on Sep 26, 2024, but pushed the Gulf into town. Press play to watch it hour by hour. Every dot is a building a survey team rated after the storm.</p>
    <div class="helclock"><b id="hel-time"></b><button type="button" class="tool" id="hel-play">▶ Play</button></div>
    <input type="range" id="hel-h" min="0" max="${d.hours}" step="0.1" value="${hel.h}" aria-label="Time">
    <div class="simrow heljump"><span>Jump to</span><button type="button" class="linkish" data-hj="${(d.landfall.h - 6).toFixed(1)}">Evening</button><button type="button" class="linkish" data-hj="${d.landfall.h}">Landfall</button><button type="button" class="linkish" data-hj="${helPeakH().toFixed(1)}">Highest water</button><button type="button" class="linkish" data-hj="${d.hours}">Morning after</button></div>
    <p class="helsay" id="hel-say" aria-live="polite"></p>
    <div class="tiles three heltiles">
      <div class="tile"><span>The storm</span><b id="hel-storm"></b><small id="hel-storm2"></small></div>
      <div class="tile"><span>Wind in town</span><b id="hel-wind"></b><small id="hel-wind2"></small></div>
      <div class="tile"><span>Water</span><b id="hel-water"></b><small id="hel-water2"></small></div>
    </div>
    <div class="helchart" aria-hidden="true">${helChart()}</div>
    <p class="gnote helaxis"><span>Water at the tide gauge (blue) and the normal tide (dashed), ft above sea level</span></p>
    <div class="helinset" id="hel-inset" aria-label="Map of Helene's track"></div>
    <div class="simkey helkey">
      <span><i class="ring around"></i>water around it</span><span><i class="ring inside"></i>water over its first floor</span>
      ${HEL_DAMAGE.slice(0, 4).reverse().map(([, col, t]) => `<span><i style="background:${col}"></i>${t}</span>`).join("")}
    </div>
    <p class="simsum" id="hel-count"></p>
    <div class="simrow"><span class="gnote">Map photo</span><div class="seg" role="group" aria-label="Map photo">
      <button type="button" data-hp="before" id="hel-p-before">Before</button><button type="button" data-hp="after" id="hel-p-after">After</button></div></div>
    <details class="sqblock"><summary>How this works</summary>
      <p class="gnote">Track and strength: NOAA's National Hurricane Center best track (every 6 hours, filled in between). Water and wind: NOAA tide gauge ${esc(d.station.id)} in Cedar Key, every 6 minutes; "sea level" is NAVD88. The water at each building is the gauge's level, so a building gets water around it once the gauge is higher than its ground, and inside once it's higher than its first floor.</p>
      <p class="gnote">Buildings: ${d.buildings.length} buildings rated after the storm by a survey team (DesignSafe PRJ-6245, checked against StEER): ${dmg} damaged, ${bad} of them badly. The survey says how each building ended up, not when: here the damage shows when the water reached its floor, or at the strongest gust (${esc(helTime(helGustH()))}) for buildings it never reached. ${d.buildings.filter((b) => !b.floor_known).length} buildings have no measured floor height and use their ground. ${d.buildings.filter((b) => b.ground_ft != null && b.ground_ft < d.high_tide_ft).length} stand at the water's edge, below the normal high tide (${d.high_tide_ft.toFixed(1)} ft); they count as wet only once the water tops that.</p>
      <p class="gnote">Photos: before is the newest archive photo from before the storm (Esri World Imagery Wayback); after is NOAA's aerial survey flown after it.</p></details>`;
}
function helChart() {
  const d = hel.data, W = 480, H = 90, n = d.gauge.water_ft.length;
  const vals = d.gauge.water_ft.concat(d.gauge.tide_ft).filter((v) => v != null);
  const lo = Math.floor(Math.min(...vals)) - 0.5, hi = Math.ceil(Math.max(...vals)) + 0.5;
  const x = (k) => ((k / (n - 1)) * W).toFixed(1), y = (v) => (H - ((v - lo) / (hi - lo)) * H).toFixed(1);
  const line = (arr) => arr.map((v, k) => (v == null ? null : `${x(k)},${y(v)}`)).filter(Boolean).join(" ");
  const grid = [0, 5, 10].filter((v) => v > lo && v < hi).map((v) => `<line x1="0" x2="${W}" y1="${y(v)}" y2="${y(v)}" class="g"/><text x="3" y="${+y(v) - 2}">${v} ft</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${grid}
    <polyline points="${line(d.gauge.tide_ft)}" class="tide"/><polyline points="${line(d.gauge.water_ft)}" class="water"/>
    <line id="hel-now" x1="0" x2="0" y1="0" y2="${H}" class="now"/></svg>`;
}
function wireHelene() {
  $("sim-close").addEventListener("click", () => setSim(false));
  $("sim-mini").addEventListener("click", () => { sim.mini = !sim.mini; simPanel.classList.toggle("mini", sim.mini); render(); });
  $("hel-back").addEventListener("click", () => setHelene(false));
  if (!hel.data) return;
  $("hel-play").addEventListener("click", () => (hel.timer ? helStop() : helPlay()));
  const s = $("hel-h");
  s.addEventListener("input", () => { helStop(); helSet(+s.value); });
  simPanel.querySelectorAll("[data-hj]").forEach((b) => b.addEventListener("click", () => { helStop(); helSet(+b.dataset.hj); }));
  simPanel.querySelectorAll("[data-hp]").forEach((b) => b.addEventListener("click", () => { hel.photo = b.dataset.hp; helPhoto(); }));
  helInset();
  helSet(hel.h);
}

// ---------------------------------------------------------------- the small track map
function helInset() {
  if (hel.inset) { hel.inset.remove(); hel.inset = null; }
  const el = $("hel-inset");
  if (!el) return;
  const m = L.map(el, { zoomControl: false, attributionControl: false, scrollWheelZoom: false, doubleClickZoom: false, boxZoom: false, keyboard: false });
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", { maxZoom: 10 }).addTo(m);
  const t = hel.data.track;
  L.polyline(t.map((p) => [p.lat, p.lon]), { color: "#888", weight: 2, dashArray: "4 4" }).addTo(m);
  for (const p of t) L.circleMarker([p.lat, p.lon], { radius: 2.5, weight: 0, fillOpacity: 0.9, fillColor: helCat(p.mph)[2] }).addTo(m);
  L.circleMarker(CEDAR_KEY, { radius: 5, weight: 2, color: "#111", fillColor: "#fff", fillOpacity: 1 }).bindTooltip("Cedar Key", { permanent: true, direction: "right", className: "heltip" }).addTo(m);
  hel.past = L.polyline([], { color: "#c1121f", weight: 3 }).addTo(m);
  hel.eye = L.marker(CEDAR_KEY, { icon: L.divIcon({ className: "heleye", html: "🌀", iconSize: [22, 22] }), interactive: false }).addTo(m);
  m.fitBounds([[22.5, -87.5], [33.5, -80.5]], { animate: false });
  hel.inset = m;
  setTimeout(() => { if (hel.inset === m) m.invalidateSize({ animate: false }); }, 50);
}

// ---------------------------------------------------------------- the town
// the surveyed town, clear of the panel (beside it on a computer, above it on a phone)
function helView() {
  const bs = hel.data.buildings, phone = window.matchMedia("(max-width: 860px)").matches;
  const ck = { lat: CEDAR_KEY[0], lon: CEDAR_KEY[1] };
  const bounds = L.latLngBounds(bs.filter((b) => helMiles(ck, b) < 5).map((b) => [b.lat, b.lon]));  // one survey point sits 20 miles off
  map.fitBounds(bounds, { animate: false, paddingTopLeft: [10, 10], paddingBottomRight: phone ? [10, Math.round(window.innerHeight * 0.5)] : [400, 10] });
}
function helDraw() {
  helLayer.clearLayers();
  hel.markers = hel.data.buildings.map((b) => {
    const dot = L.circleMarker([b.lat, b.lon], { renderer: pointRenderer, radius: helR(), weight: 1, color: "#333", fillColor: "#fff", fillOpacity: 0.95 });
    dot.state = "";
    dot.on("mouseover", (e) => showCard(helCard(b), e.originalEvent));
    dot.on("mousemove", (e) => placeCard(e.originalEvent));
    dot.on("mouseout", () => hideCard());
    dot.on("click", (e) => { L.DomEvent.stopPropagation(e); showCard(helCard(b), e.originalEvent); });
    dot.addTo(helLayer);
    return dot;
  });
}
const helR = () => (map.getZoom() >= 17 ? 6 : map.getZoom() >= 16 ? 4.5 : 3.5);
function helRadius() { const r = helR(); hel.markers.forEach((m) => m.setRadius(r)); }
function helCard(b) {
  const lv = helAt(hel.data.gauge.water_ft, hel.h);
  const shown = hel.h >= helShowAt(b);
  const [, col, word] = helDamage(b.damage);
  const fact = (k, v) => `<div class="tfact"><span>${k}</span><b>${esc(String(v))}</b></div>`;
  const fl = b.floor_ft ?? b.ground_ft;
  const now = lv == null || b.wet_ft == null ? "no reading" : lv > b.in_ft ? `${(lv - fl).toFixed(1)} ft of water over its first floor` : lv > b.wet_ft ? `${(lv - b.ground_ft).toFixed(1)} ft of water around it, below its floor` : b.ground_ft < hel.data.high_tide_ft ? "at the water's edge, normal tide" : "dry";
  return `<div class="tcard">
    <div class="ttitle">${esc([b.material ? b.material.charAt(0).toUpperCase() + b.material.slice(1) : "Building", b.floors ? `${b.floors} stor${b.floors === 1 ? "y" : "ies"}` : ""].filter(Boolean).join(" · "))}</div>
    <div class="tsub">${esc(helTime(hel.h))}</div>
    <p class="tnote">Now: ${esc(now)}.</p>
    ${fact("Survey after the storm", shown || hel.h >= hel.data.hours - 0.05 ? word : b.damage >= 1 ? "not yet" : word)}
    ${b.inside_h != null ? fact("Water reached its floor", helTime(b.inside_h)) : fact("Water reached its floor", "never")}
    ${fact("Ground", b.ground_ft != null ? `${b.ground_ft} ft above sea level` : "unknown")}
    ${fact("First floor", b.floor_known ? `${b.floor_ft} ft above sea level` : "not measured")}
    ${fact("Built", b.year_built || "year unknown")}
    <span class="tbar"><i style="width:100%;background:${shown ? col : "#eee"}"></i></span>
  </div>`;
}

// ---------------------------------------------------------------- one moment
function helSet(h) {
  const d = hel.data;
  hel.h = Math.max(0, Math.min(d.hours, Math.round(h * 10) / 10));
  const lv = helAt(d.gauge.water_ft, hel.h), tide = helAt(d.gauge.tide_ft, hel.h);
  const wind = helAt(d.gauge.wind_mph, hel.h), gust = helAt(d.gauge.gust_mph, hel.h);
  const eye = helEye(hel.h), ck = { lat: CEDAR_KEY[0], lon: CEDAR_KEY[1] };
  const mi = Math.round(helMiles(ck, eye) / 5) * 5, cat = helCat(eye.mph);
  const ashore = hel.h >= d.landfall.h;
  const set = (id, v) => { const el = $(id); if (el) el.textContent = v; };
  set("hel-time", helTime(hel.h));
  const s = $("hel-h"); if (s && +s.value !== hel.h) s.value = hel.h;
  set("hel-storm", `${cat[1].replace("Tropical ", "Trop. ")}`);
  set("hel-storm2", `${eye.mph} mph, ${mi} mi ${helDir(ck, eye)}`);
  set("hel-wind", wind != null ? `${Math.round(wind)} mph` : "no reading");
  set("hel-wind2", gust != null ? `gusts ${Math.round(gust)} mph` : "");
  set("hel-water", lv != null ? `${lv.toFixed(1)} ft` : "no reading");
  set("hel-water2", lv != null && tide != null ? `${(lv - tide).toFixed(1)} ft above the tide` : "");
  const now = $("hel-now");
  if (now) { const x = ((hel.h / d.hours) * 480).toFixed(1); now.setAttribute("x1", x); now.setAttribute("x2", x); }
  // the storm on the small map
  if (hel.inset) {
    hel.eye.setLatLng([eye.lat, eye.lon]);
    hel.past.setLatLngs(d.track.filter((p) => p.h <= hel.h).map((p) => [p.lat, p.lon]).concat([[eye.lat, eye.lon]]));
  }
  // the buildings
  let around = 0, inside = 0, showing = 0, bad = 0;
  d.buildings.forEach((b, i) => {
    const wet = lv != null && b.wet_ft != null && lv > b.wet_ft;
    const over = wet && lv > b.in_ft;
    const shown = hel.h >= helShowAt(b);
    if (wet) around++;
    if (over) inside++;
    if (shown && b.damage >= 2) showing++;
    if (shown && b.damage >= 4) bad++;
    const st = `${wet ? 1 : 0}${over ? 1 : 0}${shown ? 1 : 0}`;
    const dot = hel.markers[i];
    if (dot && dot.state !== st) {
      dot.state = st;
      dot.setStyle({ fillColor: shown ? helDamage(b.damage)[1] : "#fff", color: over ? "#0b4f8a" : wet ? "#3aa0e8" : "#333", weight: over ? 3 : wet ? 2 : 1 });
    }
  });
  set("hel-count", `${around.toLocaleString()} of ${d.buildings.length} buildings have water around them${inside ? `, ${inside.toLocaleString()} over their first floor` : ""}. ${showing ? `${showing.toLocaleString()} damaged so far${bad ? `, ${bad.toLocaleString()} badly` : ""}.` : "No damage yet."}`);
  // what is happening, in a sentence or two
  const where = ashore ? (hel.h - d.landfall.h < 3 ? `Helene came ashore near Perry at ${helTime(d.landfall.h).split(", ").pop()} as a ${helCat(d.landfall.mph)[1]} with ${d.landfall.mph} mph winds, ${Math.round(helMiles(ck, d.landfall) / 5) * 5} miles ${helDir(ck, d.landfall)} of Cedar Key.` : `Helene is moving inland across north Florida and Georgia as a ${cat[1].replace("Tropical", "tropical")}.`)
    : `Helene is a ${cat[1]} in the Gulf with ${eye.mph} mph winds, ${mi} miles ${helDir(ck, eye)} of Cedar Key, heading north.`;
  const peakH = helPeakH();
  const water = lv == null ? "" : Math.abs(hel.h - peakH) < 0.35 ? ` The water peaks at ${d.peak.ft.toFixed(1)} ft above sea level, about ${(d.peak.ft - (helAt(d.gauge.tide_ft, peakH) || 0)).toFixed(0)} ft above the normal tide.`
    : lv - (tide || 0) > 2 ? ` The Gulf is pushing in: the water is ${(lv - (tide || 0)).toFixed(1)} ft above the normal tide${hel.h > peakH ? " and going down" : " and rising"}.` : hel.h > peakH ? " The water has gone back down." : " The water is still near normal tide.";
  set("hel-say", where + water);
  helPhoto();
}
function helPhoto() {
  const want = hel.photo === "auto" ? (hel.h >= hel.data.hours - 4 ? "after" : "before") : hel.photo;
  const b = $("hel-p-before"), a = $("hel-p-after");
  if (b) { b.classList.toggle("on", want === "before"); b.setAttribute("aria-pressed", String(want === "before")); }
  if (a) { a.classList.toggle("on", want === "after"); a.setAttribute("aria-pressed", String(want === "after")); }
  if (hel.shown === want) return;
  hel.shown = want;
  if (hel.beforeL) map.removeLayer(hel.beforeL);
  if (hel.afterL) map.removeLayer(hel.afterL);
  if (want === "before") {
    if (!hel.beforeL && !hel.beforeP) hel.beforeP = fetch(`/api/wayback?lon=${CEDAR_KEY[1]}&lat=${CEDAR_KEY[0]}&date=2024-09-20`).then((r) => (r.ok ? r.json() : null)).then((w) => {
      if (w) hel.beforeL = L.tileLayer(w.tiles, { maxZoom: 21, maxNativeZoom: 19, zIndex: 5, attribution: w.attribution });
    }).catch(() => {});
    (hel.beforeL ? Promise.resolve() : hel.beforeP).then(() => { if (hel.on && hel.shown === "before" && hel.beforeL) hel.beforeL.addTo(map); });
  } else {
    stormFlights("helene").then((fs) => {
      if (!fs.length) return;
      if (!hel.afterL) hel.afterL = new NoaaStack({ flights: fs, maxZoom: 21, maxNativeZoom: 20, zIndex: 5, attribution: "NOAA Emergency Response Imagery (flights after Helene)" });
      if (hel.on && hel.shown === "after") hel.afterL.addTo(map);
    });
  }
}
function helPlay() {
  if (hel.h >= hel.data.hours - 0.1) helSet(0);
  hel.photo = "auto";
  hel.timer = setInterval(() => {
    helSet(hel.h + 0.15);
    if (hel.h >= hel.data.hours) helStop();
  }, 50);
  const b = $("hel-play"); if (b) b.textContent = "❚❚ Pause";
}
function helStop() {
  if (hel.timer) clearInterval(hel.timer);
  hel.timer = null;
  const b = $("hel-play"); if (b) b.textContent = "▶ Play";
}

// ---------------------------------------------------------------- in and out
function setHelene(on) {
  hel.on = on;
  document.body.classList.toggle("hel-open", on);
  helStop();
  hideCard();
  if (on) {
    simLayer.remove(); simSqLayer.remove(); simDots.remove(); simAnim.remove();
    hel.hadOutlines = map.hasLayer(outlines);
    outlines.remove();  // the photo review's 150 buildings would sit under the survey's dots
    helLayer.addTo(map);
    map.on("zoomend", helRadius);
    hel.photo = "auto"; hel.shown = null;
    if (!hel.data) {
      hel.error = null;
      fetch("/api/sim/helene").then((r) => (r.ok ? r.json() : Promise.reject(new Error("couldn't load the Helene replay")))).then((d) => {
        hel.data = d;
        hel.h = 0;
        if (hel.on) { helView(); helDraw(); render(); }
      }).catch((e) => { hel.error = e.message; if (hel.on) render(); });
    } else {
      helView();
      helDraw();
    }
  } else {
    if (hel.inset) { hel.inset.remove(); hel.inset = null; }
    helLayer.remove();
    map.off("zoomend", helRadius);
    if (hel.hadOutlines) outlines.addTo(map);
    if (hel.beforeL) map.removeLayer(hel.beforeL);
    if (hel.afterL) map.removeLayer(hel.afterL);
    hel.shown = null;
    simLayer.addTo(map); simSqLayer.addTo(map); simDots.addTo(map); simAnim.addTo(map);
  }
  render();
}
