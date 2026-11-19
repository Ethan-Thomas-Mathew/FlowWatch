// Right column: recommendations, alerts and the driver guidance signs.
import { postJSON } from "../api";
import { ago, Chip, Panel } from "./ui";

const KIND = {
  redirect: { icon: "↪", label: "Parking", ring: "border-sky-500/40 bg-sky-500/10" },
  gate: { icon: "⛙", label: "Gates", ring: "border-amber-500/40 bg-amber-500/10" },
  shuttle: { icon: "🚌", label: "Shuttles", ring: "border-violet-500/40 bg-violet-500/10" },
};

export function RecommendationsPanel({ recs, shuttle }) {
  return (
    <Panel title="Recommended actions" right={<span className="text-[11px] text-slate-500">{recs.length}</span>} bodyClass="overflow-y-auto scroll-thin">
      {recs.length === 0 && <p className="p-3 text-sm text-slate-500">No action needed right now.</p>}
      <ul className="space-y-2 p-2">
        {recs.map((r) => {
          const k = KIND[r.kind] || KIND.gate;
          return (
            <li key={r.key} className={`rounded-lg border p-2.5 ${k.ring}`}>
              <div className="mb-1 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                <span className="text-sm">{k.icon}</span>{k.label}
                {r.priority === 1 && <span className="rounded bg-red-500/20 px-1 text-red-300">now</span>}
              </div>
              <p className="text-[13px] leading-snug text-slate-100">{r.message}</p>
              {r.kind === "shuttle" && r.extra > 0 && (
                <button className="mt-2 rounded-md bg-violet-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-violet-500"
                  onClick={() => postJSON("/api/shuttles", { active: shuttle.active + r.extra })}>
                  Deploy {r.extra} shuttle{r.extra > 1 ? "s" : ""}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

export function AlertsPanel({ alerts }) {
  return (
    <Panel title="Active alerts" right={<span className="text-[11px] text-slate-500">{alerts.length}</span>} bodyClass="overflow-y-auto scroll-thin">
      {alerts.length === 0 && <p className="p-3 text-sm text-slate-500">No active alerts.</p>}
      <ul className="divide-y divide-slate-800/70">
        {alerts.map((a) => (
          <li key={a.key} className="flex items-start gap-2 px-3 py-2">
            <Chip value={a.level} />
            <div className="min-w-0 flex-1">
              <p className="text-[12px] leading-snug text-slate-200">{a.message}</p>
              <p className="text-[10px] text-slate-500">{ago(a.raised_at)}</p>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

const LED = { full: "text-red-400", go: "text-emerald-400", ok: "text-amber-300", warn: "text-amber-400" };

export function SignsPanel({ signs }) {
  return (
    <Panel title="Driver guidance signs (at the gates)">
      <div className="grid grid-cols-2 gap-2 p-2">
        {signs.map((s) => (
          <div key={s.gate_id} className="rounded-md border-4 border-slate-700 bg-black p-2 shadow-inner">
            <div className="led mb-1 text-[9px] text-slate-500">{s.gate.toUpperCase()}</div>
            {s.lines.map((l, i) => (
              <div key={i} className={`led truncate text-[12px] font-bold leading-5 ${LED[l.style]}`}>{l.text}</div>
            ))}
          </div>
        ))}
      </div>
    </Panel>
  );
}
