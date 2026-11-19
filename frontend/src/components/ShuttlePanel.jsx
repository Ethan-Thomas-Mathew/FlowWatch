// Shuttle stop status + the "what if we add a shuttle?" control.
import { useEffect, useState } from "react";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { getJSON, postJSON } from "../api";
import { Panel, SourceTag } from "./ui";

export default function ShuttlePanel({ stop, shuttle, mode }) {
  const [extra, setExtra] = useState(1);
  const [whatif, setWhatif] = useState(null);

  // refresh the prediction every 3 s (queue changes all the time)
  useEffect(() => {
    let alive = true;
    const load = () => getJSON(`/api/whatif/shuttle?extra=${extra}`).then((d) => alive && setWhatif(d)).catch(() => {});
    load();
    const id = setInterval(load, 3000);
    return () => { alive = false; clearInterval(id); };
  }, [extra, shuttle?.active, mode]);

  if (!stop) return null;
  const deploy = (n) => postJSON("/api/shuttles", { active: n });
  const data = whatif
    ? whatif.current.series.map((p, i) => ({ t: p.t, now: p.queue, more: whatif.with_extra.series[i].queue }))
    : [];
  const at15 = data.find((d) => d.t === 15);
  const waitColor = (stop.est_wait_min || 0) >= 10 ? "text-red-300" : (stop.est_wait_min || 0) >= 6 ? "text-amber-300" : "text-emerald-300";

  return (
    <Panel title={`Shuttles · ${stop.name}`} right={<SourceTag source={stop.source} />}>
      <div className="grid grid-cols-3 gap-2 p-3 pb-2 text-center">
        <div className="rounded-lg bg-slate-800/60 py-1.5">
          <div className="text-xl font-bold tabular-nums text-slate-100">{stop.people ?? "–"}</div>
          <div className="text-[10px] uppercase text-slate-500">in queue</div>
        </div>
        <div className="rounded-lg bg-slate-800/60 py-1.5">
          <div className={`text-xl font-bold tabular-nums ${waitColor}`}>{stop.est_wait_min != null ? `${Math.round(stop.est_wait_min)}m` : "–"}</div>
          <div className="text-[10px] uppercase text-slate-500">est. wait</div>
        </div>
        <div className="rounded-lg bg-slate-800/60 py-1.5">
          <div className="text-xl font-bold tabular-nums text-slate-100">{stop.arrivals_per_min ?? "–"}</div>
          <div className="text-[10px] uppercase text-slate-500">arrive/min</div>
        </div>
      </div>
      <div className="flex items-center justify-between px-3 text-[12px] text-slate-300">
        <span>Active shuttles: <b className="text-slate-100">{shuttle.active}</b> / {shuttle.max_fleet}</span>
        <span className="flex gap-1">
          <button className="rounded bg-slate-800 px-2 hover:bg-slate-700" onClick={() => deploy(shuttle.active - 1)}>−</button>
          <button className="rounded bg-slate-800 px-2 hover:bg-slate-700" onClick={() => deploy(shuttle.active + 1)}>+</button>
        </span>
      </div>
      {stop.measured_dwell_s != null && stop.source === "camera" && (
        <div className="px-3 pt-1 text-[10px] text-slate-500">camera: average time in queue zone so far {Math.round(stop.measured_dwell_s)}s</div>
      )}

      <div className="mt-2 border-t border-slate-800 px-3 pt-2">
        <div className="flex items-center justify-between text-[11px] text-slate-400">
          <span className="font-semibold uppercase tracking-wider">What if</span>
          <span className="flex gap-1">
            {[1, 2, 3].map((k) => (
              <button key={k} onClick={() => setExtra(k)}
                className={`rounded px-2 py-0.5 ${extra === k ? "bg-sky-600 text-white" : "bg-slate-800 hover:bg-slate-700"}`}>+{k}</button>
            ))}
          </span>
        </div>
        <div className="h-24">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 6, right: 4, left: -22, bottom: 0 }}>
              <XAxis dataKey="t" tick={{ fontSize: 9, fill: "#64748b" }} tickFormatter={(t) => `${t}m`} interval={9} />
              <YAxis tick={{ fontSize: 9, fill: "#64748b" }} allowDecimals={false} />
              <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }}
                labelFormatter={(t) => `in ${t} min`} formatter={(v, n) => [Math.round(v), n === "now" ? `${shuttle.active} shuttles` : `${shuttle.active + extra} shuttles`]} />
              <Area dataKey="now" stroke="#f87171" fill="#f8717133" strokeWidth={2} isAnimationActive={false} />
              <Area dataKey="more" stroke="#38bdf8" fill="#38bdf822" strokeWidth={2} isAnimationActive={false} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
        {at15 && (
          <div className="flex items-center justify-between pb-3 text-[11px] text-slate-300">
            <span>
              Queue in 15 min: <b className="text-red-300">{Math.round(at15.now)}</b> → <b className="text-sky-300">{Math.round(at15.more)}</b> with +{extra}
            </span>
            <button className="rounded-md bg-sky-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-sky-500"
              onClick={() => deploy(shuttle.active + extra)}>Deploy +{extra}</button>
          </div>
        )}
      </div>
    </Panel>
  );
}
