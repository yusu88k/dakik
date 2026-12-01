// Dakik map: a quiet paper base, with routes, stops and buses as the only loud things.
// Loaded after the list so it never delays the answer. GeoJSON layers only, no DOM markers.

const STYLE = { light: "/style-light.json", dark: "/style-dark.json" };
const INK = { light: "#111111", dark: "#F2F2F2" };
const PAPER = { light: "#FFFFFF", dark: "#000000" };
const AMBER = "#FFB000";
const VEHICLE_REFRESH_MS = 30000;
const BLEND_MS = 2500;      // a new real fix is reached by sliding, not jumping
const GLIDE_AHEAD_S = 75;   // never drawn further than this past the last real fix
const PACE_SHARE = 0.85;    // a little behind the average pace, so a correction is rarely backwards
const MAX_MOVING = 250;     // above this many buses in view, only the slide, no motion between fixes

function theme() {
  const forced = document.documentElement.dataset.theme;
  if (forced) return forced;
  return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function roundRect(c, x, y, w, h, r) {
  c.beginPath();
  c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
}

// A black disc holding an amber bus seen from the front: reads as "bus" at a glance,
// on both the white and the black map. The ring takes the theme's ink for contrast.
function busBadge(t) {
  const s = 2, size = 34 * s;
  const canvas = document.createElement("canvas");
  canvas.width = size; canvas.height = size;
  const c = canvas.getContext("2d");
  const mid = size / 2;
  c.fillStyle = t === "dark" ? "#F2F2F2" : "#FFFFFF";
  c.beginPath(); c.arc(mid, mid, 16.5 * s, 0, Math.PI * 2); c.fill();
  c.fillStyle = "#111111";
  c.beginPath(); c.arc(mid, mid, 14.5 * s, 0, Math.PI * 2); c.fill();
  c.fillStyle = AMBER;
  roundRect(c, 10.5 * s, 8.5 * s, 13 * s, 15 * s, 3 * s); c.fill();           // body
  c.fillRect(11.5 * s, 23 * s, 3 * s, 3 * s);                                   // left wheel
  c.fillRect(19.5 * s, 23 * s, 3 * s, 3 * s);                                   // right wheel
  c.fillStyle = "#111111";
  roundRect(c, 12.2 * s, 10.6 * s, 9.6 * s, 6.2 * s, 1.2 * s); c.fill();      // windscreen
  c.fillRect(12 * s, 9.2 * s, 10 * s, 0.9 * s);                                 // destination sign line
  c.beginPath(); c.arc(13.6 * s, 20.3 * s, 1.15 * s, 0, Math.PI * 2); c.fill(); // headlights
  c.beginPath(); c.arc(20.4 * s, 20.3 * s, 1.15 * s, 0, Math.PI * 2); c.fill();
  return { width: size, height: size, data: c.getImageData(0, 0, size, size).data };
}

// A small pointer drawn on a larger transparent square; rotated, it peeks out of the
// badge's edge in the direction the bus is moving.
function headingPointer(t) {
  const s = 2, size = 50 * s;
  const canvas = document.createElement("canvas");
  canvas.width = size; canvas.height = size;
  const c = canvas.getContext("2d");
  const mid = size / 2;
  c.fillStyle = t === "dark" ? "#F2F2F2" : "#111111";
  c.beginPath();
  c.moveTo(mid, 1.5 * s);
  c.lineTo(mid + 7 * s, 12 * s);
  c.lineTo(mid - 7 * s, 12 * s);
  c.closePath();
  c.fill();
  return { width: size, height: size, data: c.getImageData(0, 0, size, size).data };
}

const empty = () => ({ type: "FeatureCollection", features: [] });
const point = (lon, lat, props = {}) => ({ type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties: props });

export async function createMap(container, { center, zoom, onStop, onPick }) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = "/vendor/maplibre/maplibre-gl.css";
  document.head.append(link);
  const mod = await import("/vendor/maplibre/maplibre-gl.mjs");
  const maplibregl = mod.default || mod;

  let current = theme();
  const map = new maplibregl.Map({
    container,
    style: STYLE[current],
    center,
    zoom,
    minZoom: 8,
    maxZoom: 18,
    maxBounds: [[27.4, 40.5], [30.4, 41.75]],
    attributionControl: { compact: true, customAttribution: '<a href="/kaynaklar">Kaynak: İBB Açık Veri Portalı</a> · <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap katkıcıları</a>' },
    pitchWithRotate: false,
    dragRotate: false,
    fadeDuration: 150,
  });
  map.touchZoomRotate.disableRotation();
  // Phones zoom with two fingers; the +/- buttons only clutter a small map.
  if (matchMedia("(min-width: 1000px)").matches) map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

  const state = {
    route: empty(), stops: empty(), focus: empty(), user: empty(), trip: empty(), vehicles: empty(),
    lineFilter: null,
  };

  function setData(name, data) {
    state[name] = data;
    const source = map.getSource(name);
    if (source) source.setData(data);
  }

  function addLayers() {
    const ink = INK[current], paper = PAPER[current];
    map.addImage("dakik-bus", busBadge(current), { pixelRatio: 2 });
    map.addImage("dakik-heading", headingPointer(current), { pixelRatio: 2 });
    for (const name of ["route", "stops", "focus", "user", "trip", "vehicles"]) {
      map.addSource(name, { type: "geojson", data: state[name] });
    }
    map.addLayer({ id: "route-casing", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": paper, "line-width": ["interpolate", ["linear"], ["zoom"], 10, 5, 16, 12] } });
    map.addLayer({ id: "route-line", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ink, "line-width": ["interpolate", ["linear"], ["zoom"], 10, 2.5, 16, 6.5] } });
    map.addLayer({ id: "user-halo", type: "circle", source: "user",
      paint: { "circle-radius": 18, "circle-color": "#1F6FEB", "circle-opacity": 0.14 } });
    map.addLayer({ id: "user-dot", type: "circle", source: "user",
      paint: { "circle-radius": 7, "circle-color": ["case", ["==", ["get", "source"], "map"], ink, "#1F6FEB"], "circle-stroke-color": "#fff", "circle-stroke-width": 2.5 } });
    map.addLayer({ id: "stops", type: "circle", source: "stops",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 3, 16, 6.5],
        "circle-color": paper, "circle-stroke-color": ink,
        "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 11, 1.5, 16, 2.5],
      } });
    map.addLayer({ id: "stop-labels", type: "symbol", source: "stops", minzoom: 14.5,
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": 12, "text-offset": [0, 1.1], "text-anchor": "top", "text-optional": true },
      paint: { "text-color": ink, "text-halo-color": paper, "text-halo-width": 1.6 } });
    map.addLayer({ id: "trip", type: "circle", source: "trip",
      paint: { "circle-radius": 9, "circle-color": ["case", ["==", ["get", "role"], "to"], AMBER, ink], "circle-stroke-color": paper, "circle-stroke-width": 3 } });
    map.addLayer({ id: "focus", type: "circle", source: "focus",
      paint: { "circle-radius": ["case", ["get", "main"], 11, 7], "circle-color": ["case", ["get", "main"], AMBER, paper],
        "circle-stroke-color": ink, "circle-stroke-width": 3 } });
    map.addLayer({ id: "focus-labels", type: "symbol", source: "focus",
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Bold"], "text-size": 13, "text-offset": [0, 1.4], "text-anchor": "top" },
      paint: { "text-color": ink, "text-halo-color": paper, "text-halo-width": 2 } });
    const busSize = ["interpolate", ["linear"], ["zoom"], 10, 0.55, 13, 0.8, 16, 1.05];
    map.addLayer({ id: "vehicle-heading", type: "symbol", source: "vehicles", filter: ["has", "heading"],
      layout: {
        "icon-image": "dakik-heading",
        "icon-rotate": ["get", "heading"],
        "icon-rotation-alignment": "map",
        "icon-allow-overlap": true,
        "icon-ignore-placement": true,
        "icon-size": busSize,
      },
      paint: { "icon-opacity": ["case", ["get", "stale"], 0.4, 1] } });
    map.addLayer({ id: "vehicles", type: "symbol", source: "vehicles",
      layout: {
        "icon-image": "dakik-bus",
        "icon-allow-overlap": true,
        "icon-size": busSize,
        "text-field": ["step", ["zoom"], "", 12.5, ["get", "line"], 14.5, ["coalesce", ["get", "label"], ["get", "line"]]],
        "text-font": ["Noto Sans Bold"], "text-size": 12.5, "text-offset": [1.45, 0], "text-anchor": "left", "text-optional": true,
      },
      paint: { "icon-opacity": ["case", ["get", "stale"], 0.45, 1], "text-color": ink, "text-halo-color": paper, "text-halo-width": 2 } });
    applyLineFilter();
  }

  function applyLineFilter() {
    if (!map.getLayer("vehicles")) return;
    const byLine = state.lineFilter ? ["in", ["get", "line"], ["literal", state.lineFilter]] : null;
    map.setFilter("vehicles", byLine);
    map.setFilter("vehicle-heading", byLine ? ["all", ["has", "heading"], byLine] : ["has", "heading"]);
  }

  map.on("style.load", addLayers);
  const syncTheme = () => {
    const next = theme();
    if (next !== current) { current = next; map.setStyle(STYLE[current]); }
  };
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncTheme);
  new MutationObserver(syncTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  for (const layer of ["stops", "focus"]) {
    map.on("click", layer, (e) => {
      const f = e.features && e.features[0];
      if (f && f.properties.code) { e.originalEvent.dakikHandled = true; onStop(String(f.properties.code)); }
    });
    map.on("mouseenter", layer, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; });
  }
  map.on("click", "vehicles", (e) => {
    const f = e.features && e.features[0];
    if (!f) return;
    e.originalEvent.dakikHandled = true;
    const p = f.properties;
    new maplibregl.Popup({ closeButton: false, offset: 14 })
      .setLngLat(f.geometry.coordinates)
      .setHTML(`<b>${escapeHtml(p.line)}</b> · ${escapeHtml(p.kapino)}<br>${p.age < 60 ? "az önceki konum" : Math.round(p.age / 60) + " dk önceki konum"}${p.moving ? "<br><small>Arada yol boyunca tahmini ilerletiliyor</small>" : ""}`)
      .addTo(map);
  });
  map.on("click", (e) => {
    if (e.originalEvent.dakikHandled) return;
    onPick(e.lngLat.lat, e.lngLat.lng);
  });

  // ---- live vehicles in view. Between two real fixes (about a minute apart) a moving bus
  // rolls along its own road at its recent average pace, for at most GLIDE_AHEAD_S; when
  // the next real fix arrives it slides there. A stopped or stale bus does not move.
  let lastFetch = 0, inflight = false;
  async function refreshVehicles(force = false) {
    if (state.fixedVehicles) return; // The line screen supplies its own buses.
    if (document.hidden || inflight || map.getZoom() < 11.5) {
      if (map.getZoom() < 11.5) setData("vehicles", empty());
      return;
    }
    if (!force && Date.now() - lastFetch < 8000) return;
    inflight = true;
    try {
      const b = map.getBounds();
      const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((x) => x.toFixed(4)).join(",");
      const response = await fetch(`/api/vehicles?bbox=${bbox}`);
      if (!response.ok) return;
      const { v } = await response.json();
      lastFetch = Date.now();
      glide(v.map(([kapino, line, lat, lon, age, heading, towards, pace, ahead]) => {
        const label = towards ? `${line} → ${shortPlace(towards)}` : line;
        const props = { kapino, line, label, age, stale: age > 170 };
        if (heading != null) props.heading = heading;
        return { feature: point(lon, lat, props), pace, ahead };
      }));
    } finally {
      inflight = false;
    }
  }

  // kapino -> { feature, base, fixAt, pace, path, cum, from, blendAt }
  const motion = new Map();
  let motionTimer = 0;

  function glide(items) {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const moving = !reduce && items.length <= MAX_MOVING;
    const wall = Date.now() / 1000, now = performance.now();
    const next = new Map();
    for (const { feature, pace, ahead } of items) {
      const k = feature.properties.kapino;
      const prev = motion.get(k);
      const path = moving && pace > 0 && !feature.properties.stale && ahead && ahead.length > 1 ? ahead : null;
      const shown = prev && prev.feature.geometry.coordinates.slice();
      next.set(k, {
        feature, base: feature.geometry.coordinates.slice(), fixAt: wall - (feature.properties.age || 0),
        pace: path ? pace * PACE_SHARE : 0, path, cum: path ? cumulative(path) : null,
        // Slide from where the bus was drawn, unless that is far away (a different place).
        from: !reduce && shown && metres(shown, feature.geometry.coordinates) < 1500 ? shown : null, blendAt: now,
      });
      if (path) feature.properties.moving = true;
    }
    motion.clear();
    for (const [k, m] of next) motion.set(k, m);
    clearTimeout(motionTimer);
    frame();
  }

  function frame() {
    motionTimer = 0;
    const wall = Date.now() / 1000, now = performance.now();
    let blending = false, rolling = false;
    for (const m of motion.values()) {
      let at = m.base, heading = null;
      if (m.path) {
        const elapsed = Math.min(GLIDE_AHEAD_S, Math.max(0, wall - m.fixAt));
        if (wall - m.fixAt < GLIDE_AHEAD_S) rolling = true;
        [at, heading] = along(m.path, m.cum, m.pace * elapsed);
      }
      if (m.from) {
        const t = Math.min(1, (now - m.blendAt) / BLEND_MS);
        const k = 1 - Math.pow(1 - t, 3);
        at = [m.from[0] + (at[0] - m.from[0]) * k, m.from[1] + (at[1] - m.from[1]) * k];
        if (t < 1) blending = true; else m.from = null;
      }
      m.feature.geometry.coordinates = at;
      if (heading != null && m.feature.properties.heading != null) m.feature.properties.heading = heading;
    }
    setData("vehicles", { type: "FeatureCollection", features: [...motion.values()].map((m) => m.feature) });
    if (document.hidden) return; // picked up again when the page is visible
    if (blending) motionTimer = setTimeout(() => requestAnimationFrame(frame), 33);
    else if (rolling) motionTimer = setTimeout(() => requestAnimationFrame(frame), 200);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !motionTimer) frame(); });

  map.on("moveend", () => refreshVehicles());
  setInterval(() => refreshVehicles(true), VEHICLE_REFRESH_MS);
  map.once("load", () => refreshVehicles(true));

  function fit(points, maxZoom = 16) {
    if (!points.length) return;
    if (points.length === 1) { map.easeTo({ center: points[0], zoom: Math.max(map.getZoom(), 15.5), duration: 700 }); return; }
    const bounds = points.reduce((b, p) => b.extend(p), new maplibregl.LngLatBounds(points[0], points[0]));
    map.fitBounds(bounds, { padding: { top: 40, bottom: 40, left: 40, right: 40 }, maxZoom, duration: 700 });
  }

  return {
    resize: () => setTimeout(() => map.resize(), 50),
    flyTo: (lat, lon, z = 15) => map.easeTo({ center: [lon, lat], zoom: z, duration: 800 }),
    showUser(lat, lon, source) {
      setData("user", { type: "FeatureCollection", features: [point(lon, lat, { source })] });
    },
    clearFocus() {
      state.fixedVehicles = false;
      state.lineFilter = null; applyLineFilter();
      setData("route", empty()); setData("focus", empty()); setData("trip", empty());
    },
    showStops(stops) {
      setData("stops", { type: "FeatureCollection", features: stops.map((s) => point(s.lon, s.lat, { code: s.code, name: tidy(s.name) })) });
      const pts = stops.map((s) => [s.lon, s.lat]);
      const user = state.user.features[0];
      if (user) pts.push(user.geometry.coordinates);
      fit(pts, 16.5);
    },
    focusStop(stop, opposite, lines) {
      state.fixedVehicles = false;
      state.lineFilter = lines && lines.length ? lines : null; applyLineFilter();
      setData("route", empty()); setData("trip", empty());
      const features = [point(stop.lon, stop.lat, { code: stop.code, name: tidy(stop.name), main: true })];
      if (opposite) features.push(point(opposite.lon, opposite.lat, { code: opposite.code, name: "Karşı durak", main: false }));
      setData("focus", { type: "FeatureCollection", features });
      map.easeTo({ center: [stop.lon, stop.lat], zoom: Math.max(map.getZoom(), 15.5), duration: 700 });
      refreshVehicles(true);
    },
    showLine(direction, line, myStop, buses = []) {
      state.lineFilter = [line]; applyLineFilter();
      state.fixedVehicles = true;
      const label = `${line} → ${shortPlace(direction.towards)}`;
      glide(buses.map((b) => {
        // GPS drifts 10–40 m in Istanbul's streets; a bus near its route is drawn on it.
        const snap = snapToLine(b.lon, b.lat, direction.shape);
        const onRoute = snap && snap.distance <= SNAP_M;
        const props = { kapino: b.kapino, line, age: b.age, stale: b.stale || !onRoute,
          label: onRoute ? label : `${line} · güzergah dışı?` };
        if (b.heading != null) props.heading = onRoute ? snap.bearing : b.heading;
        const ahead = onRoute && b.ahead && b.ahead.length > 1 ? [[snap.lon, snap.lat], ...b.ahead.slice(1)] : null;
        return { feature: point(onRoute ? snap.lon : b.lon, onRoute ? snap.lat : b.lat, props), pace: b.pace, ahead };
      }));
      setData("trip", empty());
      setData("route", { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "LineString", coordinates: direction.shape }, properties: {} }] });
      setData("stops", { type: "FeatureCollection", features: direction.stops.map((s) => point(s.lon, s.lat, { code: s.code, name: tidy(s.name) })) });
      const mine = direction.stops.find((s) => s.code === myStop);
      setData("focus", mine ? { type: "FeatureCollection", features: [point(mine.lon, mine.lat, { code: mine.code, name: tidy(mine.name), main: true })] } : empty());
      refreshVehicles(true);
      fit(direction.shape.length ? direction.shape : direction.stops.map((s) => [s.lon, s.lat]), 15);
    },
    showRoute(parts) {
      state.fixedVehicles = false;
      setData("focus", empty()); setData("trip", empty());
      setData("route", { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "MultiLineString", coordinates: parts }, properties: {} }] });
      fit(parts.flat(), 15);
    },
    showTrip(from, to) {
      state.fixedVehicles = false;
      state.lineFilter = null; applyLineFilter();
      setData("route", empty()); setData("focus", empty());
      setData("trip", { type: "FeatureCollection", features: [point(from.lon, from.lat, { role: "from" }), point(to.lon, to.lat, { role: "to" })] });
      fit([[from.lon, from.lat], [to.lon, to.lat]], 15);
    },
  };
}

const SNAP_M = 60;

function metres(a, b) {
  const k = Math.cos((a[1] * Math.PI) / 180) * 111320;
  return Math.hypot((b[0] - a[0]) * k, (b[1] - a[1]) * 110540);
}

function cumulative(path) {
  const out = [0];
  for (let i = 1; i < path.length; i++) out.push(out[i - 1] + metres(path[i - 1], path[i]));
  return out;
}

// The point `d` metres along a path, with the road's bearing there.
function along(path, cum, d) {
  const total = cum[cum.length - 1];
  d = Math.max(0, Math.min(d, total));
  let i = 1;
  while (i < cum.length - 1 && cum[i] < d) i++;
  const a = path[i - 1], b = path[i];
  const f = cum[i] > cum[i - 1] ? (d - cum[i - 1]) / (cum[i] - cum[i - 1]) : 0;
  const k = Math.cos((a[1] * Math.PI) / 180) * 111320;
  const bearing = Math.round(((Math.atan2((b[0] - a[0]) * k, (b[1] - a[1]) * 110540) * 180) / Math.PI + 360) % 360);
  return [[a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], bearing];
}

// Nearest point on a polyline [[lon, lat], ...], with the road's bearing there.
function snapToLine(lon, lat, coords) {
  if (!coords || coords.length < 2) return null;
  const k = Math.cos((lat * Math.PI) / 180) * 111320, m = 110540;
  let best = null;
  for (let i = 0; i < coords.length - 1; i++) {
    const [ax, ay] = coords[i], [bx, by] = coords[i + 1];
    const dx = (bx - ax) * k, dy = (by - ay) * m;
    const len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, (((lon - ax) * k) * dx + ((lat - ay) * m) * dy) / len)) : 0;
    const px = ax + (bx - ax) * t, py = ay + (by - ay) * t;
    const d = Math.hypot((lon - px) * k, (lat - py) * m);
    if (!best || d < best.distance) {
      best = { lon: px, lat: py, distance: d, bearing: Math.round(((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360) };
    }
  }
  return best;
}

// "YENİKAPI ETKİNLİK ALANI" → "Yenikapı": the first word or two is enough on a map label.
function shortPlace(name) {
  const words = tidy(name).split(/\s+/).filter((w) => !/^(son|durak|peron|peronlar|metro|metrobüs)$/i.test(w));
  return words.slice(0, words[0] && words[0].length <= 4 ? 2 : 1).join(" ");
}

function tidy(name) {
  return (name || "").toLocaleLowerCase("tr").replace(/(^|[\s\-/(.,])(\p{L})/gu, (m, p, c) => p + c.toLocaleUpperCase("tr"));
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
