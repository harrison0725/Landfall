// Disasters over time in a country: which ones hit (timeline), what they cost
// each year, and how long the lights took to come back. Data from
// /api/timeline (landfall/timeline.py). Uses app.js's $ and esc.
"use strict";

// One color per kind of loss, in the validated categorical order (dataviz palette)
const TL_TYPES = [
  ["storm", "Storms", "#257de0", "#338ced"],
  ["earthquake", "Earthquakes", "#f47230", "#e76624"],
  ["flood", "Floods", "#00b894", "#00a888"],
  ["drought", "Droughts", "#f2a600", "#d28e05"],
  ["landslide", "Landslides", "#ee7fac", "#e24d8b"],
  ["extreme_temperature", "Heat and cold", "#008a17", "#0aac23"],
  ["volcano", "Volcanoes", "#6a4ce2", "#9887ef"],
  ["wildfire", "Wildfires", "#ec4647", "#eb6263"],
];
// timeline rows (what hit) and the loss type each one counts under
const TL_KINDS = [
  ["cyclone", "Hurricanes and typhoons", "storm", "Hurricanes"],
  ["storm", "Severe storms and tornadoes", "storm", "Storms"],
  ["winter", "Winter storms", "storm", "Winter"],
  ["flood", "Floods", "flood", "Floods"],
  ["earthquake", "Earthquakes", "earthquake", "Quakes"],
  ["volcano", "Volcanoes", "volcano", "Volcanoes"],
  ["wildfire", "Wildfires", "wildfire", "Wildfires"],
  ["drought", "Droughts and heat", "drought", "Drought"],
  ["cold", "Freezes", "extreme_temperature", "Freezes"],
];
// draw charts at the panel's real width, so text stays readable on a phone
const tlW = () => Math.max(320, Math.min(860, (tlPanel.clientWidth || 892) - 34));
const tlDark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;
const tlColor = (type) => { const t = TL_TYPES.find((x) => x[0] === type) || TL_TYPES[0]; return tlDark() ? t[3] : t[2]; };
const tlKindColor = (kind) => tlColor((TL_KINDS.find((k) => k[0] === kind) || [0, 0, "storm"])[2]);
const TL_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const tlDate = (s) => { const [y, m, d] = s.split("-").map(Number); return `${TL_MONTHS[m - 1]} ${d}, ${y}`; };
const tlMonth = (s) => { const [y, m] = s.split("-").map(Number); return `${TL_MONTHS[m - 1]} ${y}`; };
const tlYearFrac = (s) => { const [y, m, d] = s.split("-").map(Number); return y + (m - 1) / 12 + (d - 1) / 365; };
function tlMoney(v) {
  if (v == null) return "–";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(1)} trillion`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(v >= 1e10 ? 0 : 1)} billion`;
  if (v >= 1e6) return `$${Math.round(v / 1e6)} million`;
  return `$${Math.round(v / 1e3)} thousand`;
}
const tlMoneyShort = (v) => (v >= 1e9 ? `$${+(v / 1e9).toFixed(v >= 1e10 ? 0 : 1)}B` : v >= 1e6 ? `$${Math.round(v / 1e6)}M` : v > 0 ? `$${Math.round(v / 1e3)}K` : "$0");
function tlDays(d) {
  if (d == null) return "";
  if (d < 10) return d <= 1 ? "about a day" : `about ${d} days`;
  if (d < 49) return `about ${Math.round(d / 7)} week${Math.round(d / 7) === 1 ? "" : "s"}`;
  if (d < 330) return `about ${Math.round(d / 30)} months`;
  const y = d / 365;
  return y < 1.25 ? "about a year" : `about ${+(y.toFixed(1))} years`;
}

const tl = { open: false, iso3: null, data: null, tab: "hit", sel: null, money: true, recSel: null, measuring: new Set(), countries: null };

const tlPanel = document.createElement("section");
tlPanel.className = "tlpanel";
tlPanel.id = "timeline";
tlPanel.hidden = true;
tlPanel.setAttribute("aria-label", "Disasters over time in a country");
document.querySelector(".map-wrap").appendChild(tlPanel);
const tlBtn = document.createElement("button");
tlBtn.type = "button";
tlBtn.id = "tlbtn";
tlBtn.className = "tool";
tlBtn.textContent = "Disaster timeline";
tlBtn.title = "Pick a country and see the disasters that hit it, what they cost and how long recovery took";
tlBtn.setAttribute("aria-pressed", "false");
($("simbtn") || $("grid")).after(tlBtn);

const tlTip = document.createElement("div");
tlTip.className = "tltip";
tlTip.hidden = true;
document.body.appendChild(tlTip);
function tipAt(ev, html) {
  tlTip.innerHTML = html;
  tlTip.hidden = false;
  const r = tlTip.getBoundingClientRect();
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - 14;
  if (y + r.height > window.innerHeight - 8) y = ev.clientY - r.height - 14;
  tlTip.style.left = `${Math.max(8, x)}px`;
  tlTip.style.top = `${Math.max(8, y)}px`;
}
const tipOff = () => { tlTip.hidden = true; };

async function tlCountries() {
  if (tl.countries) return tl.countries;
  const r = await fetch("/api/timeline/countries");
  tl.countries = (await r.json()).countries;
  return tl.countries;
}
async function tlLoad(iso3) {
  tl.iso3 = iso3; tl.data = null; tl.sel = null; tl.recSel = null; tl.error = null;
  tlRender();
  try {
    const r = await fetch(`/api/timeline/${iso3}`);
    if (!r.ok) throw new Error((await r.json()).detail || "Couldn't load this country.");
    const d = await r.json();
    if (tl.iso3 !== iso3) return;
    tl.data = d;
    // open on the latest big one
    const big = d.events.filter((e) => e.alert === "red" || (e.cost || 0) >= 1e10);
    tl.sel = (big[big.length - 1] || d.events[d.events.length - 1] || {}).id || null;
    const rec = d.events.filter((e) => e.recovery && e.recovery.status !== "too_dark");
    tl.recSel = (rec[rec.length - 1] || {}).id || null;
  } catch (e) {
    tl.error = e.message;
  }
  tlRender();
}

function setTimeline(on) {
  tl.open = on;
  tlPanel.hidden = !on;
  tlBtn.classList.toggle("on", on);
  tlBtn.setAttribute("aria-pressed", String(on));
  document.body.classList.toggle("tl-open", on);
  if (!on) { tipOff(); return; }
  if (typeof sim !== "undefined" && sim.open) simBtn.click();
  if (!tl.iso3) tlLoad("USA"); else tlRender();
  tlCountries().then(() => tlRender());
}
tlBtn.addEventListener("click", () => setTimeline(!tl.open));

// ---------------------------------------------------------------- panel
function tlRender() {
  tipOff();
  const d = tl.data;
  const opts = (tl.countries || [{ iso3: tl.iso3, name: d ? d.name : "United States" }])
    .map((c) => `<option value="${c.iso3}"${c.iso3 === tl.iso3 ? " selected" : ""}>${esc(c.name)}</option>`).join("");
  let body;
  if (tl.error) body = `<p class="tl-err">${esc(tl.error)}</p>`;
  else if (!d) body = `<p class="hint">Loading…</p>`;
  else body = `
    <p class="tl-lead">${tlLead(d)}</p>
    <div class="tltabs" role="tablist">
      ${[["hit", "What hit"], ["cost", "What it cost"], ["recover", "How long to recover"]].map(([k, n]) =>
        `<button type="button" role="tab" data-tab="${k}" aria-selected="${tl.tab === k}" class="${tl.tab === k ? "on" : ""}">${n}</button>`).join("")}
    </div>
    <div class="tlbody">${tl.tab === "hit" ? tlHit(d) : tl.tab === "cost" ? tlCost(d) : tlRecover(d)}</div>`;
  tlPanel.innerHTML = `
    <div class="tlhead">
      <b>Disasters over time in</b>
      <select id="tl-country" aria-label="Country">${opts}</select>
      <button type="button" class="close" id="tl-close" aria-label="Close">×</button>
    </div>${body}`;
  $("tl-close").onclick = () => setTimeline(false);
  $("tl-country").onchange = (e) => tlLoad(e.target.value);
  tlPanel.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { tl.tab = b.dataset.tab; tlRender(); }));
  if (d) tlWire(d);
}

function tlLead(d) {
  const ev = d.events;
  const red = ev.filter((e) => e.alert === "red").length;
  const since = ev.length ? ev[0].from.slice(0, 4) : "2000";
  const yrs = d.years.filter((y) => (y.damages.all || 0) > 0);
  const top = yrs.slice().sort((a, b) => b.damages.all - a.damages.all)[0];
  let s = ev.length
    ? `${esc(d.name)} has ${ev.length.toLocaleString()} disasters on record since ${since}` + (red ? `, ${red} of them red alerts (expected to hit many people hard).` : ".")
    : `No big disaster alerts on record for ${esc(d.name)} since 2000.`;
  if (top) {
    const [kind] = Object.entries(top.damages).filter(([k]) => k !== "all" && !k.startsWith("all")).sort((a, b) => b[1] - a[1])[0] || [];
    const nm = (TL_TYPES.find((t) => t[0] === kind) || [0, ""])[1].toLowerCase();
    s += ` The costliest year was ${top.year}: ${tlMoney(top.damages.all)}${nm ? `, mostly from ${nm}` : ""}.`;
  }
  return s;
}

// ---------------------------------------------------------------- what hit
function tlHit(d) {
  const ev = d.events;
  if (!ev.length) return `<p class="hint">Nothing to show.</p>`;
  // call the storms what people there call them
  const tc = ev.filter((e) => e.kind === "cyclone").map((e) => e.name.split(" ")[0]);
  const word = ["Typhoon", "Cyclone", "Hurricane"].map((w) => [w, tc.filter((x) => x === w).length]).sort((a, b) => b[1] - a[1])[0][0];
  const kinds = TL_KINDS.filter((k) => ev.some((e) => e.kind === k[0]))
    .map((k) => (k[0] === "cyclone" ? [k[0], `${word}s and tropical storms`, k[2], `${word}s`] : k));
  const y0 = Math.floor(tlYearFrac(ev[0].from)), y1 = new Date().getFullYear() + 1;
  const W = tlW(), narrow = W < 600, left = narrow ? 76 : 196, right = 10, rowH = 30, top = 8, H = top + kinds.length * rowH + 24;
  const x = (yf) => left + ((yf - y0) / (y1 - y0)) * (W - left - right);
  const step = y1 - y0 > 30 || narrow ? 10 : 5;
  let g = "";
  for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) {
    g += `<line class="grid" x1="${x(y)}" x2="${x(y)}" y1="${top}" y2="${H - 22}"/><text class="axis" x="${x(y)}" y="${H - 6}" text-anchor="middle">${y}</text>`;
  }
  kinds.forEach((k, i) => {
    const cy = top + i * rowH + rowH / 2;
    g += `<line class="lane" x1="${left}" x2="${W - right}" y1="${cy}" y2="${cy}"/><text class="lanelabel" x="${left - 10}" y="${cy + 4}" text-anchor="end">${narrow ? k[3] : k[1]}</text>`;
  });
  const dots = ev.map((e) => {
    const i = kinds.findIndex((k) => k[0] === e.kind);
    const cy = top + i * rowH + rowH / 2;
    const r = e.cost ? Math.min(13, 3.5 + Math.sqrt(e.cost / 1e9) * 0.9) : e.alert === "red" ? 6.5 : 4;
    return { e, cx: x(tlYearFrac(e.from)), cy, r };
  }).sort((a, b) => b.r - a.r);
  g += dots.map(({ e, cx, cy, r }) => `<circle class="tldot${e.id === tl.sel ? " sel" : ""}" data-id="${e.id}" cx="${cx.toFixed(1)}" cy="${cy}" r="${r.toFixed(1)}" fill="${tlKindColor(e.kind)}" fill-opacity="${e.alert === "orange" && !e.cost ? 0.55 : 0.9}"/>`).join("");
  const sel = ev.find((e) => e.id === tl.sel);
  const usa = d.iso3 === "USA";
  return `
    <p class="hint">Each dot is one disaster. ${usa ? "Bigger dots cost more (NOAA's billion-dollar list, 1980-2024); " : ""}Big solid dots are red alerts, faint dots orange alerts. Tap a dot for details.</p>
    <div class="tlchart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Timeline of disasters in ${esc(d.name)}">${g}</svg></div>
    ${sel ? tlEventCard(sel, d) : ""}
    <p class="tlsrc">Which disasters: ${esc(d.sources.events)}. GDACS (the UN and EU's disaster alert system) only lists events big enough to raise an orange or red alert, so small local disasters are missing.</p>`;
}

function tlEventCard(e, d) {
  const span = e.to && e.to !== e.from ? `${tlDate(e.from)} to ${tlDate(e.to)}` : tlDate(e.from);
  const rows = [];
  if (e.alert_text) rows.push(e.alert_text);
  if (e.detail) rows.push(e.detail);
  if (e.cost) rows.push(`Cost about ${tlMoney(e.cost)} (in 2024 dollars, NOAA)`);
  if (e.deaths != null) rows.push(`${e.deaths.toLocaleString()} ${e.deaths === 1 ? "death" : "deaths"} (NOAA)`);
  if (e.shared) rows.push("Also hit other countries");
  let rec = "";
  if (e.recovery) rec = `<p class="tlrec">${tlRecSentence(e.recovery)}${tlShown(e.recovery) ? ` <button type="button" class="linkish" data-gorec="${e.id}">See the nights</button>` : ""}</p>`;
  else if (e.measurable) rec = `<p class="tlrec">${tl.measuring.has(e.id) ? "Measuring the night lights… this takes about half a minute." : `<button type="button" class="tlmeasure" data-measure="${e.id}">How long until the lights came back?</button>`}</p>`;
  else rec = `<p class="tlrec muted">${e.from < "2012-03" ? "Recovery can't be measured: the night-lights satellite started in 2012." : ["cyclone", "earthquake", "flood"].includes(e.kind) ? "Recovery can't be measured: no mapped area for this one." : "Night lights don't show recovery from this kind of disaster."}</p>`;
  return `<div class="tlcard"><div class="tlcard-head"><span class="sw" style="background:${tlKindColor(e.kind)}"></span><b>${esc(e.name)}</b><span class="muted">${span}</span></div>
    ${rows.length ? `<ul>${rows.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}${rec}</div>`;
}

function tlRecSentence(r) {
  if (!r) return "";
  const rough = r.rough ? " Only a few lit places were hit here, so this is rough." : "";
  if (r.status === "back") return `Most lights were back after <b>${tlDays(r.days_back)}</b>.${rough}`;
  if (r.status === "barely") return `The lights barely went out.${rough}`;
  if (r.status === "not_back" && !r.final) return `<b>Still coming back</b>: lights were below normal at the last look, ${tlDays(Math.max(1, r.watched_days))} after.${rough}`;
  if (r.status === "not_back") return `Lights were <b>still below normal</b> ${tlDays(r.watched_days)} later.${rough}`;
  return esc(r.why || "Couldn't measure the lights here.");
}
const tlShown = (r) => r && ["back", "barely", "not_back"].includes(r.status);

// ---------------------------------------------------------------- what it cost
function tlCost(d) {
  const field = tl.money ? "damages" : "deaths";
  const first = d.years.findIndex((y) => (y[field].all || 0) > 0);
  const years = first < 0 ? [] : d.years.slice(first).filter((y) => y.year >= 1960);
  const thisYear = new Date().getFullYear();
  const seg = `<div class="tlseg" role="group" aria-label="What to count">
    <button type="button" data-money="1" class="${tl.money ? "on" : ""}">Money lost</button>
    <button type="button" data-money="0" class="${tl.money ? "" : "on"}">Lives lost</button></div>`;
  if (!years.length) return `${seg}<p class="hint">EM-DAT has no ${tl.money ? "loss" : "death"} figures for ${esc(d.name)}.</p>`;
  const y0 = years[0].year, n = thisYear - y0 + 1;
  const byYear = Object.fromEntries(years.map((y) => [y.year, y]));
  const types = TL_TYPES.filter((t) => years.some((y) => (y[field][t[0]] || 0) > 0));
  const maxV = Math.max(...years.map((y) => types.reduce((s, t) => s + (y[field][t[0]] || 0), 0)), 1);
  const W = tlW(), left = W < 600 ? 50 : 64, right = 8, top = 10, H = 250, bottom = 24, ph = H - top - bottom;
  const bw = (W - left - right) / n;
  const nice = tlNice(maxV);
  const yv = (v) => top + ph - (v / nice) * ph;
  let g = "";
  for (let i = 0; i <= 4; i++) {
    const v = (nice / 4) * i;
    g += `<line class="grid" x1="${left}" x2="${W - right}" y1="${yv(v)}" y2="${yv(v)}"/><text class="axis" x="${left - 6}" y="${yv(v) + 4}" text-anchor="end">${tl.money ? tlMoneyShort(v) : Math.round(v).toLocaleString()}</text>`;
  }
  const step = n > 40 || W < 600 ? (n > 50 && W < 600 ? 20 : 10) : 5;
  for (let y = Math.ceil(y0 / step) * step; y <= thisYear; y += step) {
    g += `<text class="axis" x="${left + (y - y0 + 0.5) * bw}" y="${H - 6}" text-anchor="middle">${y}</text>`;
  }
  for (let y = y0; y <= thisYear; y++) {
    const row = byYear[y];
    const x0 = left + (y - y0) * bw;
    let acc = 0;
    if (row) {
      types.forEach((t) => {
        const v = row[field][t[0]] || 0;
        if (v <= 0) return;
        const h = (v / nice) * ph;
        g += `<rect x="${(x0 + 0.5).toFixed(1)}" y="${(yv(acc + v)).toFixed(1)}" width="${Math.max(1, bw - 1.5).toFixed(1)}" height="${Math.max(0.5, h - (acc > 0 ? 1 : 0)).toFixed(1)}" fill="${tlColor(t[0])}" rx="${bw > 8 ? 1.5 : 0}"/>`;
        acc += v;
      });
    }
    g += `<rect class="hit" data-year="${y}" x="${x0}" y="${top}" width="${bw}" height="${ph}"/>`;
  }
  const total = years.reduce((s, y) => s + types.reduce((a, t) => a + (y[field][t[0]] || 0), 0), 0);
  const since2000 = years.filter((y) => y.year >= 2000).reduce((s, y) => s + types.reduce((a, t) => a + (y[field][t[0]] || 0), 0), 0);
  const words = tl.money
    ? `Since ${y0}, disasters cost ${esc(d.name)} about <b>${tlMoney(total)}</b> (in 2025 dollars), ${tlMoney(since2000)} of it since 2000.`
    : `Since ${y0}, about <b>${Math.round(total).toLocaleString()}</b> people died in disasters in ${esc(d.name)}, ${Math.round(since2000).toLocaleString()} of them since 2000.`;
  return `${seg}<p>${words}</p>
    <div class="tlchart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${tl.money ? "Money" : "Lives"} lost each year">${g}</svg></div>
    <div class="tllegend">${types.map((t) => `<span><i style="background:${tlColor(t[0])}"></i>${t[1]}</span>`).join("")}</div>
    <p class="tlsrc">Yearly totals from EM-DAT (CRED / UCLouvain) via Our World in Data${tl.money ? ", adjusted for inflation to 2025 US dollars" : ""}. Many disasters have no ${tl.money ? "loss figure" : "death count"}, so real ${tl.money ? "losses are" : "numbers are"} higher, more so before 2000. ${new Date().getFullYear()} may not be complete yet.${d.iso3 === "USA" && tl.money ? " NOAA's cost per disaster is on the What hit tab." : ""}</p>`;
}
function tlNice(v) {
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

// ---------------------------------------------------------------- how long to recover
const REC_TICKS = [[7, "1 week"], [30, "1 month"], [91, "3 months"], [182, "6 months"], [365, "1 year"], [730, "2 years"]];
const recX = (days, left, w) => left + Math.sqrt(Math.min(days, 730) / 730) * w;

function tlRecover(d) {
  const measured = d.events.filter((e) => e.recovery && ["back", "barely", "not_back"].includes(e.recovery.status));
  const dark = d.events.filter((e) => e.recovery && e.recovery.status === "too_dark").length;
  const todo = d.events.filter((e) => e.measurable && !e.recovery).sort((a, b) => (a.alert === "red" ? 0 : 1) - (b.alert === "red" ? 0 : 1) || b.from.localeCompare(a.from)).slice(0, 8);
  const how = `<details class="tlhow"><summary>How this is measured</summary>
    <p>There is no official record of how long places take to recover, so we look at the lights at night. NASA's Black Marble satellite pictures (since 2012) show every lit place at night. For each disaster we take the area hit hardest (GDACS's strongest-wind zone, or where USGS mapped severe shaking), keep only places inside this country that were lit in the five weeks before, and count how many went dark (under half their usual light). <b>Back</b> means 80% of that outage is gone.</p>
    <p>Lights come back when power and people do. It doesn't mean every building was rebuilt, and new lights elsewhere can't hide a dark neighborhood. Clouds can hide a dark night, and a few places look dark even on ordinary nights, so short times are rough to within a few days.</p>
    <p>Check on a known case: Hurricane Maria in Puerto Rico (2017). The lights say about 8 months (we looked at 6 and 8 months). Puerto Rico's utility had 90% of customers back by late March 2018 (6 months) and 97% in April.</p></details>`;
  let chart = "";
  if (measured.length) {
    const W = tlW(), narrow = W < 600, left = narrow ? 118 : 230, right = narrow ? 64 : 125, rowH = 26, top = 6;
    const H = top + measured.length * rowH + 26, w = W - left - right;
    let g = "";
    REC_TICKS.filter(([dd]) => !narrow || dd !== 7).forEach(([dd, lab]) => {
      g += `<line class="grid" x1="${recX(dd, left, w)}" x2="${recX(dd, left, w)}" y1="${top}" y2="${H - 22}"/><text class="axis" x="${recX(dd, left, w)}" y="${H - 6}" text-anchor="middle">${lab}</text>`;
    });
    measured.forEach((e, i) => {
      const r = e.recovery;
      const cy = top + i * rowH + rowH / 2;
      const col = tlKindColor(e.kind);
      const label = narrow ? `${e.name.replace(/^(Hurricane|Typhoon|Cyclone|Tropical Storm) /, "").replace(/^Magnitude ([\d.]+) earthquake$/, "M$1 quake")} ${e.from.slice(0, 4)}` : `${e.name} · ${tlMonth(e.from)}`;
      const cut = narrow ? 17 : 38;
      g += `<text class="lanelabel${e.id === tl.recSel ? " selt" : ""}" x="${left - 8}" y="${cy + 4}" text-anchor="end">${esc(label.length > cut ? label.slice(0, cut - 1) + "…" : label)}</text>`;
      const op = r.rough ? ' fill-opacity="0.45"' : "";
      if (r.status === "barely") {
        g += `<circle cx="${left + 4}" cy="${cy}" r="4" fill="${col}"${op}/><text class="vlabel" x="${left + 14}" y="${cy + 4}">${narrow ? "barely out" : "lights barely went out"}</text>`;
      } else if (r.status === "back") {
        const x2 = recX(Math.max(r.days_back, 1), left, w);
        g += `<rect x="${left}" y="${cy - 6}" width="${Math.max(4, x2 - left)}" height="12" rx="4" fill="${col}"${op}/><text class="vlabel" x="${x2 + 6}" y="${cy + 4}">${narrow ? tlDays(r.days_back).replace("about ", "") : tlDays(r.days_back)}${r.rough && !narrow ? " (rough)" : ""}</text>`;
      } else {
        const x2 = recX(r.watched_days, left, w);
        g += `<rect x="${left}" y="${cy - 6}" width="${Math.max(4, x2 - left)}" height="12" rx="4" fill="url(#tlhatch)" stroke="${col}" stroke-width="1.5"/><text class="vlabel" x="${Math.min(x2 + 6, W - right + 4)}" y="${cy + 4}">${!r.final ? "so far" : narrow ? "not back" : "still below normal"}</text>`;
      }
      g += `<rect class="hit" data-rec="${e.id}" x="0" y="${cy - rowH / 2}" width="${W}" height="${rowH}"/>`;
    });
    const defs = `<defs><pattern id="tlhatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="currentColor" stroke-width="2" opacity="0.35"/></pattern></defs>`;
    chart = `<div class="tlchart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="How long until the lights came back after each disaster">${defs}${g}</svg></div>`;
  }
  const sel = measured.find((e) => e.id === tl.recSel);
  const detail = sel ? `<div class="tlcard" id="tl-recdetail"><div class="tlcard-head"><span class="sw" style="background:${tlKindColor(sel.kind)}"></span><b>${esc(sel.name)}</b><span class="muted">${tlDate(sel.from)}</span></div><p class="tlrec">${tlRecSentence(sel.recovery)}</p><div id="tl-curve" class="tlchart small"><p class="hint">Loading the nights…</p></div></div>` : "";
  const todoHtml = todo.length ? `<div class="tltodo"><b>Not measured yet</b> <span class="muted">(about half a minute each)</span><ul>${todo.map((e) =>
    `<li><span class="sw" style="background:${tlKindColor(e.kind)}"></span>${esc(e.name)} · ${tlMonth(e.from)} ${tl.measuring.has(e.id) ? `<span class="muted">measuring…</span>` : `<button type="button" class="linkish" data-measure="${e.id}">Measure</button>`}</li>`).join("")}</ul></div>` : "";
  const none = !measured.length ? `<p class="hint">${d.events.some((e) => e.measurable) ? "Nothing measured for this country yet. Pick one below." : "No cyclone, earthquake or flood alerts here since 2012, when the night-lights satellite started."}</p>` : "";
  return `<p>How long until the lights at night came back after each disaster, from NASA's satellite pictures. Tap a bar to see the nights.</p>
    ${how}${none}${chart}${detail}${todoHtml}
    ${dark ? `<p class="tlsrc">${dark} more ${dark === 1 ? "disaster" : "disasters"} hit places with too few lights at night to measure (few people, or mostly sea).</p>` : ""}
    <p class="tlsrc">Night lights: NASA Black Marble (VIIRS, gap-filled and moonlight-corrected), served by NASA GIBS. Hardest-hit areas from GDACS.</p>`;
}

async function tlCurve(e) {
  const box = $("tl-curve");
  if (!box) return;
  let r;
  try {
    const res = await fetch(`/api/timeline/${tl.iso3}/recovery/${e.id}`);
    if (!res.ok) throw new Error((await res.json()).detail);
    r = await res.json();
  } catch (err) { box.innerHTML = `<p class="tl-err">${esc(err.message || "Couldn't load the nights.")}</p>`; return; }
  if (!$("tl-curve") || tl.recSel !== e.id) return;
  const s = (r.series || []).filter((p) => p.day >= -14);
  if (!s.length) { box.innerHTML = `<p class="hint">${esc(r.why || "No nights to show.")}</p>`; return; }
  const W = tlW(), H = 210, left = 44, right = 10, top = 10, bottom = 26, ph = H - top - bottom;
  const dmin = Math.min(...s.map((p) => p.day)), dmax = Math.max(...s.map((p) => p.day), 30);
  const tx = (dd) => Math.sign(dd) * Math.sqrt(Math.abs(dd));
  const x = (dd) => left + ((tx(dd) - tx(dmin)) / (tx(dmax) - tx(dmin))) * (W - left - right);
  const ymax = Math.min(1, tlNice(Math.max(...s.map((p) => p.dark || 0), r.normal || 0, 0.05) * 1.1));
  const y = (v) => top + ph - (v / ymax) * ph;
  let g = "";
  for (let i = 0; i <= 4; i++) {
    const v = (ymax / 4) * i;
    g += `<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${left - 6}" y="${y(v) + 4}" text-anchor="end">${Math.round(v * 100)}%</text>`;
  }
  [[-7, "week before"], [0, "worst night"], [7, "1 week"], [30, "1 month"], [91, "3 months"], [182, "6 months"], [365, "1 year"], [730, "2 years"]]
    .filter(([dd]) => dd >= dmin && dd <= dmax && (W >= 600 || [0, 30, 182, 730].includes(dd))).forEach(([dd, lab]) => { g += `<text class="axis" x="${x(dd)}" y="${H - 6}" text-anchor="middle">${lab}</text>`; });
  if (r.normal != null) g += `<line class="normal" x1="${left}" x2="${W - right}" y1="${y(r.normal)}" y2="${y(r.normal)}"/><text class="axis" x="${W - right}" y="${y(r.normal) - 5}" text-anchor="end">an ordinary night</text>`;
  if (r.goal != null && r.status === "back") g += `<line class="goal" x1="${left}" x2="${W - right}" y1="${y(r.goal)}" y2="${y(r.goal)}"/><text class="axis" x="${W - right}" y="${y(r.goal) - 5}" text-anchor="end">counts as back</text>`;
  const col = tlKindColor(e.kind);
  g += `<polyline fill="none" stroke="${col}" stroke-width="2" points="${s.map((p) => `${x(p.day).toFixed(1)},${y(p.dark).toFixed(1)}`).join(" ")}"/>`;
  g += s.map((p) => `<circle class="pt" cx="${x(p.day).toFixed(1)}" cy="${y(p.dark).toFixed(1)}" r="4" fill="${col}" data-tip="${tlDate(p.date)}: ${Math.round(p.dark * 100)}% of lit places dark"/>`).join("");
  box.innerHTML = `<p class="hint">Share of the lit places that went dark, night by night (${(r.lit_places || 0).toLocaleString()} lit places, ${esc(r.area || "")}).</p><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Share of lit places dark after the disaster">${g}</svg>`;
  box.querySelectorAll(".pt").forEach((c) => { c.onmousemove = (ev) => tipAt(ev, esc(c.dataset.tip)); c.onmouseleave = tipOff; });
}

async function tlMeasure(id) {
  if (tl.measuring.has(id)) return;
  tl.measuring.add(id);
  tlRender();
  const iso3 = tl.iso3;
  try {
    const res = await fetch(`/api/timeline/${iso3}/recovery/${id}`);
    const r = await res.json();
    if (!res.ok) throw new Error(r.detail || "Couldn't measure this one.");
    const e = tl.data && tl.iso3 === iso3 && tl.data.events.find((x) => x.id === id);
    if (e) { e.recovery = r; if (["back", "barely", "not_back"].includes(r.status)) tl.recSel = id; }
  } catch (err) {
    const e = tl.data && tl.data.events.find((x) => x.id === id);
    if (e) e.recovery = { status: "error", why: err.message };
  } finally {
    tl.measuring.delete(id);
    if (tl.iso3 === iso3) tlRender();
  }
}

function tlWire(d) {
  tlPanel.querySelectorAll("[data-money]").forEach((b) => (b.onclick = () => { tl.money = b.dataset.money === "1"; tlRender(); }));
  tlPanel.querySelectorAll(".tldot").forEach((c) => {
    const e = d.events.find((x) => x.id === c.dataset.id);
    c.onmousemove = (ev) => tipAt(ev, `<b>${esc(e.name)}</b><br>${tlDate(e.from)}${e.cost ? `<br>${tlMoney(e.cost)}` : ""}`);
    c.onmouseleave = tipOff;
    c.onclick = () => { tl.sel = e.id; tlRender(); };
  });
  tlPanel.querySelectorAll("rect.hit[data-year]").forEach((b) => {
    const y = d.years.find((r) => r.year === +b.dataset.year);
    const field = tl.money ? "damages" : "deaths";
    b.onmousemove = (ev) => {
      if (!y || !(y[field].all > 0)) { tipAt(ev, `<b>${b.dataset.year}</b><br>none recorded`); return; }
      const parts = TL_TYPES.filter((t) => (y[field][t[0]] || 0) > 0).sort((a, c) => y[field][c[0]] - y[field][a[0]])
        .map((t) => `<span class="sw" style="background:${tlColor(t[0])}"></span>${t[1]}: ${tl.money ? tlMoney(y[field][t[0]]) : Math.round(y[field][t[0]]).toLocaleString()}`);
      tipAt(ev, `<b>${y.year}</b>: ${tl.money ? tlMoney(y[field].all) : `${Math.round(y[field].all).toLocaleString()} deaths`}<br>${parts.join("<br>")}`);
    };
    b.onmouseleave = tipOff;
  });
  tlPanel.querySelectorAll("rect.hit[data-rec]").forEach((b) => {
    b.onclick = () => { tl.recSel = b.dataset.rec; tlRender(); };
  });
  tlPanel.querySelectorAll("[data-measure]").forEach((b) => (b.onclick = () => tlMeasure(b.dataset.measure)));
  tlPanel.querySelectorAll("[data-gorec]").forEach((b) => (b.onclick = () => { tl.recSel = b.dataset.gorec; tl.tab = "recover"; tlRender(); }));
  if (tl.tab === "recover" && tl.recSel) {
    const e = d.events.find((x) => x.id === tl.recSel);
    if (e) tlCurve(e);
  }
}
