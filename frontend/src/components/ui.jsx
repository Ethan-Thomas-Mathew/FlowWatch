// Small shared building blocks for the dashboard.

export function Panel({ title, right, children, className = "", bodyClass = "" }) {
  return (
    <section className={`flex min-h-0 shrink-0 flex-col rounded-xl border border-slate-800 bg-slate-900/70 ${className}`}>
      {title && (
        <header className="flex items-center justify-between border-b border-slate-800 px-3 py-2">
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{title}</h2>
          {right}
        </header>
      )}
      <div className={`min-h-0 flex-1 ${bodyClass}`}>{children}</div>
    </section>
  );
}

const CHIP = {
  clear: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  ok: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  moderate: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  heavy: "bg-red-500/15 text-red-300 ring-red-500/30",
  warning: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  critical: "bg-red-500/20 text-red-300 ring-red-500/40",
  info: "bg-sky-500/15 text-sky-300 ring-sky-500/30",
  offline: "bg-red-500/20 text-red-300 ring-red-500/40",
  frozen: "bg-red-500/20 text-red-300 ring-red-500/40",
  reconnecting: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  unknown: "bg-slate-500/15 text-slate-400 ring-slate-500/30",
};

export function Chip({ value, children }) {
  return (
    <span className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-semibold uppercase ring-1 ${CHIP[value] || CHIP.unknown}`}>
      {children || value}
    </span>
  );
}

export function Bar({ pct, color }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
      <div className="h-full rounded-full transition-all duration-700" style={{ width: `${Math.min(pct || 0, 100)}%`, background: color }} />
    </div>
  );
}

export function SourceTag({ source }) {
  if (!source) return null;
  const sim = source === "scenario";
  return (
    <span className={`text-[9px] uppercase tracking-wide ${sim ? "text-fuchsia-300" : "text-slate-500"}`}>
      {sim ? "simulated" : source}
    </span>
  );
}

export function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  return `${Math.floor(s / 3600)}h ago`;
}
