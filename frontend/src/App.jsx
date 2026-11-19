// FlowWatch operations dashboard.
import { useEffect, useState } from "react";
import { DEMO, getJSON, postJSON, useLive } from "./api";
import { CameraViewer, TrendCharts } from "./components/CameraAndCharts";
import { AlertsPanel, RecommendationsPanel, SignsPanel } from "./components/OpsPanels";
import ShuttlePanel from "./components/ShuttlePanel";
import { CamerasPanel, ParkingPanel, RoadsPanel } from "./components/StatusPanels";
import { Panel } from "./components/ui";
import VenueMap from "./components/VenueMap";

function Clock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="tabular-nums">{now.toLocaleTimeString()}</span>;
}

function Header({ snap, connected }) {
  const mode = snap?.mode || "live";
  const setMode = (m) => postJSON("/api/mode", { mode: m });
  return (
    <header className="flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-950 px-4 py-2">
      <div className="flex items-center gap-3">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500">
          <svg viewBox="0 0 32 32" className="h-5 w-5"><path d="M6 23 L13 12 L18 18 L26 8" stroke="white" strokeWidth="3.2" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </div>
        <div>
          <h1 className="text-[15px] font-bold leading-tight text-white">FlowWatch</h1>
          <p className="text-[11px] leading-tight text-slate-400">Traffic, parking &amp; shuttle operations · {snap?.venue?.name || "…"}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[12px] text-slate-300">
        <div className="flex rounded-lg bg-slate-800 p-0.5">
          {[["live", "Camera data"], ["scenario", "Demo scenario"]].map(([m, label]) => (
            <button key={m} onClick={() => setMode(m)}
              className={`rounded-md px-3 py-1 font-semibold ${mode === m ? (m === "scenario" ? "bg-fuchsia-600 text-white" : "bg-sky-600 text-white") : "text-slate-400 hover:text-white"}`}>
              {label}
            </button>
          ))}
        </div>
        {mode === "live" && snap?.cameras?.some((c) => c.source === "replay") && (
          <span className="rounded-md bg-slate-700/60 px-2 py-0.5 text-[11px] font-semibold text-slate-200 ring-1 ring-slate-500/40"
            title="PyTorch is blocked on this PC, so the recorded YOLO output is replayed">
            REPLAY · recorded YOLO output
          </span>
        )}
        {mode === "live" && snap?.cameras?.some((c) => c.source === "file" || c.source === "rtsp") && (
          <span className="rounded-md bg-sky-700/40 px-2 py-0.5 text-[11px] font-semibold text-sky-100 ring-1 ring-sky-500/40">
            YOLO live · recorded clips as cameras
          </span>
        )}
        {mode === "scenario" && snap?.scenario && (
          <button onClick={() => setMode("scenario")} className="text-[11px] text-fuchsia-300 hover:text-fuchsia-200" title="Restart the scenario">
            ↻ restart
          </button>
        )}
        <span className="flex items-center gap-1.5">
          <span className={`h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-red-500 animate-pulse"}`} />
          {connected ? "connected" : "reconnecting…"}
        </span>
        <Clock />
      </div>
    </header>
  );
}

function DemoBar() {
  if (!DEMO) return null;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-sky-500/30 bg-sky-500/10 px-4 py-1.5 text-[12px] text-sky-100">
      <b>Interactive demo.</b>
      <span>Runs in your browser on the real YOLO output recorded from 6 camera clips. Try <b>Demo scenario</b>, the <b>What if</b> buttons and <b>Deploy</b>.</span>
      <a className="ml-auto font-semibold text-sky-300 underline hover:text-white" href="https://github.com/Ethan-Thomas-Mathew/FlowWatch" target="_blank" rel="noreferrer">Source on GitHub</a>
    </div>
  );
}

function SummaryBar({ snap }) {
  const sim = snap.mode === "scenario" && snap.scenario;
  const critical = snap.alerts.some((a) => a.level === "critical" || a.level === "warning");
  return (
    <div className={`flex shrink-0 items-center gap-3 border-b px-4 py-2 ${critical ? "border-amber-500/30 bg-amber-500/10" : "border-emerald-500/20 bg-emerald-500/5"}`}>
      {sim && (
        <span className="shrink-0 rounded-md bg-fuchsia-600/25 px-2 py-0.5 text-[11px] font-semibold text-fuchsia-200 ring-1 ring-fuchsia-500/40">
          SIMULATED RUSH · T+{snap.scenario.t_min.toFixed(1)} / {snap.scenario.length_min} min
        </span>
      )}
      <span className={`shrink-0 text-[11px] font-semibold uppercase tracking-wider ${critical ? "text-amber-300" : "text-emerald-300"}`}>
        {critical ? "Action needed" : "Status"}
      </span>
      <p className="text-[14px] font-medium text-slate-100 lg:truncate" title={snap.summary}>{snap.summary}</p>
    </div>
  );
}

export default function App() {
  const { snap, connected, history } = useLive();
  const [selectedCam, setSelectedCam] = useState("CAM-LOT-A");
  const [port, setPort] = useState(8001);

  useEffect(() => {
    getJSON("/api/config").then((c) => setPort(c.preview_port || 8001)).catch(() => {});
  }, []);

  if (!snap) {
    return (
      <div className="flex h-full flex-col">
        <Header snap={null} connected={connected} />
        <div className="flex flex-1 items-center justify-center text-slate-400">
          {connected ? "Waiting for data…" : "Connecting to the backend on port 8000…"}
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-y-auto lg:overflow-hidden">
      <Header snap={snap} connected={connected} />
      <DemoBar />
      <SummaryBar snap={snap} />
      <main className="grid grid-cols-1 gap-3 p-3 lg:min-h-0 lg:flex-1 lg:grid-cols-12">
        <div className="flex min-h-0 flex-col gap-3 scroll-thin pr-1 lg:col-span-3 lg:overflow-y-auto">
          <ParkingPanel lots={snap.lots} />
          <RoadsPanel roads={snap.roads} />
          <ShuttlePanel stop={snap.stops[0]} shuttle={snap.shuttle} mode={snap.mode} />
          <CamerasPanel cameras={snap.cameras} selected={selectedCam} onSelect={setSelectedCam} />
        </div>

        <div className="flex min-h-0 flex-col gap-3 lg:col-span-6">
          <Panel title="Venue map" className="h-[360px] min-h-0 !shrink lg:h-auto lg:flex-[1.15]"
            right={<span className="text-[10px] text-slate-500">click a camera dot to view it · click the map for coordinates</span>}>
            <VenueMap snap={snap} selectedCam={selectedCam} onSelectCam={setSelectedCam} />
          </Panel>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-5 lg:min-h-0 lg:flex-1">
            <div className="h-[300px] min-h-0 md:col-span-3 lg:h-auto"><CameraViewer cameras={snap.cameras} selected={selectedCam} onSelect={setSelectedCam} port={port} /></div>
            <div className="h-[300px] min-h-0 md:col-span-2 lg:h-auto"><TrendCharts history={history} /></div>
          </div>
        </div>

        <div className="flex min-h-0 flex-col gap-3 scroll-thin pr-1 lg:col-span-3 lg:overflow-y-auto">
          <RecommendationsPanel recs={snap.recommendations} shuttle={snap.shuttle} />
          <AlertsPanel alerts={snap.alerts} />
          <SignsPanel signs={snap.signs} />
        </div>
      </main>
    </div>
  );
}
