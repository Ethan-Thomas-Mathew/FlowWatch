// In-browser version of the FlowWatch backend, used for the GitHub Pages demo.
// It is a port of backend/engine.py + backend/scenario.py, so the demo makes the same
// decisions as the real system. Differences from the full system:
//   - camera numbers are the REAL per-frame numbers YOLO measured on the clips, replayed
//     in step with the recorded video (the full system runs YOLO live)
//   - "nearest lot" uses straight-line distance between lot centres (the full system uses PostGIS)
//   - nothing is stored (the full system writes to PostgreSQL)
import venue from "./venue.json";
import rules from "./rules.json";
import cameras from "./cameras.json";

const recorded = import.meta.glob("./metrics/*.json", { eager: true, import: "default" });
const METRICS = {};
for (const [path, rows] of Object.entries(recorded)) METRICS[path.split("/").pop().replace(".json", "")] = rows;

// ---------------------------------------------------------------- scenario
const KEY_MIN = [0, 5, 10, 15, 20, 25, 30];
const LOT_PCT = { "LOT-A": [70, 80, 88, 94, 98, 99, 99], "LOT-B": [40, 45, 52, 60, 68, 74, 78] };
const ROADS_SCN = {
  "ROAD-G1": [[5, 18], [9, 22], [13, 18], [16, 12], [17, 10], [15, 14], [12, 18]],
  "ROAD-G2": [[4, 12], [5, 14], [6, 15], [8, 16], [9, 17], [8, 16], [7, 15]],
  "ROAD-HWY": [[8, 30], [12, 35], [16, 32], [18, 28], [17, 26], [15, 30], [12, 32]],
};
const STOP_ARRIVALS = { "STOP-1": [3, 5, 7, 8, 7, 5, 3] };
const START_QUEUE = 6;

function interp(points, t) {
  if (t <= KEY_MIN[0]) return points[0];
  for (let i = 1; i < KEY_MIN.length; i++) {
    if (t <= KEY_MIN[i]) {
      const a = KEY_MIN[i - 1], b = KEY_MIN[i];
      return points[i - 1] + ((points[i] - points[i - 1]) * (t - a)) / (b - a);
    }
  }
  return points[points.length - 1];
}

// ---------------------------------------------------------------- helpers
const LEVEL_ORDER = { clear: 0, moderate: 1, heavy: 2 };
const LEVEL_RANK = { critical: 3, warning: 2, info: 1 };
const gateName = Object.fromEntries(venue.gates.map((g) => [g.id, g.name]));
const short = (name) => name.split(" (")[0].toUpperCase();
const cameraFor = (target) => cameras.find((c) => c.target === target)?.id || null;

function centroid(poly) {
  const n = poly.length;
  return [poly.reduce((s, p) => s + p[0], 0) / n, poly.reduce((s, p) => s + p[1], 0) / n];
}
function metres(a, b) {
  const R = 6371000, rad = Math.PI / 180;
  const dLat = (b[0] - a[0]) * rad, dLon = (b[1] - a[1]) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
const lotCentre = Object.fromEntries(venue.lots.map((l) => [l.id, centroid(l.polygon)]));

function trend(hist, now, windowMin) {
  // average change per minute over the last `windowMin` minutes (straight-line fit)
  const pts = hist.filter(([t]) => now - t <= windowMin);
  if (pts.length < 5 || pts[pts.length - 1][0] - pts[0][0] < Math.min(1, windowMin / 3)) return null;
  const t0 = pts[0][0];
  const xs = pts.map((p) => p[0] - t0), ys = pts.map((p) => p[1]);
  const mx = xs.reduce((a, b) => a + b, 0) / xs.length, my = ys.reduce((a, b) => a + b, 0) / ys.length;
  let num = 0, den = 0;
  xs.forEach((x, i) => { num += (x - mx) * (ys[i] - my); den += (x - mx) ** 2; });
  return den ? num / den : null;
}

// ---------------------------------------------------------------- engine
class Engine {
  constructor() {
    this.mode = "live";
    this.replayStart = Date.now();
    this.alerts = {};
    this.resetHistory();
    this.shuttlesActive = rules.shuttle.active;
  }

  resetHistory() {
    this.lotHist = Object.fromEntries(venue.lots.map((l) => [l.id, []]));
    this.roadHist = Object.fromEntries(venue.roads.map((r) => [r.id, []]));
    this.firstSeen = {};
  }

  // time in minutes (simulated clock in scenario mode)
  simMinutes() {
    if (!this.scnStart) return 0;
    return Math.min(((Date.now() - this.scnStart) / 1000) * this.speed / 60, KEY_MIN[KEY_MIN.length - 1]);
  }
  clock() {
    return this.mode === "scenario" ? this.simMinutes() : Date.now() / 60000;
  }

  setMode(mode) {
    this.mode = mode;
    this.alerts = {};
    this.resetHistory();
    this.shuttlesActive = rules.shuttle.active;
    if (mode === "scenario") {
      this.scnStart = Date.now();
      this.speed = rules.scenario?.speed || 5;
      this.queue = { "STOP-1": START_QUEUE };
      this.lastT = 0;
    }
  }

  setShuttles(n) {
    this.shuttlesActive = Math.max(0, Math.min(Math.round(n), rules.shuttle.max_fleet));
  }

  serviceRate(active = this.shuttlesActive) {
    return (active * rules.shuttle.capacity) / rules.shuttle.round_trip_min;
  }

  liveMetrics(target) {
    // the real numbers YOLO measured, replayed in step with the recorded video
    const cam = cameraFor(target);
    const rows = cam && METRICS[cam];
    if (!rows || !rows.length) return null;
    const length = rows[rows.length - 1][0] + 0.5;
    const t = ((Date.now() - this.replayStart) / 1000) % length;
    let best = rows[0][1];
    for (const [ts, m] of rows) {
      if (ts <= t) best = m;
      else break;
    }
    if (best.count_total == null) return best;
    // Traffic flow: real line crossings YOLO counted in the last 10 s of the looping clip, x6 = per minute.
    // (The recorded flow field is a warm-up average over a 16 s clip, so it is recomputed here.)
    const counts = rows.map(([ts, m]) => [ts, m.count_total]);
    const at = (x) => {
      let c = counts[0][1];
      for (const [ts, v] of counts) { if (ts <= x) c = v; else break; }
      return c;
    };
    const total = counts[counts.length - 1][1];
    const from = t - 10;
    const crossed = from >= 0 ? at(t) - at(from) : at(t) + (total - at(length + from));
    return { ...best, flow_vpm: Math.max(0, crossed) * 6 };
  }

  scenarioValues() {
    const t = this.simMinutes();
    const dt = Math.max(0, t - this.lastT);
    this.lastT = t;
    const lots = {};
    for (const [id, pcts] of Object.entries(LOT_PCT)) {
      const cap = venue.lots.find((l) => l.id === id).capacity;
      lots[id] = { occupied: Math.round((cap * interp(pcts, t)) / 100), capacity: cap };
    }
    const roads = {};
    for (const [id, pts] of Object.entries(ROADS_SCN)) {
      roads[id] = { in_view_avg: interp(pts.map((p) => p[0]), t), flow_vpm: interp(pts.map((p) => p[1]), t) };
    }
    const stops = {};
    for (const [id, arr] of Object.entries(STOP_ARRIVALS)) {
      const lam = interp(arr, t);
      // queue grows with arrivals and shrinks with boarding (never below zero)
      this.queue[id] = Math.max(0, this.queue[id] + (lam - this.serviceRate()) * dt);
      stops[id] = { people: Math.round(this.queue[id]), arrivals_per_min: Math.round(lam * 10) / 10 };
    }
    return { t_min: t, done: t >= 30, lots, roads, stops };
  }

  shuttlesNeeded(queue, arrivals) {
    // smallest fleet that keeps up with arrivals AND keeps the wait under target
    for (let n = 1; n <= rules.shuttle.max_fleet; n++) {
      const mu = this.serviceRate(n);
      if (mu >= arrivals && queue / mu <= rules.shuttle.target_wait_min) return n;
    }
    return rules.shuttle.max_fleet;
  }

  tick() {
    const now = this.clock();
    const scen = this.mode === "scenario" ? this.scenarioValues() : null;
    const roads = this.roads(scen, now);
    const lots = this.lots(scen, now);
    const stops = this.stops(scen);
    const cams = cameras.map((c) => ({ ...c, status: "ok", source: "replay", fell_back_to_file: false, fps: 5, last_seen_s: 0 }));
    this.updateAlerts(roads, lots, stops);
    const { recs, signs, summary } = this.recommend(roads, lots, stops);
    return {
      ts: Date.now() / 1000, mode: this.mode,
      scenario: scen ? { t_min: Math.round(scen.t_min * 100) / 100, done: scen.done, length_min: 30 } : null,
      venue: { name: venue.name, center: venue.center, zoom: venue.zoom },
      roads, lots, stops, cameras: cams,
      alerts: Object.values(this.alerts).sort((a, b) => LEVEL_RANK[b.level] - LEVEL_RANK[a.level] || b.raised_at - a.raised_at),
      recommendations: recs, signs, summary,
      shuttle: { active: this.shuttlesActive, max_fleet: rules.shuttle.max_fleet, capacity: rules.shuttle.capacity, round_trip_min: rules.shuttle.round_trip_min },
    };
  }

  roads(scen, now) {
    const R = rules.roads;
    return venue.roads.map((road) => {
      const m = scen ? scen.roads[road.id] : this.liveMetrics(road.id);
      if (!m) return { id: road.id, name: road.name, gate_id: road.gate, level: "unknown", flow_vpm: null, in_view: null, source: "no data" };
      const hist = this.roadHist[road.id];
      hist.push([now, m.in_view_avg ?? m.in_view ?? 0, m.flow_vpm ?? 0]);
      if (hist.length > 200) hist.shift();
      const win = scen ? 0.5 : (R.smoothing_s || 10) / 60;
      const recent = hist.filter((h) => now - h[0] <= win);
      const use = recent.length ? recent : [hist[hist.length - 1]];
      const inView = use.reduce((s, h) => s + h[1], 0) / use.length;
      const flow = use.reduce((s, h) => s + h[2], 0) / use.length;
      const th = { ...R.default, ...(R[road.id] || {}) };
      let level = "clear";
      if (inView >= th.heavy_in_view && flow <= th.heavy_max_flow) level = "heavy";
      else if (inView >= th.moderate_in_view) level = "moderate";
      return { id: road.id, name: road.name, gate_id: road.gate, level, flow_vpm: Math.round(flow * 10) / 10,
               in_view: Math.round(inView * 10) / 10, source: scen ? "scenario" : "camera", camera_id: cameraFor(road.id) };
    });
  }

  lots(scen, now) {
    const L = rules.lots;
    return venue.lots.map((lot) => {
      let cap = lot.capacity, occ, src;
      if (scen && scen.lots[lot.id]) {
        occ = scen.lots[lot.id].occupied; src = "scenario";
      } else if (lot.manual_occupied != null && !cameraFor(lot.id)) {
        occ = lot.manual_occupied; src = "manual count";
      } else {
        const m = this.liveMetrics(lot.id);
        if (!m) return { id: lot.id, name: lot.name, gate_id: lot.gate, capacity: cap, occupied: null, free: null, pct: null, source: "no data", trend_per_min: null, minutes_to_full: null };
        occ = m.occupied; cap = m.capacity || cap; src = "camera";
      }
      const hist = this.lotHist[lot.id];
      if (src === "camera") {
        const first = (this.firstSeen[lot.id] ??= now);
        if (now - first < 1) hist.length = 0;      // ignore the first minute of camera data
      }
      hist.push([now, occ]);
      if (hist.length > 2000) hist.shift();
      const tr = trend(hist, now, L.forecast_window_min);
      const free = Math.max(cap - occ, 0);
      const mtf = tr != null && tr > 0.05 && free > 0 ? Math.round((free / tr) * 10) / 10 : null;
      return { id: lot.id, name: lot.name, gate_id: lot.gate, capacity: cap, occupied: occ, free,
               pct: Math.round((1000 * occ) / Math.max(cap, 1)) / 10, source: src,
               trend_per_min: tr != null ? Math.round(tr * 100) / 100 : null, minutes_to_full: mtf, camera_id: cameraFor(lot.id) };
    });
  }

  stops(scen) {
    return venue.shuttle_stops.map((stop) => {
      const m = scen ? scen.stops[stop.id] : this.liveMetrics(stop.id);
      if (!m) return { id: stop.id, name: stop.name, people: null, source: "no data" };
      const q = m.people ?? 0, lam = m.arrivals_per_min ?? 0;
      const mu = this.serviceRate();
      return { id: stop.id, name: stop.name, people: q, arrivals_per_min: lam, service_per_min: Math.round(mu * 100) / 100,
               est_wait_min: mu > 0 ? Math.round((q / mu) * 10) / 10 : null, measured_dwell_s: m.avg_dwell_s ?? null,
               shuttles_active: this.shuttlesActive, shuttles_needed: this.shuttlesNeeded(q, lam),
               source: scen ? "scenario" : "camera", camera_id: cameraFor(stop.id) };
    });
  }

  raise(key, level, target, message) {
    const a = this.alerts[key];
    if (!a) this.alerts[key] = { key, level, target, message, raised_at: Date.now() / 1000, mode: this.mode };
    else Object.assign(a, { level, message });
  }

  updateAlerts(roads, lots, stops) {
    const L = rules.lots, S = rules.shuttle;
    for (const lot of lots) {
      if (lot.pct == null) continue;
      let key = `LOT_FULL:${lot.id}`;
      if (lot.pct >= L.full_alert_pct) this.raise(key, lot.pct >= L.critical_pct ? "critical" : "warning", lot.id, `${lot.name} is ${Math.round(lot.pct)}% full (${lot.free} spaces left)`);
      else if (lot.pct < L.full_clear_pct) delete this.alerts[key];       // hysteresis: clears only below 80%
      key = `LOT_FILLING:${lot.id}`;
      const mtf = lot.minutes_to_full;
      if (mtf != null && mtf <= L.filling_alert_min && lot.pct < L.full_alert_pct)
        this.raise(key, "info", lot.id, `${lot.name} predicted full in ~${Math.round(mtf)} min (+${lot.trend_per_min.toFixed(1)} cars/min)`);
      else if (mtf == null || mtf > L.filling_alert_min * 1.5 || lot.pct >= L.full_alert_pct) delete this.alerts[key];
    }
    for (const road of roads) {
      const key = `ROAD_CONGESTED:${road.id}`;
      if (road.level === "heavy") this.raise(key, "warning", road.id, `${road.name}: heavy congestion (${Math.round(road.in_view)} vehicles in view, only ${Math.round(road.flow_vpm)}/min getting through)`);
      else if (road.level === "clear") delete this.alerts[key];
    }
    for (const st of stops) {
      const key = `QUEUE_LONG:${st.id}`;
      if (st.est_wait_min == null) continue;
      if (st.est_wait_min >= S.long_wait_alert_min) this.raise(key, "warning", st.id, `${st.name}: ${st.people} people waiting, ~${Math.round(st.est_wait_min)} min wait`);
      else if (st.est_wait_min < S.long_wait_clear_min) delete this.alerts[key];
    }
  }

  nearestLotWithSpace(fromId, free, minFree) {
    let best = null;
    for (const lot of venue.lots) {
      if (lot.id === fromId || free[lot.id] == null || free[lot.id] < minFree) continue;
      const d = metres(lotCentre[fromId], lotCentre[lot.id]);
      if (!best || d < best.distance_m) best = { id: lot.id, name: lot.name, gate_id: lot.gate, free: free[lot.id], distance_m: Math.round(d) };
    }
    return best;
  }

  recommend(roads, lots, stops) {
    const L = rules.lots, S = rules.shuttle;
    const recs = [];
    const roadByGate = Object.fromEntries(roads.filter((r) => r.gate_id).map((r) => [r.gate_id, r]));
    const free = Object.fromEntries(lots.filter((l) => l.free != null).map((l) => [l.id, l.free]));
    const redirectFrom = {};

    // 1. parking redirects
    for (const lot of lots) {
      if (lot.pct == null) continue;
      const fillingFast = lot.minutes_to_full != null && lot.minutes_to_full <= 10;
      if (!(`LOT_FULL:${lot.id}` in this.alerts) && !fillingFast) continue;
      const alt = this.nearestLotWithSpace(lot.id, free, L.min_free_for_redirect);
      if (alt) {
        const via = gateName[alt.gate_id] || "the nearest gate";
        const why = !fillingFast || lot.pct >= L.full_alert_pct ? `${Math.round(lot.pct)}% full` : `full in ~${Math.round(lot.minutes_to_full)} min`;
        let msg = `Redirect arriving vehicles from ${lot.name} (${why}) to ${alt.name}: ${alt.free} free, ${alt.distance_m} m away, via ${via}.`;
        if (roadByGate[alt.gate_id]?.level === "heavy") msg += ` Note: ${via} is also congested, expect delays.`;
        recs.push({ key: `redirect:${lot.id}`, kind: "redirect", priority: 1, target: lot.id, message: msg, to_lot: alt.id, via_gate: alt.gate_id });
        redirectFrom[lot.id] = alt;
      } else {
        recs.push({ key: `redirect:${lot.id}`, kind: "redirect", priority: 1, target: lot.id,
                    message: `${lot.name} is nearly full and no other lot has ${L.min_free_for_redirect}+ free spaces. Open overflow parking or hold vehicles at the gates.` });
      }
    }

    // 2. gate balancing
    const heavy = roads.filter((r) => r.level === "heavy" && r.gate_id);
    for (const r of heavy) {
      const others = roads.filter((o) => o.gate_id && o.gate_id !== r.gate_id && (o.level === "clear" || o.level === "moderate"));
      if (others.length) {
        const o = others.reduce((a, b) => (LEVEL_ORDER[b.level] < LEVEL_ORDER[a.level] ? b : a));
        recs.push({ key: `gate:${r.gate_id}`, kind: "gate", priority: 2, target: r.id,
                    message: `${gateName[r.gate_id]} is congested: guide new arrivals to ${gateName[o.gate_id]} (${o.level}). Add a marshal at ${gateName[r.gate_id]}.` });
      }
    }

    // 3. shuttles
    for (const st of stops) {
      if (st.people == null) continue;
      const need = st.shuttles_needed;
      if (need > this.shuttlesActive) {
        const extra = need - this.shuttlesActive;
        const newWait = st.people / this.serviceRate(need);
        const why = st.arrivals_per_min > st.service_per_min
          ? `people arrive at ${st.arrivals_per_min.toFixed(1)}/min but ${this.shuttlesActive} shuttles carry only ${st.service_per_min.toFixed(1)}/min, so the queue (${st.people} now) will keep growing`
          : `${st.people} waiting, ~${Math.round(st.est_wait_min)} min wait now, ~${Math.round(newWait)} min with ${need} shuttles`;
        recs.push({ key: `shuttle:${st.id}`, kind: "shuttle", priority: (st.est_wait_min || 0) >= S.long_wait_alert_min ? 1 : 2, target: st.id, extra,
                    message: `Deploy ${extra} extra shuttle${extra > 1 ? "s" : ""} to ${st.name}: ${why}.` });
      } else if (this.shuttlesActive > 1 && need < this.shuttlesActive && st.people < S.capacity / 4) {
        recs.push({ key: `shuttle:${st.id}`, kind: "shuttle", priority: 3, target: st.id,
                    message: `${st.name} is quiet (${st.people} waiting): one shuttle can be released to another route.` });
      }
    }
    recs.sort((a, b) => a.priority - b.priority);

    // 4. driver guidance signs (one per gate)
    const signs = venue.gates.map((g) => {
      const lines = [];
      for (const lot of lots.filter((x) => x.gate_id === g.id && x.free != null)) {
        const alt = redirectFrom[lot.id];
        if (alt) {
          lines.push({ text: `${short(lot.name)} FULL`, style: "full" });
          lines.push({ text: `${alt.gate_id !== g.id ? "→" : "↑"} ${short(alt.name)}  ${alt.free} FREE`, style: "go" });
        } else lines.push({ text: `${short(lot.name)}  ${lot.free} FREE`, style: "ok" });
      }
      if (roadByGate[g.id]?.level === "heavy") lines.push({ text: "SLOW TRAFFIC AHEAD", style: "warn" });
      return { gate_id: g.id, gate: g.name, lines };
    });

    // 5. one-paragraph situation summary
    const parts = lots.filter((l) => l.pct != null && l.pct >= L.full_alert_pct).map((l) => `${l.name} is ${Math.round(l.pct)}% full`);
    heavy.forEach((r) => parts.push(`${gateName[r.gate_id]} is congested`));
    const actions = Object.values(redirectFrom).map((alt) => `Redirect vehicles to ${alt.name} via ${gateName[alt.gate_id] || "the other gate"}`);
    for (const st of stops) {
      if (st.people != null && st.shuttles_needed > this.shuttlesActive) {
        const n = st.shuttles_needed - this.shuttlesActive;
        actions.push(`${st.name} queue is ${st.people} people with about ${Math.round(st.est_wait_min)} min wait. Deploy ${n} extra shuttle${n > 1 ? "s" : ""}`);
      }
    }
    const summary = parts.length || actions.length
      ? `${parts.length ? parts.join(" and ") + ". " : ""}${actions.join(". ")}${actions.length ? "." : ""}`.trim()
      : "All clear: roads flowing, parking available, shuttle queue under control.";
    return { recs, signs, summary };
  }

  whatif(extra) {
    let q, lam;
    if (this.mode === "scenario") {
      q = this.queue?.["STOP-1"] ?? 0;
      lam = interp(STOP_ARRIVALS["STOP-1"], this.simMinutes());
    } else {
      const m = this.liveMetrics("STOP-1") || {};
      q = m.people ?? 0; lam = m.arrivals_per_min ?? 0;
    }
    const plan = (n) => {
      const mu = this.serviceRate(n);
      const series = [];
      for (let t = 0; t <= 30; t++) {
        const qt = Math.max(0, q + (lam - mu) * t);
        series.push({ t, queue: Math.round(qt * 10) / 10, wait: mu ? Math.round((qt / mu) * 10) / 10 : null });
      }
      return { shuttles: n, service_per_min: Math.round(mu * 100) / 100, series };
    };
    return { queue_now: q, arrivals_per_min: lam, extra, current: plan(this.shuttlesActive), with_extra: plan(this.shuttlesActive + extra) };
  }
}

export const engine = new Engine();

// Venue as GeoJSON, the same shape the real backend returns from PostGIS
const pt = ([lat, lon]) => ({ type: "Point", coordinates: [lon, lat] });
const fc = (items, geom, props) => ({ type: "FeatureCollection", features: items.map((x) => ({ type: "Feature", geometry: geom(x), properties: props(x) })) });
const camLoc = Object.fromEntries((venue.cameras || []).map((c) => [c.id, c.location]));
export const venueGeojson = {
  gates: fc(venue.gates, (g) => pt(g.location), (g) => ({ id: g.id, name: g.name })),
  roads: fc(venue.roads, (r) => ({ type: "LineString", coordinates: r.line.map(([a, b]) => [b, a]) }), (r) => ({ id: r.id, name: r.name, gate_id: r.gate })),
  lots: fc(venue.lots, (l) => ({ type: "Polygon", coordinates: [[...l.polygon, l.polygon[0]].map(([a, b]) => [b, a])] }), (l) => ({ id: l.id, name: l.name, gate_id: l.gate, capacity: l.capacity })),
  stops: fc(venue.shuttle_stops, (s) => pt(s.location), (s) => ({ id: s.id, name: s.name })),
  cameras: fc(cameras.filter((c) => camLoc[c.id]), (c) => pt(camLoc[c.id]), (c) => ({ id: c.id, name: c.name, type: c.type, target_id: c.target })),
};

// Answers the same REST paths the dashboard calls on the real backend
export function demoGet(path) {
  const url = new URL(path, "http://demo");
  if (url.pathname === "/api/venue") return venueGeojson;
  if (url.pathname === "/api/config") return { rules, preview_port: 8001, cameras };
  if (url.pathname === "/api/history") return {};
  if (url.pathname === "/api/whatif/shuttle") return engine.whatif(Math.max(0, Math.min(Number(url.searchParams.get("extra") || 1), 6)));
  if (url.pathname === "/api/snapshot") return engine.tick();
  throw new Error(`demo: unknown path ${path}`);
}

export function demoPost(path, body) {
  if (path === "/api/mode") { engine.setMode(body.mode); return { mode: body.mode }; }
  if (path === "/api/shuttles") { engine.setShuttles(body.active); return { active: engine.shuttlesActive }; }
  throw new Error(`demo: unknown path ${path}`);
}
