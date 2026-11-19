// Leaflet + OpenStreetMap view of the venue.
// Roads are coloured by congestion, lots by how full they are,
// the shuttle stop shows its queue and every camera is a clickable dot.
import { useEffect, useState } from "react";
import { CircleMarker, MapContainer, Polygon, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { getJSON, LEVEL_COLOR, pctColor } from "../api";

const flip = (coords) => coords.map(([lon, lat]) => [lat, lon]);   // GeoJSON is [lon, lat], Leaflet wants [lat, lon]

// Zoom the map once so every gate, road, lot and stop is visible on any screen size.
function FitVenue({ venue }) {
  const map = useMap();
  useEffect(() => {
    const pts = [];
    const add = (c) => pts.push([c[1], c[0]]);
    venue.lots.features.forEach((f) => f.geometry.coordinates[0].forEach(add));
    [...venue.gates.features, ...venue.stops.features].forEach((f) => add(f.geometry.coordinates));
    if (pts.length) map.fitBounds(pts, { padding: [24, 24] });
  }, [map, venue]);
  return null;
}

function ClickToCopy({ onPick }) {
  useMapEvents({ click: (e) => onPick([e.latlng.lat, e.latlng.lng]) });
  return null;
}

export default function VenueMap({ snap, selectedCam, onSelectCam }) {
  const [venue, setVenue] = useState(null);
  const [picked, setPicked] = useState(null);

  useEffect(() => {
    getJSON("/api/venue").then(setVenue).catch(() => setVenue(null));
  }, []);

  if (!snap || !venue) {
    return <div className="flex h-full items-center justify-center text-sm text-slate-500">Loading map…</div>;
  }
  const road = Object.fromEntries(snap.roads.map((r) => [r.id, r]));
  const lot = Object.fromEntries(snap.lots.map((l) => [l.id, l]));
  const stop = Object.fromEntries(snap.stops.map((s) => [s.id, s]));
  const cam = Object.fromEntries(snap.cameras.map((c) => [c.id, c]));
  const redirect = snap.recommendations.find((r) => r.kind === "redirect" && r.to_lot);

  return (
    <div className="relative h-full w-full overflow-hidden rounded-b-xl">
      <MapContainer center={snap.venue.center} zoom={snap.venue.zoom} className="dark-tiles h-full w-full" zoomControl={false} attributionControl>
        <TileLayer
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          maxZoom={19}
        />
        <ClickToCopy onPick={setPicked} />
        <FitVenue venue={venue} />

        {venue.roads.features.map((f) => {
          const r = road[f.properties.id] || {};
          const color = LEVEL_COLOR[r.level] || LEVEL_COLOR.unknown;
          return (
            <Polyline key={`${f.properties.id}-${r.level}`} positions={flip(f.geometry.coordinates)}
              pathOptions={{ color, weight: 8, opacity: 0.9, lineCap: "round" }}>
              <Tooltip className="fw-label" sticky>
                {f.properties.name}: {r.level || "no data"}
                {r.flow_vpm != null && ` · ${r.flow_vpm}/min · ${r.in_view} in view`}
              </Tooltip>
            </Polyline>
          );
        })}

        {venue.lots.features.map((f) => {
          const l = lot[f.properties.id] || {};
          const color = pctColor(l.pct);
          const isTarget = redirect && redirect.to_lot === f.properties.id;
          return (
            <Polygon key={`${f.properties.id}-${color}-${isTarget}`} positions={flip(f.geometry.coordinates[0])}
              pathOptions={{ color: isTarget ? "#38bdf8" : color, weight: isTarget ? 4 : 2, fillColor: color, fillOpacity: 0.35, dashArray: isTarget ? "8 6" : null }}>
              <Tooltip className="fw-label" permanent direction="center">
                {f.properties.name.replace(" (overflow)", "")} · {l.pct != null ? `${Math.round(l.pct)}%` : "–"}
                {isTarget ? " ⇠ redirect here" : ""}
              </Tooltip>
            </Polygon>
          );
        })}

        {venue.gates.features.map((f) => (
          <CircleMarker key={f.properties.id} center={flip([f.geometry.coordinates])[0]} radius={6}
            pathOptions={{ color: "#e2e8f0", fillColor: "#0f172a", fillOpacity: 1, weight: 2 }}>
            <Tooltip className="fw-label" permanent direction="top" offset={[0, -6]}>{f.properties.name}</Tooltip>
          </CircleMarker>
        ))}

        {venue.stops.features.map((f) => {
          const s = stop[f.properties.id] || {};
          const big = (s.est_wait_min || 0) >= 8;
          return (
            <CircleMarker key={`${f.properties.id}-${big}`} center={flip([f.geometry.coordinates])[0]} radius={9 + Math.min((s.people || 0) / 4, 14)}
              pathOptions={{ color: big ? "#ef4444" : "#a78bfa", fillColor: big ? "#ef4444" : "#a78bfa", fillOpacity: 0.35, weight: 2 }}>
              <Tooltip className="fw-label" permanent direction="right" offset={[10, 0]}>
                🚌 {f.properties.name}: {s.people ?? "–"} waiting{s.est_wait_min != null ? ` · ~${Math.round(s.est_wait_min)} min` : ""}
              </Tooltip>
            </CircleMarker>
          );
        })}

        {venue.cameras.features.map((f) => {
          const c = cam[f.properties.id] || {};
          const ok = c.status === "ok";
          const sel = selectedCam === f.properties.id;
          return (
            <CircleMarker key={`${f.properties.id}-${c.status}-${sel}`} center={flip([f.geometry.coordinates])[0]} radius={sel ? 7 : 5}
              eventHandlers={{ click: () => onSelectCam(f.properties.id) }}
              pathOptions={{ color: sel ? "#ffffff" : ok ? "#38bdf8" : "#ef4444", fillColor: ok ? "#0ea5e9" : "#ef4444", fillOpacity: 1, weight: sel ? 3 : 1.5 }}>
              <Tooltip className="fw-label" direction="top">📷 {f.properties.id} · {c.status || "no data"} (click to view)</Tooltip>
            </CircleMarker>
          );
        })}
      </MapContainer>

      <div className="pointer-events-none absolute left-2 top-2 z-[400] flex flex-col gap-1 rounded-lg bg-slate-950/80 px-2 py-1.5 text-[10px] text-slate-300">
        <div className="flex items-center gap-2"><span className="h-1.5 w-4 rounded bg-emerald-500" />clear / space</div>
        <div className="flex items-center gap-2"><span className="h-1.5 w-4 rounded bg-amber-500" />moderate / 75%+</div>
        <div className="flex items-center gap-2"><span className="h-1.5 w-4 rounded bg-red-500" />heavy / 90%+</div>
        <div className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-sky-500" />camera</div>
      </div>

      {picked && (
        <button
          className="absolute bottom-2 left-2 z-[400] rounded-md bg-slate-950/85 px-2 py-1 font-mono text-[10px] text-slate-300 hover:text-white"
          title="Copy for config/venue.yaml"
          onClick={() => navigator.clipboard?.writeText(`[${picked[0].toFixed(5)}, ${picked[1].toFixed(5)}]`)}
        >
          [{picked[0].toFixed(5)}, {picked[1].toFixed(5)}] · click to copy
        </button>
      )}
    </div>
  );
}
