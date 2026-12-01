// Dakik — İstanbul otobüsleri. Live is lit, planned is printed.

const $ = (sel, root = document) => root.querySelector(sel);

// Screens are built from optional parts (an alert, a filter row…). Let replaceChildren skip
// the missing ones instead of printing "null" on the page.
const nativeReplaceChildren = Element.prototype.replaceChildren;
Element.prototype.replaceChildren = function (...kids) {
  return nativeReplaceChildren.apply(this, kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
};
const view = $("#view");
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------------------------------------------------------------- helpers

const ICONS = {
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
  star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l2.6 5.5 6 .7-4.4 4.1 1.2 5.9L12 16.8l-5.4 2.9 1.2-5.9L3.4 9.7l6-.7z"/></svg>',
  starOn: '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l2.6 5.5 6 .7-4.4 4.1 1.2 5.9L12 16.8l-5.4 2.9 1.2-5.9L3.4 9.7l6-.7z"/></svg>',
  swap: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 4L3 8l4 4M3 8h14M17 20l4-4-4-4M21 16H7"/></svg>',
  speak: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"/></svg>',
  share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.2 10.8l7.6-3.6M8.2 13.2l7.6 3.6"/></svg>',
  stop: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="6" y="3" width="12" height="10" rx="1.5"/><path d="M12 13v8M9 21h6M9 7h6"/></svg>',
  bus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="15" rx="2.5"/><path d="M4 11h16M8 21v-3M16 21v-3"/><circle cx="8" cy="14.5" r=".8" fill="currentColor"/><circle cx="16" cy="14.5" r=".8" fill="currentColor"/></svg>',
  place: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0113 0c0 4.8-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/></svg>',
  walk: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="13" cy="4.5" r="1.8"/><path d="M10 21l2-6 3 3v3M12 15l-1-5 4 2 2 3M11 10l-3 2-1 3"/></svg>',
  ride: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 3v18"/><circle cx="12" cy="6" r="2.2" fill="currentColor"/><circle cx="12" cy="18" r="2.2" fill="currentColor"/></svg>',
  warn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17.5v.5"/></svg>',
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "html") node.innerHTML = value; // only ever used with the static ICONS above
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
const icon = (name) => el("span", { html: ICONS[name], style: "display:inline-flex" });

// IETT data is in capitals; read it in Turkish title case ("BOĞAZKÖY SON DURAK" → "Boğazköy Son Durak").
function tc(text) {
  if (!text) return "";
  return text
    .toLocaleLowerCase("tr")
    .replace(/(^|[\s\-/(.,])(\p{L})/gu, (m, p, c) => p + c.toLocaleUpperCase("tr"))
    .replace(/\b(Ve|İle|Ile)\b/gu, (w) => w.toLocaleLowerCase("tr"));
}

const fmtClock = (epoch) => new Date(epoch * 1000).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });

function haversine(a, b) {
  const R = 6371000, rad = Math.PI / 180;
  const x = (b.lon - a.lon) * rad * Math.cos(((a.lat + b.lat) / 2) * rad);
  const y = (b.lat - a.lat) * rad;
  return Math.hypot(x, y) * R;
}

async function api(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  let data = null;
  try { data = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) throw new Error((data && data.error) || `Sunucu hatası (${response.status})`);
  return data;
}

function toast(message, action) {
  const region = $("#toast");
  const box = el("div", { class: "toast", role: "status" }, message,
    action ? el("button", { type: "button", onclick: () => { action.run(); box.remove(); } }, action.label) : null,
    el("button", { type: "button", "aria-label": "Kapat", onclick: () => box.remove() }, "Tamam"));
  region.replaceChildren(box);
  clearTimeout(toast.timer);
  if (!action) toast.timer = setTimeout(() => box.remove(), 5000);
}

let lastAnnounce = 0;
function announce(text) {
  if (Date.now() - lastAnnounce < 60000) return;
  lastAnnounce = Date.now();
  $("#announcer").textContent = text;
}

// ---------------------------------------------------------------- storage (never required)

const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem("dakik." + key); return v ? JSON.parse(v) : fallback; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem("dakik." + key, JSON.stringify(value)); } catch { /* private mode */ }
  },
};

const favs = {
  list: () => store.get("favs", []),
  has: (code) => favs.list().some((f) => f.code === code),
  toggle(stop) {
    const list = favs.list();
    const i = list.findIndex((f) => f.code === stop.code);
    if (i >= 0) list.splice(i, 1); else list.unshift({ code: stop.code, name: stop.name });
    store.set("favs", list.slice(0, 12));
    return i < 0;
  },
};

// "Torun linki": favourites travel in the link, so a relative can set up the phone.
function importFavsFromLink() {
  const match = location.hash.match(/fav=([\d,]+)/);
  if (!match) return;
  const codes = match[1].split(",").filter(Boolean).slice(0, 12);
  const list = favs.list();
  let added = 0;
  for (const code of codes) {
    if (!list.some((f) => f.code === code)) { list.push({ code, name: "" }); added++; }
  }
  store.set("favs", list);
  history.replaceState(null, "", location.pathname + location.search);
  if (added) toast(`${added} durak favorilerine eklendi.`);
}

function shareLink(url, title) {
  if (navigator.share) {
    navigator.share({ title, url }).catch(() => {});
  } else if (navigator.clipboard) {
    navigator.clipboard.writeText(url).then(() => toast("Bağlantı kopyalandı."), () => toast(url));
  } else {
    toast(url);
  }
}

// ---------------------------------------------------------------- location

const place = {
  current: store.get("loc", null), // {lat, lon, source: "gps" | "map", at}
  set(lat, lon, source) {
    this.current = { lat, lon, source, at: Date.now() };
    store.set("loc", this.current);
    mapApi.then((m) => m && m.showUser(lat, lon, source));
  },
};

function locate({ quiet = false } = {}) {
  return new Promise((resolve) => {
    if (!window.isSecureContext) {
      // Browsers only share location over HTTPS (or on the same computer).
      if (!quiet) toast("Bu bağlantı şifresiz olduğu için telefon konum vermiyor. Haritada bulunduğun yere dokun; yakındaki duraklar gelir.");
      resolve(null);
      return;
    }
    if (!navigator.geolocation) {
      if (!quiet) toast("Bu tarayıcı konum vermiyor. Haritada bir noktaya dokunarak seçebilirsin.");
      resolve(null);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => { place.set(pos.coords.latitude, pos.coords.longitude, "gps"); resolve(place.current); },
      () => {
        if (!quiet) toast("Konum alınamadı. Haritada bir noktaya dokunarak yerini seçebilirsin.");
        resolve(null);
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  });
}

// ---------------------------------------------------------------- time display rules
// From the design review: <5 min a single number, 5-15 number + range, 15-30 range only,
// >30 an approximate clock time. Never "at the stop". Planned trips never count down.

let fetchedAt = Date.now();
const elapsed = () => Math.floor((Date.now() - fetchedAt) / 1000);

function liveDisplay(a) {
  const shift = elapsed();
  const eta = a.eta - shift, low = a.low - shift, high = a.high - shift;
  const age = a.age + shift;
  const min = (s) => Math.max(1, Math.round(s / 60));
  let big, unit = "dk", sub, label;
  if (a.atTerminal && a.departs) {
    // Waiting at the terminal for its timetable departure: say when it leaves and arrives here.
    big = "~" + fmtClock(Date.now() / 1000 + eta); unit = ""; sub = `peronda · ${a.departs}'te kalkar`;
    label = `peronda bekliyor, ${a.departs}'te kalkacak, buraya yaklaşık saat ${big.slice(1)}`;
  } else if (a.atTerminal) {
    big = "Peronda"; unit = ""; sub = "kalkış saati belli değil";
    label = "peronda bekliyor, kalkış saati belli değil";
  } else if (eta <= 150) {
    big = "Geliyor"; unit = ""; sub = "1 dk içinde"; label = "geliyor";
  } else if (eta < 300) {
    big = String(Math.max(1, Math.floor(eta / 60))); sub = a.learned ? "canlı" : "yaklaşık";
    label = `${big} dakika`;
  } else if (eta < 900) {
    big = String(Math.round(eta / 60));
    sub = `${Math.max(1, Math.floor(low / 60))}–${Math.ceil(high / 60)} dk arası`;
    label = `yaklaşık ${big} dakika, ${sub}`;
  } else if (eta < 1800) {
    big = `${Math.max(1, Math.floor(low / 60))}–${Math.ceil(high / 60)}`;
    sub = "tahmini aralık";
    label = `${big} dakika arası`;
  } else {
    big = "~" + fmtClock(Date.now() / 1000 + eta); unit = ""; sub = "uzakta";
    label = `yaklaşık saat ${big.slice(1)}`;
  }
  const stale = a.stale || age > 170;
  if (stale) sub = `son konum ${Math.round(age / 60)} dk önce`;
  return { big, unit, sub, label, stale, word: !unit && !big.startsWith("~") };
}

const livePlates = new Map();

function livePlate(a) {
  const d = liveDisplay(a);
  const plate = el("span", { class: `plate${d.stale ? " stale" : ""}${d.word ? " word" : ""}`, title: "Canlı GPS konumundan tahmin" },
    el("span", { class: "big" }, d.big, d.unit ? el("small", {}, d.unit) : null),
    el("span", { class: "sub" }, d.sub));
  livePlates.set(plate, a);
  return plate;
}

function plannedPlate(p) {
  return el("span", { class: `plate printed${p.cancelled ? " cancelled" : ""}`, title: "Tarifedeki planlı saat" },
    el("span", { class: "big" }, (p.atOrigin ? "" : "~") + p.time),
    el("span", { class: "sub" }, p.cancelled ? "iptal edildi" : p.atOrigin ? "tarife · kalkış" : "tarifeye göre"));
}

function departureLabel(row) {
  const first = row.live[0];
  if (first) return `${row.line}, ${tc(row.towards)} yönü, canlı, ${liveDisplay(first).label}`;
  const p = row.planned[0];
  if (p) return `${row.line}, ${tc(row.towards)} yönü, tarifeye göre ${p.time}${p.cancelled ? ", iptal" : ""}`;
  return `${row.line}, ${tc(row.towards)} yönü, şu an sefer bilgisi yok`;
}

// "Koş / Yürü / Bekle": the uncertainty range turned into the decision people make.
function verdict(row, walkSeconds) {
  const a = row.live.find((x) => !x.stale);
  // Only useful between the door and the stop: not when you're already there (< 2 min).
  if (!a || walkSeconds == null || walkSeconds > 15 * 60 || walkSeconds < 120) return null;
  const shift = elapsed();
  const low = a.low - shift, high = a.high - shift;
  if (low >= walkSeconds + 120) return el("span", { class: "verdict" }, "Yürü, yetişirsin");
  if (high >= walkSeconds) return el("span", { class: "verdict run" }, "Acele et");
  const next = row.live.find((x) => x !== a && x.high - shift >= walkSeconds);
  return el("span", { class: "verdict miss" }, next ? `Bunu kaçırırsın · sonraki ~${Math.round((next.eta - shift) / 60)} dk` : "Bunu kaçırırsın");
}

function departureRow(row, { interactive = false, walkSeconds = null, stopCode = null } = {}) {
  const lead = row.live[0] ? livePlate(row.live[0]) : row.planned[0] ? plannedPlate(row.planned[0]) : el("span", { class: "plate printed" }, el("span", { class: "big" }, "—"), el("span", { class: "sub" }, "sefer yok"));
  const later = [
    ...row.live.slice(1).map((a) => { const d = liveDisplay(a); return d.big + (d.unit ? " dk" : ""); }),
    ...row.planned.slice(row.live.length ? 0 : 1, 3).map((p) => (p.cancelled ? "iptal " : "") + (p.atOrigin ? "" : "~") + p.time),
  ].slice(0, 2);
  // The tag describes what this row's lead time is based on, not the line in general.
  const tagNode = row.live.length ? el("span", { class: "tag live" }, "CANLI") : el("span", { class: "tag planned" }, "TARİFE");
  const body = [
    el("span", { class: "badge" }, row.line),
    el("span", { class: "dep-dest" },
      el("div", { class: "to" }, `→ ${tc(row.towards)}`),
      el("div", { class: "meta" }, tagNode, later.length ? el("span", { class: "later" }, " sonra " + later.join(" · ")) : null),
      verdict(row, walkSeconds)),
    lead,
  ];
  const attrs = { class: "dep", "aria-label": departureLabel(row) };
  if (interactive) {
    return el("li", {}, el("button", { ...attrs, type: "button", onclick: () => go(`/hat/${encodeURIComponent(row.line)}?durak=${stopCode}&yon=${encodeURIComponent(row.towards)}`) }, ...body));
  }
  return el("li", attrs, ...body);
}

// The stop's direction as a pill you cannot miss. IETT labels a stop's side of the road
// as "FROM-TO" (e.g. "YENIKAPI-BAHÇESEHIR" = buses here head to Bahçeşehir); the part
// after the dash is where this side goes. Abbreviations are spelled out.
const PLACE_FIX = { "B.SEHIR": "BAHÇEŞEHİR", "BAHÇESEHIR": "BAHÇEŞEHİR", "BOGAZKÖY": "BOĞAZKÖY", "SONDURAK": "SON DURAK" };
function placeName(raw) {
  const cleaned = raw.trim().toLocaleUpperCase("tr");
  return tc(PLACE_FIX[cleaned] || cleaned.replace(/\./g, ". "));
}
// The arrow points the way buses leave this stop on the (north-up) map, so "to the left"
// on the map shows as an arrow to the left.
function directionArrow(bearing) {
  const node = icon("arrow");
  if (bearing != null) {
    node.style.transform = `rotate(${Math.round(bearing - 90)}deg)`;
    node.title = "Otobüslerin bu duraktan çıkış yönü (haritaya göre)";
  }
  return node;
}

function towardsLine(stop, { withNext = true } = {}) {
  const official = (stop.official || "").trim();
  const parts = official.split(/\s*[-–]\s*/).filter(Boolean);
  const where = parts.length ? placeName(parts[parts.length - 1]) : stop.towards && stop.towards.length ? tc(stop.towards[0]) : null;
  return el("div", { class: "towards" },
    where ? el("span", { class: "dir-pill" }, directionArrow(stop.bearing), `${where} yönü`) : el("span", {}, "Yön bilgisi yok"),
    withNext && stop.next ? el("span", { class: "next-stop" }, `sonraki durak: ${tc(stop.next)}`) : null);
}

function stopCard(board, { walkM = null } = {}) {
  const walkSeconds = walkM != null ? (walkM / 75) * 60 : null;
  const rows = board.rows.filter((r) => r.live.length || r.planned.length).slice(0, 4);
  const hidden = board.rows.length - rows.length;
  return el("a", { class: "card", href: `/durak/${board.stop.code}`, "data-link": true, "aria-label": `${tc(board.stop.name)} durağı` },
    el("div", { class: "card-head" },
      el("div", { class: "titles" }, el("h3", { class: "stop-name" }, tc(board.stop.name)), towardsLine(board.stop, { withNext: false })),
      walkM != null ? el("div", { class: "walk" }, el("b", {}, `${Math.max(1, Math.round(walkM / 75))} dk`), `${walkM} m yürü`) : null),
    rows.length
      ? el("ul", { class: "deps" }, rows.map((r) => departureRow(r, { walkSeconds: r === rows.find((x) => x.live.length) ? walkSeconds : null })))
      : el("div", { class: "card-more" }, "Şu an bu duraktan geçecek sefer görünmüyor."),
    hidden > 0 ? el("span", { class: "card-more" }, `+${hidden} hat daha · durağı aç`) : null);
}

// ---------------------------------------------------------------- map (loaded after the list)

let resolveMap;
const mapApi = new Promise((r) => { resolveMap = r; });
async function loadMap() {
  try {
    const mod = await import("/map.js");
    const m = await mod.createMap($("#map"), {
      center: place.current ? [place.current.lon, place.current.lat] : [28.979, 41.03],
      zoom: place.current ? 15 : 10.5,
      onStop: (code) => go(`/durak/${code}`),
      onPick: (lat, lon) => {
        if (route.name === "home") { place.set(lat, lon, "map"); render(); toast("Bu noktaya göre yakındaki duraklar gösteriliyor."); }
      },
    });
    $("#map-placeholder").remove();
    if (place.current) m.showUser(place.current.lat, place.current.lon, place.current.source);
    resolveMap(m);
  } catch (err) {
    $("#map-placeholder").textContent = "Harita yüklenemedi. Liste çalışmaya devam ediyor.";
    console.error(err);
    resolveMap(null);
  }
}

// ---------------------------------------------------------------- router

const route = { name: "", params: {}, query: new URLSearchParams() };
let timers = [];
const clearTimers = () => { timers.forEach(clearTimeout); timers = []; };
function every(seconds, fn) {
  const tick = async () => {
    if (document.hidden) { timers.push(setTimeout(tick, 5000)); return; }
    const next = await fn();
    timers.push(setTimeout(tick, (next || seconds) * 1000));
  };
  timers.push(setTimeout(tick, seconds * 1000));
}

function parseRoute() {
  const path = location.pathname;
  route.query = new URLSearchParams(location.search);
  let m;
  if ((m = path.match(/^\/durak\/(\d+)/))) Object.assign(route, { name: "stop", params: { code: m[1] } });
  else if ((m = path.match(/^\/hat\/([^/]+)/))) Object.assign(route, { name: "line", params: { code: decodeURIComponent(m[1]) } });
  else if (path === "/ara") Object.assign(route, { name: "search", params: {} });
  else if (path === "/git") Object.assign(route, { name: "trip", params: {} });
  else if (path === "/favoriler") Object.assign(route, { name: "favs", params: {} });
  else if (path === "/harita") Object.assign(route, { name: "map", params: {} });
  else if (path === "/hatlar") Object.assign(route, { name: "lines", params: {} });
  else if (path === "/dogruluk") Object.assign(route, { name: "accuracy", params: {} });
  else if (path === "/kaynaklar") Object.assign(route, { name: "sources", params: {} });
  else Object.assign(route, { name: "home", params: {} });
}

function go(url, { replace = false } = {}) {
  if (replace) history.replaceState(null, "", url); else history.pushState(null, "", url);
  render();
}

function render() {
  parseRoute();
  clearTimers();
  const draw = () => {
    const screens = { home: homeScreen, stop: stopScreen, line: lineScreen, search: searchScreen, trip: tripScreen, favs: favsScreen, map: mapScreen, lines: linesScreen, accuracy: accuracyScreen, sources: sourcesScreen };
    const fullMap = route.name === "map";
    // Pages that are lists, not places, get the whole screen (no map strip).
    $(".app").classList.toggle("nomap", ["search", "favs", "lines", "accuracy"].includes(route.name));
    $("#mapwrap").classList.toggle("full", fullMap);
    mapApi.then((m) => m && m.resize());
    const tab = { home: "home", stop: "home", map: "home", search: "search", trip: "search", line: "lines", lines: "lines", accuracy: "lines", favs: "favs" }[route.name];
    for (const a of document.querySelectorAll(".tabbar a")) {
      if (a.dataset.tab === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    }
    screens[route.name]();
    view.scrollTop = 0;
    if (route.name !== "home") window.scrollTo({ top: 0 });
  };
  if (document.startViewTransition && !reduceMotion) document.startViewTransition(draw); else draw();
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-link]");
  if (!link || event.metaKey || event.ctrlKey || event.shiftKey) return;
  event.preventDefault();
  go(link.getAttribute("href"));
});
window.addEventListener("popstate", render);

function backButton(label = "Geri") {
  return el("button", { class: "back", type: "button", onclick: () => (history.length > 1 ? history.back() : go("/")) }, icon("back"), label);
}

function searchEntry() {
  return el("a", { class: "search", href: "/ara", "data-link": true }, icon("search"), el("span", {}, "Nereye gidiyorsun?"));
}

function errorBox(err, retry) {
  return el("div", { class: "empty", role: "alert" }, el("strong", {}, "Bilgi alınamadı"), err.message, " ",
    retry ? el("button", { class: "icon-btn", type: "button", onclick: retry, style: "margin-top:10px" }, "Tekrar dene") : null);
}

// ---------------------------------------------------------------- home

async function homeScreen() {
  const nearSection = el("section", { "aria-labelledby": "near-title" });
  const here0 = place.current;
  view.replaceChildren(el("div", { class: "screen" },
    el("h1", { class: "page-title" }, "Duraklar"),
    el("p", { class: "page-sub" }, here0 ? (here0.source === "gps" ? "Bulunduğun yerin çevresi" : "Haritada seçtiğin noktanın çevresi · haritaya dokunup değiştir") : "Konumunu paylaş ya da haritaya dokun"),
    nearSection,
    el("p", { class: "footer-note" },
      "Canlı konumlar İETT'den yaklaşık 1–2 dakika gecikmeyle gelir; süreler bu yüzden aralıkla gösterilir. ",
      el("b", {}, "CANLI"), " etiketli satırlar otobüsün GPS konumundan, ", el("b", {}, "TARİFE"), " etiketliler planlı saatlerdendir. ",
      "Kaynak: İBB Açık Veri Portalı (İBB Açık Veri Lisansı). Dakik resmi bir İETT/İBB uygulaması değildir. ",
      el("a", { href: "/kaynaklar", "data-link": true }, "Veri kaynakları ve lisanslar"))));

  mapApi.then((m) => m && m.clearFocus());

  const loadNearby = async () => {
    const here = place.current;
    if (!here) {
      nearSection.replaceChildren(el("h2", { class: "section-title", id: "near-title" }, "Yakınındaki duraklar"),
        el("div", { class: "empty" }, el("strong", {}, "Nerede olduğunu bilmiyoruz"),
          "Yakındaki durakları görmek için konumuna izin ver ya da haritada bir noktaya dokun.",
          el("div", { class: "actions" }, el("button", { class: "icon-btn", type: "button", onclick: async () => { if (await locate()) render(); } }, "Konumumu kullan"))));
      return 60;
    }
    if (!nearSection.childElementCount) nearSection.replaceChildren(el("h2", { class: "section-title", id: "near-title" }, "Yakınındaki duraklar"), el("div", { class: "skeleton" }), el("div", { class: "skeleton" }));
    try {
      const data = await api(`/api/nearby?lat=${here.lat.toFixed(5)}&lon=${here.lon.toFixed(5)}`);
      fetchedAt = Date.now();
      nearSection.replaceChildren(
        el("h2", { class: "section-title", id: "near-title" }, `${data.stops.length} durak, 700 m içinde`),
        ...(data.stops.length ? data.stops.map((b) => stopCard(b, { walkM: b.distanceM })) : [el("div", { class: "empty" }, el("strong", {}, "Yakında durak yok"), "700 metre içinde otobüs durağı bulunamadı.")]));
      mapApi.then((m) => m && m.showStops(data.stops.map((b) => b.stop)));
      nearbyLines = [...new Map(data.stops.flatMap((b) => b.rows.map((r) => [r.line, { code: r.line, name: r.lineName, live: r.live.length > 0 }]))).values()];
      loadParatransit(here);
      return data.stops[0] ? data.stops[0].refreshIn : 60;
    } catch (err) {
      nearSection.replaceChildren(el("h2", { class: "section-title", id: "near-title" }, "Yakınındaki duraklar"), errorBox(err, () => loadNearby()));
      return 30;
    }
  };

  // Dolmuş and minibüs: routes only (İBB publishes no times or live positions for them).
  const paraSection = el("section", { "aria-labelledby": "para-title" });
  nearSection.after(paraSection);
  const loadParatransit = async (here) => {
    const data = await api(`/api/paratransit?lat=${here.lat.toFixed(5)}&lon=${here.lon.toFixed(5)}`).catch(() => ({ routes: [] }));
    if (!data.routes.length) { paraSection.replaceChildren(); return; }
    paraSection.replaceChildren(
      el("h2", { class: "section-title", id: "para-title" }, "Yakından geçen dolmuş ve minibüsler"),
      el("div", { class: "card" }, el("ul", { class: "deps" }, data.routes.map((r) =>
        el("li", {}, el("button", { class: "dep", type: "button", onclick: () => showParatransit(r) },
          el("span", { class: "badge outline" }, r.code || "—"),
          el("span", { class: "dep-dest" }, el("div", { class: "to" }, tc(r.name)),
            el("div", { class: "meta" }, el("span", { class: "tag planned" }, r.kindLabel.toLocaleUpperCase("tr")), " ", serviceText(r.service), ` · ${r.distanceM} m uzakta`)),
          el("span", { class: "r-side", html: ICONS.arrow, style: "width:20px" })))))),
      el("p", { class: "note" }, "Dolmuş ve minibüsler sabit saatle değil, genelde dolunca kalkar; canlı konumları yayımlanmıyor. Sıklıklar İBB'nin 2024 tarihli verisinden, değişmiş olabilir. Dokununca güzergah haritada çizilir."));
  };

  const refresh = async () => loadNearby();
  const next = await refresh();
  every(next, refresh);
}

// "Genelde her 15 dk'da bir": typical headway from İBB's 2024 data, never a countdown.
function serviceText(service) {
  if (!service) return "sıklık bilgisi yok";
  if (service.every) return `genelde her ${service.every} dk'da bir · ${service.from}–${service.to}`;
  if (service.nextStart) return `şu an sefer yok · ${service.nextStart}'de başlar`;
  return `şu an sefer yok · ${service.from}–${service.to} arası çalışır`;
}

async function showParatransit(r) {
  try {
    const route = await api(`/api/paratransit/${r.key}`);
    const m = await mapApi;
    if (m) { m.showRoute(route.parts); window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" }); }
    toast(`${r.kindLabel} ${route.code}: ${tc(route.name)} · ${serviceText(route.service)}. Güzergah haritada.`);
  } catch (err) {
    toast("Güzergah alınamadı.");
  }
}

// ---------------------------------------------------------------- lines tab

let nearbyLines = [];

function lineRow(l, side) {
  return el("a", { class: "result", href: `/hat/${encodeURIComponent(l.code)}`, "data-link": true },
    el("span", { class: "badge" }, l.code),
    el("span", {}, el("span", { class: "r-title" }, tc(l.name) || l.code)),
    el("span", { class: "r-side" }, side || ""));
}

async function linesScreen() {
  const input = el("input", { type: "search", placeholder: "Hat kodu ya da adı: 146T, Kadıköy…", "aria-label": "Hat ara", autocomplete: "off" });
  const results = el("div", {});
  const lists = el("div", {});
  view.replaceChildren(el("div", { class: "screen" },
    el("h1", { class: "page-title" }, "Hatlar"),
    el("label", { class: "search" }, icon("search"), input),
    results,
    el("a", { class: "card", href: "/dogruluk", "data-link": true, style: "padding:16px;display:flex;align-items:center;gap:12px;margin-top:14px" },
      el("span", { style: "flex:1" }, el("b", {}, "Tahminlerimiz ne kadar tutuyor?"), el("div", { class: "note", style: "margin:2px 0 0" }, "Son 24 saatin gerçek gelişleriyle ölçüldü")),
      el("span", { html: ICONS.arrow, style: "width:22px;display:inline-flex" })),
    el("a", { class: "card", href: "/kaynaklar", "data-link": true, style: "padding:16px;display:flex;align-items:center;gap:12px;margin-top:10px" },
      el("span", { style: "flex:1" }, el("b", {}, "Veri kaynakları ve lisanslar"), el("div", { class: "note", style: "margin:2px 0 0" }, "Veriler nereden geliyor, nasıl işleniyor")),
      el("span", { html: ICONS.arrow, style: "width:22px;display:inline-flex" })),
    lists));

  let seq = 0;
  input.addEventListener("input", () => {
    clearTimeout(input._t);
    input._t = setTimeout(async () => {
      const q = input.value.trim(), mine = ++seq;
      if (q.length < 1) { results.replaceChildren(); return; }
      const mq = markerQuery(q);
      const data = await api(`/api/search?q=${encodeURIComponent(mq ? mq.line : q)}`).catch(() => ({ lines: [] }));
      if (mine !== seq) return;
      const rows = [...(mq ? [markerRow(mq)] : []), ...data.lines.map((l) => lineRow(l))];
      results.replaceChildren(...(rows.length ? rows : [el("p", { class: "note" }, "Bu adla hat bulunamadı.")]));
    }, 200);
  });

  const cov = await api("/api/coverage").catch(() => ({ lines: [], totalLines: 0 }));
  lists.replaceChildren(...[
    nearbyLines.length ? el("h2", { class: "section-title" }, "Yakınındaki hatlar") : null,
    ...nearbyLines.map((l) => lineRow(l, l.live ? "canlı" : "tarife")),
    el("h2", { class: "section-title" }, `Şu an canlı izlenenler · ${cov.lines.length}/${cov.totalLines} hat`),
    el("p", { class: "note" }, "İETT'nin saatlik istek sınırı yüzünden hatlar sırayla izlemeye ekleniyor; açtığın hatlar öne alınır."),
    ...cov.lines.slice(0, 40).map((l) => lineRow(l, `${l.buses} otobüs`)),
  ].filter(Boolean));
}

// ---------------------------------------------------------------- accuracy

// ---------------------------------------------------------------- sources

const SOURCES = [
  { title: "Otobüs konumları, hatlar, duraklar, güzergahlar, tarifeler, duyurular",
    by: "İETT web servisleri · İBB Açık Veri Portalı", license: "İBB Açık Veri Lisansı", url: "https://data.ibb.gov.tr/license",
    note: "Dakik bu veriyi işler: konumlar yola oturtulur, yolundan çıkmış araçlar gizlenir, otobüsler iki konum arasında yol boyunca tahmini ilerletilir. Varış süreleri İETT'nin değil, Dakik'in kendi tahminidir." },
  { title: "Dolmuş ve minibüs güzergahları",
    by: "İBB Açık Veri Portalı", license: "İBB Açık Veri Lisansı", url: "https://data.ibb.gov.tr/license",
    note: "Sefer sıklıkları İBB'nin 2024'e kadar geçerli eski GTFS verisinden; güncel olmayabilir." },
  { title: "Harita", by: "© OpenStreetMap katkıcıları · OpenMapTiles · OpenFreeMap", license: "ODbL", url: "https://www.openstreetmap.org/copyright",
    note: "Harita çizimi MapLibre GL JS (BSD-3). Renkler Dakik'e göre değiştirildi." },
  { title: "Adres ve yer arama", by: "Photon (Komoot) · © OpenStreetMap katkıcıları", license: "ODbL", url: "https://www.openstreetmap.org/copyright", note: "" },
  { title: "Yazı tipi", by: "Onest", license: "SIL Open Font License", url: "https://openfontlicense.org", note: "" },
];

function sourcesScreen() {
  view.replaceChildren(el("div", { class: "screen" },
    el("div", { class: "screen-head" }, backButton(), el("h1", { class: "screen-title" }, "Veri kaynakları")),
    el("p", { class: "page-sub" }, "Dakik açık verilerle çalışır. Kaynak: İBB Açık Veri Portalı."),
    el("section", { class: "card group" },
      ...SOURCES.map((x) => el("div", { class: "result", style: "display:block" },
        el("div", { class: "r-title" }, x.title),
        el("div", { class: "r-sub" }, x.by, " · ", el("a", { href: x.url, target: "_blank", rel: "noopener" }, x.license)),
        x.note ? el("div", { class: "note", style: "margin:4px 0 0" }, x.note) : null))),
    el("p", { class: "footer-note" },
      "Dakik resmi bir İETT veya İBB uygulaması değildir; İETT ve İBB bu uygulamayı onaylamış ya da desteklemiş değildir. ",
      "İETT'ye saatte 100 istek sınırına uyularak bağlanılır; uygulamayı kullananlar İETT'ye değil Dakik sunucusuna bağlanır.")));
  mapApi.then((m) => m && m.clearFocus());
}

async function accuracyScreen() {
  const box = el("div", { class: "screen" }, el("div", { class: "screen-head" }, backButton()), el("div", { class: "skeleton" }));
  view.replaceChildren(box);
  const data = await api("/api/accuracy").catch((err) => ({ ready: false, message: err.message }));
  const head = el("div", { class: "screen-head" }, backButton(), el("h1", { class: "screen-title" }, "Tahminlerimiz ne kadar tutuyor?"),
    el("p", { class: "screen-sub" }, "Her gün, son 24 saatte verdiğimiz tahminleri otobüslerin GPS'ten çıkan gerçek geliş zamanlarıyla karşılaştırıyoruz. İyi ve kötü sonuçlar olduğu gibi."));
  if (!data.ready) { box.replaceChildren(head, el("div", { class: "empty" }, data.message)); return; }
  const o = data.overall;
  box.replaceChildren(head,
    el("div", { class: "stat-row" },
      el("div", { class: "stat" }, el("b", {}, `${o.meanAbsMin.toFixed(1).replace(".", ",")} dk`), el("span", {}, "ortalama sapma")),
      el("div", { class: "stat" }, el("b", {}, `%${o.within2Pct}`), el("span", {}, "2 dk içinde tuttu")),
      el("div", { class: "stat" }, el("b", {}, `${o.biasMin > 0 ? "+" : ""}${o.biasMin.toFixed(1).replace(".", ",")}`), el("span", {}, o.biasMin < 0 ? "dk erken söylüyoruz" : "dk geç söylüyoruz"))),
    el("h2", { class: "section-title" }, "Otobüs ne kadar uzaktayken?"),
    el("div", { class: "card", style: "padding:6px 14px" }, data.horizons.map((h) =>
      el("div", { style: "padding:10px 0;border-bottom:1px solid var(--rule)" },
        el("div", { style: "display:flex;justify-content:space-between" }, el("b", {}, `${h.label} sonra gelecek`), el("span", {}, `%${h.within2Pct} isabet · ±${h.meanAbsMin.toFixed(1).replace(".", ",")} dk`)),
        el("div", { class: "bar" }, el("i", { style: `width:${h.within2Pct}%` }))))),
    el("h2", { class: "section-title" }, "Hat hat"),
    el("table", { class: "acc" }, el("thead", {}, el("tr", {}, el("th", {}, "Hat"), el("th", {}, "Ort. sapma"), el("th", {}, "2 dk içinde"), el("th", {}, "Ölçüm"))),
      el("tbody", {}, data.lines.map((l) => el("tr", {}, el("td", {}, el("span", { class: "badge" }, l.line)),
        el("td", { class: "num" }, `${l.meanAbsMin.toFixed(1).replace(".", ",")} dk`), el("td", { class: "num" }, `%${l.within2Pct}`), el("td", {}, l.n.toLocaleString("tr-TR")))))),
    el("p", { class: "note" }, `Dönem: ${data.window}. Ölçülen hatlar, tüm geçmişi tutulan inceleme hatlarıdır; diğer hatların süreleri tarife hızına dayanır ve daha kabadır.`));
}

// ---------------------------------------------------------------- favourites

async function favsScreen() {
  const box = el("div", { class: "screen" });
  view.replaceChildren(box);
  const load = async () => {
    const stops = favs.list(), lines = saved.lines(), pins = saved.pins(), places = saved.places();
    const boards = await Promise.all(stops.map((f) => api(`/api/stop/${f.code}`).catch(() => null)));
    fetchedAt = Date.now();
    const here = place.current;
    const slotRows = SLOTS.map((slot) => {
      const p = places[slot.id];
      return el("div", { class: "result-wrap" },
        el("button", { class: "result", type: "button", onclick: () => go(p ? tripUrl(p) : `/ara?ayarla=${slot.id}`) },
          el("span", { class: "icon" }, icon("place")),
          el("span", {}, el("span", { class: "r-title" }, slot.label), el("div", { class: "r-sub" }, p ? `${tc(p.name)} · dokun: yol tarifi` : "Ayarlanmadı · dokun ve ara")),
          el("span", { class: "r-side", html: ICONS.arrow, style: "width:20px" })),
        p ? el("button", { class: "pin-btn text", type: "button", onclick: () => go(`/ara?ayarla=${slot.id}`) }, "Değiştir") : null);
    });
    box.replaceChildren(
      el("div", { class: "title-row" }, el("h1", { class: "page-title" }, "Favoriler"),
        stops.length ? el("button", { class: "icon-btn", type: "button", onclick: () => shareLink(`${location.origin}/#fav=${stops.map((f) => f.code).join(",")}`, "Dakik durakları") }, icon("share"), "Paylaş") : null),
      el("h2", { class: "section-title" }, "Yerler"),
      el("div", { class: "card group" }, ...slotRows, ...pins.map((p) => placeRow(p, () => go(tripUrl(p))))),
      el("h2", { class: "section-title" }, "Duraklar"),
      ...(boards.filter(Boolean).length
        ? boards.filter(Boolean).map((b) => stopCard(b, { walkM: here ? Math.round(haversine(here, b.stop)) : null }))
        : [el("div", { class: "empty" }, "Bir durağı açıp “Favorilere ekle”ye dokun; burada canlı süreleriyle görünür.")]),
      el("h2", { class: "section-title" }, "Hatlar"),
      lines.length
        ? el("div", { class: "card group" }, ...lines.map((l) => resultRow("line", l.code, tc(l.name), null, () => go(`/hat/${encodeURIComponent(l.code)}`),
            pinButton(true, () => saved.toggleLine(l), ["Hattı favorilere ekle", "Hattı favorilerden çıkar"]))))
        : el("div", { class: "empty" }, "Bir hattı açıp yıldızına dokun; burada listelenir."));
    return Math.min(60, ...boards.filter(Boolean).map((b) => b.refreshIn));
  };
  const next = await load();
  every(next, load);
}

// Tap a line to see only its buses, in the list and on the map.
// "Sadece canlı": hide timetable guesses, show only buses whose GPS is reporting now.
function lineChips(board, active, onPick, onlyLive, onLive) {
  const lines = [...new Set(board.rows.map((r) => r.line))];
  return el("div", { class: "chips", role: "group", "aria-label": "Neyi göster" },
    el("button", { type: "button", class: "fchip", "aria-pressed": String(onlyLive), onclick: () => onLive(!onlyLive) }, "Sadece canlı"),
    lines.length >= 2 ? el("button", { type: "button", class: "fchip", "aria-pressed": String(!active), onclick: () => onPick(null) }, "Tüm hatlar") : null,
    ...(lines.length >= 2 ? lines : []).map((l) => el("button", { type: "button", class: "fchip", "aria-pressed": String(active === l), onclick: () => onPick(active === l ? null : l) }, l)));
}

// ---------------------------------------------------------------- full map

function mapScreen() {
  view.replaceChildren();
  mapApi.then((m) => m && m.clearFocus());
}

// ---------------------------------------------------------------- stop

async function stopScreen() {
  const code = route.params.code;
  const box = el("div", { class: "screen" }, el("div", { class: "screen-head" }, backButton()), el("div", { class: "skeleton" }), el("div", { class: "skeleton" }));
  view.replaceChildren(box);
  let filterLine = route.query.get("hat");
  let onlyLive = store.get("onlyLive", false);

  const load = async () => {
    let board;
    try {
      board = await api(`/api/stop/${code}`);
    } catch (err) {
      box.replaceChildren(el("div", { class: "screen-head" }, backButton()), errorBox(err, load));
      return 30;
    }
    fetchedAt = Date.now();
    const stop = board.stop;
    const isFav = favs.has(code);
    const favBtn = el("button", { class: "icon-btn", type: "button", "aria-pressed": String(isFav), onclick: () => {
      const on = favs.toggle(stop);
      favBtn.setAttribute("aria-pressed", String(on));
      favBtn.replaceChildren(icon(on ? "starOn" : "star"), on ? "Favoride" : "Favorilere ekle");
      toast(on ? "Favorilere eklendi. Ana sayfada en üstte görünecek." : "Favorilerden çıkarıldı.");
    } }, icon(isFav ? "starOn" : "star"), isFav ? "Favoride" : "Favorilere ekle");

    const here = place.current;
    const walkM = here ? Math.round(haversine(here, stop)) : null;
    const live = board.coverage.live, total = board.coverage.total;

    box.replaceChildren(
      el("div", { class: "screen-head" },
        backButton(),
        el("h1", { class: "screen-title" }, tc(stop.name)),
        el("p", { class: "screen-sub" }, towardsLine(stop)),
        el("p", { class: "screen-sub" }, [tc(stop.district), walkM != null ? `${Math.max(1, Math.round(walkM / 75))} dk yürüme (${walkM} m)` : null, stop.smart ? "Akıllı durak" : null].filter(Boolean).join(" · ")),
        el("div", { class: "actions" },
          favBtn,
          board.opposite ? el("a", { class: "icon-btn", href: `/durak/${board.opposite.code}`, "data-link": true }, icon("swap"), "Karşı yöndeki durak") : null),
        el("p", { class: `coverage${live ? "" : " none"}` },
          live ? `Bu duraktaki ${total} hattın ${live} tanesi canlı izleniyor. Diğerleri tarifeye göre gösterilir.`
               : "Bu duraktaki hatlar şu an canlı izlenmiyor; saatler tarifeye göre. İzleme kapsamı her gün genişliyor.")),
      lineChips(board, filterLine, (l) => { filterLine = l; load(); }, onlyLive, (on) => { onlyLive = on; store.set("onlyLive", on); load(); }),
      el("section", { class: "card", "aria-label": "Gelecek otobüsler" },
        board.rows.length ? el("ul", { class: "deps" }, (() => {
          const shown = new Set(); // One alert per line, under its first row.
          const rows = board.rows.filter((r) => !filterLine || r.line === filterLine)
            .map((r) => (onlyLive ? { ...r, planned: [] } : r));
          const active = rows.filter((r) => r.live.length || r.planned.length);
          const idle = [...new Set(rows.filter((r) => !r.live.length && !r.planned.length).map((r) => r.line))]
            .filter((l) => !active.some((r) => r.line === l));
          const firstLive = active.find((r) => r.live.length);
          const items = active.flatMap((r) => {
            const alerts = shown.has(r.line) ? [] : currentAlerts(r.alerts).slice(0, 2);
            shown.add(r.line);
            return [
              departureRow(r, { interactive: true, walkSeconds: r === firstLive && walkM != null ? (walkM / 75) * 60 : null, stopCode: code }),
              ...alerts.map((a) => el("li", {}, alertBox(a, r.line))),
            ];
          });
          if (onlyLive && !active.length) items.push(el("li", { class: "idle-lines" }, "Şu an bu durağa gelen, canlı konumu görünen otobüs yok."));
          if (idle.length) items.push(el("li", { class: "idle-lines" }, `${onlyLive ? "Canlı otobüsü görünmeyen" : "Şu an sefer görünmeyen"} hatlar: ${idle.join(", ")}`));
          return items;
        })()) : el("div", { class: "card-more" }, "Bu duraktan geçen hat bulunamadı.")),
      el("p", { class: "note" }, `Güncellendi ${fmtClock(board.generatedAt)}.`),
      el("div", { class: "actions", style: "margin-top:4px" },
        "speechSynthesis" in window ? el("button", { class: "icon-btn", type: "button", onclick: () => speakBoard(board) }, icon("speak"), "Sesli oku") : null,
        el("button", { class: "icon-btn", type: "button", onclick: () => shareLink(`${location.origin}/durak/${code}`, `${tc(stop.name)} durağı`) }, icon("share"), "Paylaş")));

    const first = board.rows.find((r) => r.live.length);
    if (first) announce(departureLabel(first));
    mapApi.then((m) => m && m.focusStop(stop, board.opposite, filterLine ? [filterLine] : board.rows.map((r) => r.line)));
    return board.refreshIn;
  };
  const next = await load();
  every(next, load);
}

// Cancelled trips whose time has passed are history, not news.
function currentAlerts(alerts) {
  const now = new Date();
  const nowMin = now.getHours() * 60 + now.getMinutes();
  return alerts.filter((a) => {
    if (a.kind !== "cancel" || !a.cancelled.length) return true;
    return a.cancelled.some((t) => {
      const [h, m] = t.split(":").map(Number);
      return h * 60 + m >= nowMin - 5;
    });
  });
}

function alertBox(a, line) {
  return el("div", { class: "alert" }, icon("warn"),
    el("details", {}, el("summary", {},
      a.kind === "cancel" ? `${line}: ${a.cancelled.join(", ")} seferi iptal`
        : a.kind === "thin" ? `${line}: canlı görünen otobüs az (${a.now}, normalde ~${a.usual})`
        : `${line}: Duyuru${a.recorded ? " · " + a.recorded : ""}`),
      el("div", {}, a.text)));
}

function speakBoard(board) {
  const parts = [`${tc(board.stop.name)} durağı.`];
  for (const row of board.rows.slice(0, 4)) parts.push(departureLabel(row) + ".");
  const utterance = new SpeechSynthesisUtterance(parts.join(" "));
  utterance.lang = "tr-TR";
  utterance.rate = 0.95;
  speechSynthesis.cancel();
  speechSynthesis.speak(utterance);
}

// ---------------------------------------------------------------- line

const ROW_H = 52;

async function lineScreen() {
  const code = route.params.code;
  const myStop = route.query.get("durak");
  const wantTowards = route.query.get("yon");
  const box = el("div", { class: "screen" }, el("div", { class: "screen-head" }, backButton()), el("div", { class: "skeleton" }));
  view.replaceChildren(box);
  let active = null;
  let tab = "stops";
  let data = null;

  const draw = () => {
    const dirs = data.directions;
    if (!active) {
      active = (wantTowards && dirs.find((d) => d.towards === wantTowards)) || (myStop && dirs.find((d) => d.stops.some((s) => s.code === myStop))) || dirs[0];
      if (active) active = active.direction;
    }
    const dir = dirs.find((d) => d.direction === active) || dirs[0];
    const seg = dirs.length > 1 ? el("div", { class: "segmented", role: "group", "aria-label": "Yön" },
      dirs.map((d) => el("button", { type: "button", "aria-pressed": String(d.direction === active), onclick: () => { active = d.direction; draw(); } }, "→ " + tc(d.towards)))) : null;
    const tabs = el("div", { class: "tabs", role: "tablist" },
      el("button", { role: "tab", type: "button", "aria-selected": String(tab === "stops"), onclick: () => { tab = "stops"; draw(); } }, "Duraklar"),
      el("button", { role: "tab", type: "button", "aria-selected": String(tab === "times"), onclick: () => { tab = "times"; draw(); } }, "Saatler"));

    box.replaceChildren(
      el("div", { class: "screen-head" },
        backButton(),
        el("div", { style: "display:flex;align-items:center;gap:12px;margin-top:6px" },
          el("span", { class: "badge big" }, data.line),
          pinButton(saved.hasLine(data.line), () => saved.toggleLine({ code: data.line, name: data.name }), ["Hattı favorilere ekle", "Hattı favorilerden çıkar"]),
          el("div", {}, el("h1", { class: "screen-title", style: "font-size:1.25rem" }, tc(data.name)),
            el("p", { class: "screen-sub", style: "margin-top:2px" },
              data.coverage === "live" ? el("span", { class: "tag live" }, "CANLI") : el("span", { class: "tag planned" }, "TARİFE"), " ",
              data.coverage === "live" ? `${data.buses.filter((b) => b.direction).length} otobüs izleniyor` : "Bu hat şu an canlı izlenmiyor")))),
      ...currentAlerts(data.alerts).map((a) => el("div", { class: "card", style: "overflow:hidden" }, alertBox(a, data.line))),
      variantPicker(data, code, myStop),
      data.routeCode ? null : seg,
      tabs,
      tab === "stops" ? timeline(dir, data, myStop) : timetable(data, dir),
      el("p", { class: "note" }, `Güncellendi ${fmtClock(data.generatedAt)}.`));

    mapApi.then((m) => m && m.showLine(dir, data.line, myStop, data.buses.filter((b) => b.direction === dir.direction)));
    if (tab === "stops" && myStop) {
      const target = box.querySelector(`[data-stop="${myStop}"]`);
      if (target) target.scrollIntoView({ block: "center", behavior: reduceMotion ? "auto" : "smooth" });
    }
  };

  const load = async () => {
    try {
      data = await api(`/api/line/${encodeURIComponent(code)}${route.query.get("rota") ? `?rota=${encodeURIComponent(route.query.get("rota"))}` : ""}`);
    } catch (err) {
      box.replaceChildren(el("div", { class: "screen-head" }, backButton()), errorBox(err, load));
      return 30;
    }
    fetchedAt = Date.now();
    const wanted = route.query.get("isaret");
    if (wanted && !data.routeCode) {
      const v = (data.variants || []).find((x) => x.marker === wanted);
      if (v) { go(`/hat/${encodeURIComponent(code)}?rota=${encodeURIComponent(v.routeCode)}`, { replace: true }); return 60; }
      toast(`${code} hattında ${wanted} işaretli güzergah bulunamadı; ana güzergah gösteriliyor.`);
    }
    draw();
    return data.refreshIn;
  };
  const next = await load();
  every(next, load);
}

// Every route of the line, like "142-2": a variant can take a completely different road.
function variantPicker(data, code, myStop) {
  const variants = data.variants || [];
  if (variants.length <= 2) return null;
  const base = `/hat/${encodeURIComponent(code)}${myStop ? `?durak=${myStop}&` : "?"}`;
  const label = (v) => `${tc(v.origin)} → ${tc(v.towards)}`;
  return el("details", { class: "variants", open: data.routeCode ? true : null },
    el("summary", {}, data.routeCode ? `Güzergah: ${label(variants.find((v) => v.routeCode === data.routeCode) || variants[0])}` : `Bu hattın ${variants.length} güzergahı var · seç`),
    el("div", { class: "card group" },
      el("a", { class: "result", href: base.slice(0, -1), "data-link": true, "aria-current": data.routeCode ? null : "true" },
        el("span", { class: "badge" }, code), el("span", {}, el("span", { class: "r-title" }, "Ana güzergah"), el("div", { class: "r-sub" }, "İki yön, her zamanki yol")),
        el("span", { class: "r-side", html: ICONS.arrow, style: "width:20px" })),
      ...variants.filter((v) => !v.isMain).map((v) =>
        el("a", { class: "result", href: `${base}rota=${encodeURIComponent(v.routeCode)}`, "data-link": true, "aria-current": v.routeCode === data.routeCode ? "true" : null },
          // IETT's own marker, as printed on its timetables: "142 (-2)". No invented numbers.
          el("span", { class: "badge" }, v.marker ? `${code} ${v.marker}` : code),
          el("span", {}, el("span", { class: "r-title" }, label(v)), el("div", { class: "r-sub" }, `${v.marker ? "" : "işaretsiz varyant · "}${v.stops} durak · bugün ${v.tripsToday ? v.tripsToday + " sefer" : "sefer yok"}`)),
          el("span", { class: "r-side", html: ICONS.arrow, style: "width:20px" })))));
}

function timeline(dir, data, myStop) {
  const buses = data.buses.filter((b) => b.direction === dir.direction && b.position != null);
  const list = el("ol", { class: "timeline", "aria-label": `${tc(dir.towards)} yönündeki duraklar` },
    dir.stops.map((s, i) => el("li", {
      class: `tl-stop${i === 0 || i === dir.stops.length - 1 ? " terminal" : ""}${s.code === myStop ? " mine" : ""}`,
      "data-stop": s.code, style: `height:${ROW_H}px`,
    }, el("span", { class: "dot", "aria-hidden": "true" }),
      el("button", { type: "button", onclick: () => go(`/durak/${s.code}`) }, tc(s.name), s.code === myStop ? el("span", { class: "eta" }, "Senin durağın") : null))));
  for (const b of buses) {
    const top = b.position * ROW_H + ROW_H / 2;
    list.append(
      el("span", { class: `tl-bus${b.stale ? " stale" : ""}`, style: `top:${top}px`, title: `${b.kapino} · ${Math.round(b.age / 60)} dk önceki konum`, html: ICONS.bus }),
      el("span", { class: "tl-bus-label", style: `top:${top}px` }, b.stale ? `${b.kapino} · sinyal zayıf` : `${b.kapino} · ${b.age < 60 ? "az önce" : Math.round(b.age / 60) + " dk önce"}`));
  }
  if (!buses.length) {
    return el("div", {}, el("p", { class: "coverage none" }, data.coverage === "live" ? "Bu yönde şu an canlı otobüs görünmüyor." : "Bu hat canlı izlenmediği için otobüsler çizgide gösterilemiyor."), list);
  }
  return list;
}

function timetable(data, dir) {
  const times = (data.timetable && data.timetable[dir.direction]) || [];
  if (!times.length) return el("div", { class: "empty" }, el("strong", {}, "Tarife alınamadı"), "Bu yön için bugünkü sefer saatleri şu an yok.");
  const now = new Date();
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const byHour = new Map();
  for (const t of times) {
    const [h, m] = t.split(":").map(Number);
    if (!byHour.has(h)) byHour.set(h, []);
    byHour.get(h).push({ t, m, past: h * 60 + m < nowMin, cancelled: data.cancelled.includes(t) });
  }
  return el("div", {},
    el("p", { class: "note" }, `${tc(dir.origin)} kalkış saatleri (bugün). Ara duraklara geliş, yola göre değişir.`),
    el("table", { class: "tt" }, el("tbody", {}, [...byHour.entries()].map(([h, list]) =>
      el("tr", { class: h === now.getHours() ? "now" : "" }, el("th", { scope: "row" }, String(h).padStart(2, "0")),
        el("td", {}, list.map((x) => el("span", { class: x.cancelled ? "cancelled" : x.past ? "past" : "" }, String(x.m).padStart(2, "0")))))))));
}

// ---------------------------------------------------------------- saved places, pinned lines

const SLOTS = [
  { id: "home", label: "Ev" },
  { id: "work", label: "İş" },
  { id: "school", label: "Okul" },
];

const saved = {
  places: () => store.get("places", {}),            // slot -> {name, lat, lon}
  pins: () => store.get("pinnedPlaces", []),         // [{name, sub, lat, lon}]
  lines: () => store.get("favLines", []),            // [{code, name}]
  setSlot(slot, p) { const all = saved.places(); all[slot] = { name: p.name, lat: p.lat, lon: p.lon }; store.set("places", all); },
  clearSlot(slot) { const all = saved.places(); delete all[slot]; store.set("places", all); },
  togglePin(p) {
    const list = saved.pins(); const i = list.findIndex((x) => x.name === p.name && Math.abs(x.lat - p.lat) < 1e-4);
    if (i >= 0) list.splice(i, 1); else list.unshift({ name: p.name, sub: p.sub || "", lat: p.lat, lon: p.lon });
    store.set("pinnedPlaces", list.slice(0, 20)); return i < 0;
  },
  isPinned: (p) => saved.pins().some((x) => x.name === p.name && Math.abs(x.lat - p.lat) < 1e-4),
  toggleLine(l) {
    const list = saved.lines(); const i = list.findIndex((x) => x.code === l.code);
    if (i >= 0) list.splice(i, 1); else list.unshift({ code: l.code, name: l.name || "" });
    store.set("favLines", list.slice(0, 20)); return i < 0;
  },
  hasLine: (code) => saved.lines().some((x) => x.code === code),
};

const tripUrl = (p) => `/git?to=${p.lat},${p.lon}&ad=${encodeURIComponent(p.name)}`;

function pinButton(isOn, onToggle, labels) {
  const btn = el("button", { class: "pin-btn", type: "button" });
  const draw = (on) => {
    btn.replaceChildren(icon(on ? "starOn" : "star"));
    btn.setAttribute("aria-pressed", String(on));
    btn.setAttribute("aria-label", on ? labels[1] : labels[0]);
  };
  draw(isOn);
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const on = onToggle();
    draw(on);
    toast(on ? "Eklendi. Favoriler'de görünecek." : "Kaldırıldı.");
  });
  return btn;
}

function slotButtons(onPick) {
  const places = saved.places();
  return el("div", { class: "slots" }, SLOTS.map((slot) => {
    const p = places[slot.id];
    return el("button", { class: `slot${p ? "" : " empty-slot"}`, type: "button", onclick: () => onPick(slot, p) },
      el("b", {}, slot.label), el("span", {}, p ? tc(p.name) : "+ Ayarla"));
  }));
}

// ---------------------------------------------------------------- search ("Git")

async function searchScreen() {
  const settingSlot = SLOTS.find((x) => x.id === route.query.get("ayarla"));
  const input = el("input", { type: "search", placeholder: settingSlot ? `${settingSlot.label} adresini yaz` : "Hat, durak ya da yer yaz", "aria-label": "Nereye gidiyorsun?", autocomplete: "off", enterkeyhint: "search" });
  const results = el("div", { "aria-live": "polite" });
  const top = el("div", {});
  view.replaceChildren(el("div", { class: "screen" },
    el("h1", { class: "page-title" }, settingSlot ? `${settingSlot.label} adresi` : "Nereye gidiyorsun?"),
    settingSlot ? el("p", { class: "page-sub" }, "Adresi ya da yeri ara, sonra seç. Sonra tek dokunuşla bulunduğun yerden yol tarifi alırsın.") : top,
    el("label", { class: "search" }, icon("search"), input),
    results));
  if (!settingSlot) {
    top.replaceChildren(slotButtons((slot, p) => (p ? go(tripUrl(p)) : go(`/ara?ayarla=${slot.id}`))));
  }
  if (settingSlot) input.focus();

  const choosePlace = (p) => {
    if (settingSlot) {
      saved.setSlot(settingSlot.id, p);
      toast(`${settingSlot.label} adresi kaydedildi: ${tc(p.name)}`);
      go("/ara", { replace: true });
      return;
    }
    const recent = store.get("recentPlaces", []).filter((r) => r.name !== p.name);
    store.set("recentPlaces", [p, ...recent].slice(0, 6));
    go(tripUrl(p));
  };

  let seq = 0;
  const run = async () => {
    const q = input.value.trim();
    const mine = ++seq;
    if (q.length < 2) {
      const pins = saved.pins(), recent = store.get("recentPlaces", []);
      results.replaceChildren(...[
        pins.length ? el("h2", { class: "section-title" }, "Sabitlenen yerler") : null,
        ...pins.map((p) => placeRow(p, choosePlace)),
        recent.length ? el("h2", { class: "section-title" }, "Son aramaların") : null,
        ...recent.map((p) => placeRow(p, choosePlace)),
        !pins.length && !recent.length ? el("p", { class: "note" }, "Örnek: 146T, Bahçeşehir, Taksim, Kadıköy iskele…") : null,
      ].filter(Boolean));
      return;
    }
    const here = place.current;
    const qs = new URLSearchParams({ q });
    if (here) { qs.set("lat", here.lat); qs.set("lon", here.lon); }
    const [local, places] = await Promise.all([
      settingSlot ? Promise.resolve({ lines: [], stops: [] }) : api(`/api/search?${qs}`).catch(() => ({ lines: [], stops: [] })),
      q.length >= 3 ? photon(q, here).catch(() => []) : Promise.resolve([]),
    ]);
    if (mine !== seq) return;
    const blocks = [];
    const mq = markerQuery(q);
    if (mq) blocks.push(el("h2", { class: "section-title" }, "Güzergah"), markerRow(mq));
    if (local.lines.length) blocks.push(el("h2", { class: "section-title" }, "Hatlar"), ...local.lines.map((l) =>
      resultRow("line", l.code, tc(l.name), null, () => go(`/hat/${encodeURIComponent(l.code)}`),
        pinButton(saved.hasLine(l.code), () => saved.toggleLine(l), ["Hattı favorilere ekle", "Hattı favorilerden çıkar"]))));
    if (local.stops.length) blocks.push(el("h2", { class: "section-title" }, "Duraklar"), ...local.stops.map((s) =>
      resultRow("stop", tc(s.name), `${s.towards.length ? "→ " + tc(s.towards[0]) + " yönü · " : ""}${s.lines.slice(0, 5).join(", ")}`,
        s.distanceM != null ? (s.distanceM < 1000 ? `${s.distanceM} m` : `${(s.distanceM / 1000).toFixed(1).replace(".", ",")} km`) : null,
        () => go(`/durak/${s.code}`),
        pinButton(favs.has(s.code), () => favs.toggle(s), ["Durağı favorilere ekle", "Durağı favorilerden çıkar"]))));
    if (places.length) blocks.push(el("h2", { class: "section-title" }, settingSlot ? "Seçmek için dokun" : "Yerler · oraya nasıl giderim?"),
      ...places.map((p) => placeRow(p, choosePlace)));
    results.replaceChildren(...(blocks.length ? blocks : [el("div", { class: "empty" }, el("strong", {}, "Sonuç yok"), "Başka bir yazımla dene: örneğin “bahcesehir” ya da hat kodu.")]));
  };
  let debounce;
  input.addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(run, 220); });
  run();
}

function placeRow(p, onChoose) {
  return resultRow("place", p.name, p.sub, null, () => onChoose(p),
    pinButton(saved.isPinned(p), () => saved.togglePin(p), ["Yeri sabitle", "Sabitlemeyi kaldır"]));
}

function resultRow(kind, title, sub, side, onclick, trailing) {
  const iconNode = kind === "line" ? el("span", { class: "badge" }, title) : el("span", { class: "icon" }, icon(kind === "stop" ? "stop" : "place"));
  const main = el("button", { class: "result", type: "button", onclick },
    iconNode,
    el("span", {}, kind === "line" ? el("span", { class: "r-title" }, sub || title) : el("span", { class: "r-title" }, title), kind !== "line" && sub ? el("div", { class: "r-sub" }, sub) : null),
    side ? el("span", { class: "r-side" }, side) : el("span", { class: "r-side", html: ICONS.arrow, style: "width:20px" }));
  return trailing ? el("div", { class: "result-wrap" }, main, trailing) : main;
}

function markerQuery(q) {
  // "142-2", "142 -2", "142 (-2)" and also "142 2" (no dash needed).
  const m = q.trim().match(/^([0-9A-Za-zÇĞİÖŞÜçğıöşü]+?)(?:\s*\(?\s*-\s*|\s+\(?\s*-?\s*)(\d)\s*\)?$/);
  // Line codes always contain a digit; "Kadıköy 2" is a place, not a route.
  return m && /\d/.test(m[1]) ? { line: m[1].toLocaleUpperCase("tr"), marker: `(-${m[2]})` } : null;
}

function markerRow(mq) {
  return resultRow("line", `${mq.line} ${mq.marker}`, `${mq.line} hattının ${mq.marker} işaretli güzergahı`, null,
    () => go(`/hat/${encodeURIComponent(mq.line)}?isaret=${encodeURIComponent(mq.marker)}`));
}

// Places come from OpenStreetMap's Photon geocoder, limited to Istanbul.
async function photon(q, here) {
  const qs = new URLSearchParams({ q, limit: "6", bbox: "27.9,40.75,29.95,41.6" });
  if (here) { qs.set("lat", here.lat); qs.set("lon", here.lon); }
  const response = await fetch(`https://photon.komoot.io/api/?${qs}`);
  if (!response.ok) return [];
  const data = await response.json();
  return (data.features || []).map((f) => {
    const p = f.properties || {};
    const sub = [p.street, p.district || p.locality, p.county || p.city].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(", ");
    return { name: p.name || p.street || "Seçilen yer", sub, lat: f.geometry.coordinates[1], lon: f.geometry.coordinates[0] };
  });
}

// ---------------------------------------------------------------- trip ("Nereye gidiyorsun?")

async function tripScreen() {
  const to = (route.query.get("to") || "").split(",").map(Number);
  const name = route.query.get("ad") || "Seçilen yer";
  const box = el("div", { class: "screen" });
  view.replaceChildren(box);
  if (to.length !== 2 || to.some(Number.isNaN)) { go("/ara", { replace: true }); return; }

  let here = place.current;
  if (window.isSecureContext && (!here || here.source !== "gps" || Date.now() - here.at > 5 * 60 * 1000)) {
    here = (await locate({ quiet: true })) || here; // Prefer where you are right now.
  }
  const head = el("div", { class: "screen-head" }, backButton(),
    el("h1", { class: "screen-title" }, tc(name)),
    el("p", { class: "screen-sub" }, here ? (here.source === "gps" ? "Başlangıç: bulunduğun yer" : "Başlangıç: haritada seçtiğin nokta") : "Başlangıç noktası gerekli"));
  box.replaceChildren(head, el("div", { class: "skeleton" }));

  if (!here) {
    here = await locate();
    if (!here) {
      box.replaceChildren(head, el("div", { class: "empty" }, el("strong", {}, "Nereden başlayacağını bilmiyoruz"),
        "Konum izni ver ya da ana sayfada haritaya dokunarak başlangıç seç.",
        el("div", { class: "actions" }, el("button", { class: "icon-btn", type: "button", onclick: async () => { if (await locate()) render(); } }, "Konumumu kullan"))));
      return;
    }
  }
  mapApi.then((m) => m && m.showTrip(here, { lat: to[0], lon: to[1] }));

  const load = async () => {
    let plan;
    try {
      plan = await api(`/api/plan?from=${here.lat.toFixed(5)},${here.lon.toFixed(5)}&to=${to[0].toFixed(5)},${to[1].toFixed(5)}`);
    } catch (err) {
      box.replaceChildren(head, errorBox(err, load));
      return 60;
    }
    fetchedAt = Date.now();
    const google = `https://www.google.com/maps/dir/?api=1&origin=${here.lat},${here.lon}&destination=${to[0]},${to[1]}&travelmode=transit`;
    if (plan.walkOnly) {
      box.replaceChildren(head, el("div", { class: "empty" }, el("strong", {}, `Yürüyerek yaklaşık ${plan.walkMin} dk`), "Bu mesafe için otobüse binmek daha uzun sürer."));
      return 120;
    }
    if (!plan.options.length) {
      box.replaceChildren(head, el("div", { class: "empty" }, el("strong", {}, "Direkt otobüs bulunamadı"),
        "Bu iki nokta arasında aktarmasız giden bir hat yok. Aktarmalı rotaları Dakik henüz hesaplamıyor.",
        el("div", { class: "actions" }, el("a", { class: "icon-btn", href: google, target: "_blank", rel: "noopener" }, "Aktarmalı rota: Google Haritalar'da aç"))));
      return 120;
    }
    box.replaceChildren(head,
      el("h2", { class: "section-title" }, "Aktarmasız seçenekler"),
      ...plan.options.map(tripCard),
      el("p", { class: "note" }, "Sadece tek otobüsle gidilen yollar gösterilir. Metro ve aktarmalı rotalar için ",
        el("a", { href: google, target: "_blank", rel: "noopener" }, "Google Haritalar'a bak"), "."));
    return 60;
  };
  const next = await load();
  every(next, load);
}

function tripCard(o) {
  const next = o.next;
  let catchText = "Şu an sefer bilgisi yok";
  if (next && next.kind === "live") catchText = `Sıradaki otobüs ${liveDisplay(next).big}${liveDisplay(next).unit ? " dk" : ""} içinde (canlı)`;
  else if (next && next.kind === "planned") catchText = `Tarifeye göre ${next.atOrigin ? "" : "~"}${next.time}`;
  return el("article", { class: "card trip" },
    el("div", { class: "trip-top" },
      el("span", { class: "trip-total" }, String(o.totalMin), el("small", {}, " dk")),
      el("span", { class: "trip-arrive" }, `Varış ~${o.arriveAt}`)),
    el("ol", { class: "steps" },
      el("li", {}, icon("walk"), el("div", {}, el("div", { class: "s-main" }, `${Math.max(1, Math.round(o.boardWalkM / 75))} dk yürü: ${tc(o.board.name)}`),
        el("div", { class: "s-sub" }, `${o.boardWalkM} m · ${o.board.towards.length ? tc(o.board.towards[0]) + " yönündeki durak" : ""}`))),
      el("li", {}, el("span", { class: "badge", style: "min-width:30px;height:24px;padding:0 4px;font-size:.78rem;" }, o.line),
        el("div", {}, el("div", { class: "s-main" }, `${o.line} · ${tc(o.towards)} yönü`), el("div", { class: "s-sub" }, catchText))),
      el("li", {}, icon("ride"), el("div", {}, el("div", { class: "s-main" }, `${o.rideStops} durak, ~${o.rideMin} dk`),
        el("div", { class: "s-sub" }, `İn: ${tc(o.alight.name)}`))),
      el("li", {}, icon("place"), el("div", {}, el("div", { class: "s-main" }, `${Math.max(1, Math.round(o.alightWalkM / 75))} dk yürü`),
        el("div", { class: "s-sub" }, `${o.alightWalkM} m`)))),
    el("div", { class: "actions" }, el("a", { class: "icon-btn", href: `/durak/${o.board.code}`, "data-link": true }, "Durağı aç")));
}

// ---------------------------------------------------------------- live countdown between fetches
// Plates age between server updates (every ~65 s), so a "5 dk" never sits frozen.

setInterval(() => {
  if (document.hidden) return;
  for (const [plate, arrival] of livePlates) {
    if (!plate.isConnected) { livePlates.delete(plate); continue; }
    const d = liveDisplay(arrival);
    const big = plate.querySelector(".big");
    const before = big.textContent;
    big.replaceChildren(d.big, d.unit ? el("small", {}, d.unit) : "");
    plate.querySelector(".sub").textContent = d.sub;
    plate.classList.toggle("stale", d.stale);
    if (before !== big.textContent && !reduceMotion) {
      big.classList.remove("digits-roll");
      void big.offsetWidth;
      big.classList.add("digits-roll");
    }
  }
}, 15000);

// ---------------------------------------------------------------- start

$("[data-act=locate]").addEventListener("click", async () => {
  if (await locate()) {
    mapApi.then((m) => m && m.flyTo(place.current.lat, place.current.lon, 15.5));
    if (route.name === "home") render(); else go("/");
  }
});
// White or black theme; the first tap picks the opposite of what is showing now.
$("[data-act=theme]").addEventListener("click", () => {
  const root = document.documentElement;
  const showing = root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = showing === "dark" ? "light" : "dark";
  root.dataset.theme = next;
  store.set("theme", next);
  document.querySelector('meta[name="theme-color"]').setAttribute("content", next === "dark" ? "#000000" : "#FFFFFF");
  toast(next === "dark" ? "Siyah tema açık." : "Beyaz tema açık.");
});

importFavsFromLink();
render();
// The list first, the map after: the map is the heaviest part and must never delay the answer.
// No location prompt on load: it is asked only when the rider taps "Konumum".
requestAnimationFrame(() => setTimeout(loadMap, 60));

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
