// Left column: parking, roads, cameras.
import { pctColor } from "../api";
import { Bar, Chip, Panel, SourceTag } from "./ui";

export function ParkingPanel({ lots }) {
  return (
    <Panel title="Parking">
      <div className="space-y-3 p-3">
        {lots.map((l) => (
          <div key={l.id}>
            <div className="mb-1 flex items-baseline justify-between">
              <span className="text-sm font-semibold text-slate-100">{l.name}</span>
              <span className="text-sm font-bold tabular-nums" style={{ color: pctColor(l.pct) }}>
                {l.pct != null ? `${Math.round(l.pct)}%` : "–"}
              </span>
            </div>
            <Bar pct={l.pct} color={pctColor(l.pct)} />
            <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
              <span className="tabular-nums">
                {l.occupied ?? "–"}/{l.capacity} · <b className="text-slate-200">{l.free ?? "–"} free</b>
              </span>
              <span className="flex items-center gap-2">
                {l.minutes_to_full != null && l.minutes_to_full <= 30 && (
                  <span className="font-semibold text-amber-300">full in ~{Math.round(l.minutes_to_full)}m</span>
                )}
                {l.trend_per_min != null && Math.abs(l.trend_per_min) >= 0.1 && l.minutes_to_full == null && (
                  <span>{l.trend_per_min > 0 ? "+" : ""}{l.trend_per_min.toFixed(1)}/min</span>
                )}
                <SourceTag source={l.source} />
              </span>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function RoadsPanel({ roads }) {
  return (
    <Panel title="Access roads">
      <table className="w-full text-[12px]">
        <thead className="text-[10px] uppercase text-slate-500">
          <tr>
            <th className="px-3 py-1.5 text-left font-medium">Road</th>
            <th className="px-1 text-right font-medium">In view</th>
            <th className="px-1 text-right font-medium">Flow/min</th>
            <th className="px-3 text-right font-medium">Level</th>
          </tr>
        </thead>
        <tbody>
          {roads.map((r) => (
            <tr key={r.id} className="border-t border-slate-800/70">
              <td className="px-3 py-1.5 text-slate-200">
                {r.name}
                <div><SourceTag source={r.source} /></div>
              </td>
              <td className="px-1 text-right tabular-nums text-slate-300">{r.in_view ?? "–"}</td>
              <td className="px-1 text-right tabular-nums text-slate-300">{r.flow_vpm ?? "–"}</td>
              <td className="px-3 text-right"><Chip value={r.level} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

export function CamerasPanel({ cameras, selected, onSelect }) {
  const okCount = cameras.filter((c) => c.status === "ok").length;
  return (
    <Panel title="Camera health" right={<span className="text-[11px] text-slate-400">{okCount}/{cameras.length} ok</span>}>
      <ul className="divide-y divide-slate-800/70 text-[12px]">
        {cameras.map((c) => (
          <li key={c.id}>
            <button onClick={() => onSelect(c.id)}
              className={`flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-slate-800/60 ${selected === c.id ? "bg-slate-800/80" : ""}`}>
              <span>
                <span className="font-mono text-[11px] text-slate-200">{c.id}</span>
                <span className="ml-2 text-[10px] text-slate-500">
                  {c.fps != null ? `${c.fps} fps` : ""}{c.fell_back_to_file ? " · file fallback" : c.source ? ` · ${c.source}` : ""}
                </span>
              </span>
              <Chip value={c.status} />
            </button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
