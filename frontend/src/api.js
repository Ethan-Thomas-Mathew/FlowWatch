// Small helpers to talk to the FastAPI backend.
// In the GitHub Pages demo build (VITE_DEMO=1) there is no backend: the same calls are
// answered by an in-browser port of the decision engine (src/demo/engine.js).
import { useEffect, useRef, useState } from "react";
import { demoGet, demoPost, engine } from "./demo/engine";

export const DEMO = import.meta.env.VITE_DEMO === "1";

export async function getJSON(path) {
  if (DEMO) return demoGet(path);
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json();
}

export async function postJSON(path, body) {
  if (DEMO) return demoPost(path, body);
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json();
}

// Annotated camera video comes straight from the vision worker (port 8001),
// so video never goes through the backend.
export function cameraVideoUrl(camId, port = 8001) {
  if (DEMO) return `${import.meta.env.BASE_URL}demo/${camId}.mp4`;     // recorded YOLO output
  return `http://${window.location.hostname || "127.0.0.1"}:${port}/video/${camId}`;
}

const HISTORY_EVERY_S = 5;      // one chart point every 5 seconds
const HISTORY_POINTS = 180;     // 15 minutes

function chartPoint(snap) {
  const p = { ts: snap.ts };
  p.label =
    snap.mode === "scenario" && snap.scenario
      ? `T+${snap.scenario.t_min.toFixed(1)}m`
      : new Date(snap.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  for (const l of snap.lots) if (l.pct != null) p[l.id] = l.pct;
  for (const r of snap.roads) if (r.flow_vpm != null) p[r.id] = r.flow_vpm;
  for (const s of snap.stops) if (s.people != null) p[s.id] = s.people;
  return p;
}

// Live snapshot over WebSocket (reconnects automatically) + chart history.
export function useLive() {
  const [snap, setSnap] = useState(null);
  const [connected, setConnected] = useState(false);
  const [history, setHistory] = useState([]);
  const lastPoint = useRef(0);
  const lastMode = useRef(null);
  const lastSimT = useRef(null);

  useEffect(() => {
    let ws, retry, closed = false;
    const onSnapshot = (s) => {
      setSnap(s);
      const restarted = s.scenario && lastSimT.current != null && s.scenario.t_min < lastSimT.current - 0.5;
      lastSimT.current = s.scenario ? s.scenario.t_min : null;
      if ((lastMode.current && s.mode !== lastMode.current) || restarted) {
        lastPoint.current = 0;
        setHistory([]);
      }
      lastMode.current = s.mode;
      if (s.ts - lastPoint.current >= HISTORY_EVERY_S) {
        lastPoint.current = s.ts;
        setHistory((h) => [...h.slice(-(HISTORY_POINTS - 1)), chartPoint(s)]);
      }
    };
    if (DEMO) {                       // no server: run the engine in the browser once per second
      setConnected(true);
      onSnapshot(engine.tick());
      const id = setInterval(() => onSnapshot(engine.tick()), 1000);
      return () => clearInterval(id);
    }
    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}/ws`);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => {
        setConnected(false);
        if (!closed) retry = setTimeout(connect, 2000);
      };
      ws.onmessage = (e) => {
        const s = JSON.parse(e.data);
        setSnap(s);
        const restarted = s.scenario && lastSimT.current != null && s.scenario.t_min < lastSimT.current - 0.5;
        lastSimT.current = s.scenario ? s.scenario.t_min : null;
        if ((lastMode.current && s.mode !== lastMode.current) || restarted) {   // mode switched / scenario restarted -> new charts
          lastPoint.current = 0;
          setHistory([]);
        }
        lastMode.current = s.mode;
        if (s.ts - lastPoint.current >= HISTORY_EVERY_S) {
          lastPoint.current = s.ts;
          setHistory((h) => [...h.slice(-(HISTORY_POINTS - 1)), chartPoint(s)]);
        }
      };
    };
    // charts: start from what the database already has (so a page refresh keeps the history)
    getJSON("/api/history?minutes=15")
      .then((h) => {
        const buckets = {};
        for (const [target, rows] of Object.entries(h)) {
          for (const r of rows) {
            const key = Math.round(r.t / HISTORY_EVERY_S) * HISTORY_EVERY_S;
            const p = (buckets[key] ||= { ts: key });
            p.label = r.sim_t != null ? `T+${r.sim_t.toFixed(1)}m`
              : new Date(key * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
            p[target] = r.pct ?? r.flow_vpm ?? r.people;
          }
        }
        const pts = Object.values(buckets).sort((a, b) => a.ts - b.ts).slice(-HISTORY_POINTS);
        if (pts.length) {
          lastPoint.current = pts[pts.length - 1].ts;
          setHistory((cur) => (cur.length > pts.length ? cur : pts));
        }
      })
      .catch(() => {});
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws && ws.close();
    };
  }, []);

  return { snap, connected, history };
}

export const LEVEL_COLOR = { clear: "#22c55e", moderate: "#f59e0b", heavy: "#ef4444", unknown: "#64748b" };

export function pctColor(pct) {
  if (pct == null) return "#64748b";
  if (pct >= 90) return "#ef4444";
  if (pct >= 75) return "#f59e0b";
  return "#22c55e";
}
