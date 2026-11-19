// Live camera view (annotated video from the vision worker) and trend charts.
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { cameraVideoUrl, DEMO } from "../api";
import { Chip, Panel } from "./ui";

export function CameraViewer({ cameras, selected, onSelect, port }) {
  const [failed, setFailed] = useState({});
  const cam = cameras.find((c) => c.id === selected) || cameras[0];
  if (!cam) return null;
  return (
    <Panel title="Camera view" className="h-full" bodyClass="flex flex-col"
      right={<span className="text-[10px] text-slate-500">boxes drawn by YOLO · no faces / plates stored</span>}>
      <div className="flex flex-wrap gap-1 border-b border-slate-800 px-2 py-1.5">
        {cameras.map((c) => (
          <button key={c.id} onClick={() => { onSelect(c.id); setFailed((f) => ({ ...f, [c.id]: false })); }}
            className={`flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${c.id === cam.id ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${c.status === "ok" ? "bg-emerald-400" : "bg-red-500"}`} />
            {c.id.replace("CAM-", "")}
          </button>
        ))}
      </div>
      <div className="relative min-h-0 flex-1 bg-black">
        {DEMO ? (
          <video key={cam.id} src={cameraVideoUrl(cam.id)} autoPlay loop muted playsInline
            className="absolute inset-0 h-full w-full object-contain" />
        ) : !failed[cam.id] ? (
          <img key={cam.id} src={cameraVideoUrl(cam.id, port)} alt={cam.name}
            className="absolute inset-0 h-full w-full object-contain"
            onError={() => setFailed((f) => ({ ...f, [cam.id]: true }))} />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-sm text-slate-500">
            <span>Camera picture not available.</span>
            <span className="text-[11px]">Is the vision worker running? (start_vision.bat)</span>
            <button className="rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-300" onClick={() => setFailed((f) => ({ ...f, [cam.id]: false }))}>Retry</button>
          </div>
        )}
        <div className="absolute bottom-1.5 left-1.5 flex items-center gap-2 rounded bg-black/70 px-2 py-1 text-[11px] text-slate-200">
          {cam.name} <Chip value={cam.status} />
        </div>
      </div>
    </Panel>
  );
}

function MiniChart({ title, data, lines, unit, domain }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="px-2 pt-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{title}</div>
      <div className="min-h-0 flex-1">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
            <CartesianGrid stroke="#1e293b" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 9, fill: "#64748b" }} minTickGap={40} />
            <YAxis tick={{ fontSize: 9, fill: "#64748b" }} domain={domain || ["auto", "auto"]} unit={unit} />
            <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }} />
            <Legend iconSize={8} wrapperStyle={{ fontSize: 10 }} />
            {lines.map((l) => (
              <Line key={l.key} dataKey={l.key} name={l.name} stroke={l.color} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function TrendCharts({ history }) {
  return (
    <Panel title="Trends (one point every 5 s)" className="h-full" bodyClass="flex flex-col">
      {history.length < 2 ? (
        <p className="p-3 text-sm text-slate-500">Collecting data… the charts fill in over the next minute.</p>
      ) : (
        <>
          <MiniChart title="Lot occupancy" unit="%" domain={[0, 100]} data={history}
            lines={[{ key: "LOT-A", name: "Lot A", color: "#f472b6" }, { key: "LOT-B", name: "Lot B", color: "#38bdf8" }]} />
          <MiniChart title="Road flow (vehicles/min)" data={history}
            lines={[{ key: "ROAD-G1", name: "Gate 1", color: "#fbbf24" }, { key: "ROAD-G2", name: "Gate 2", color: "#34d399" }]} />
          <MiniChart title="Shuttle queue (people)" data={history} lines={[{ key: "STOP-1", name: "Stop 1", color: "#a78bfa" }]} />
        </>
      )}
    </Panel>
  );
}
