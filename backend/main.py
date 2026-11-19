"""
FlowWatch backend (FastAPI).

    uvicorn backend.main:app --port 8000          (run from the project folder)

  POST /api/events                 vision worker sends camera numbers here (once per second)
  WS   /ws                         live snapshot pushed to the dashboard every second
  GET  /api/snapshot               the same snapshot over REST
  GET  /api/venue                  map layers as GeoJSON (from PostGIS)
  GET  /api/history?minutes=15     chart data
  GET  /api/alerts                 alert history (raised + cleared)
  GET  /api/recommendations        recommendation history
  GET  /api/cameras  /api/lots  /api/roads  /api/config
  GET  /api/whatif/shuttle?extra=1 predicted queue with N extra shuttles
  POST /api/shuttles {"active": 3} operator deploys / releases shuttles
  POST /api/mode {"mode": "scenario"} switch between live cameras and demo scenario
If frontend/dist exists (npm run build) the dashboard is served at http://127.0.0.1:8000
"""
import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db
from .engine import PROJECT, Engine

engine: Engine | None = None
clients: set[WebSocket] = set()
latest_snapshot: dict = {}


async def engine_loop():
    global latest_snapshot
    while True:
        try:
            latest_snapshot = await asyncio.to_thread(engine.tick)
            message = json.dumps(latest_snapshot, default=float)
            for ws in list(clients):
                try:
                    await ws.send_text(message)
                except Exception:
                    clients.discard(ws)
        except Exception as e:
            print(f"[engine] tick error: {e}")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    global engine
    db.open_pool(required=False)
    engine = Engine()
    task = asyncio.create_task(engine_loop())
    print("[backend] running. Dashboard: http://127.0.0.1:8000  (after npm run build)")
    yield
    task.cancel()
    db.close_pool()


app = FastAPI(title="FlowWatch", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ----------------------------------------------------------------- input
@app.post("/api/events")
def post_events(events: list[dict]):
    engine.ingest(events)
    return {"ok": True, "received": len(events)}


class ModeIn(BaseModel):
    mode: str


@app.post("/api/mode")
def set_mode(body: ModeIn):
    if body.mode not in ("live", "scenario"):
        raise HTTPException(400, "mode must be 'live' or 'scenario'")
    engine.set_mode(body.mode)
    return {"mode": body.mode}


class ShuttlesIn(BaseModel):
    active: int


@app.post("/api/shuttles")
def set_shuttles(body: ShuttlesIn):
    engine.set_shuttles(body.active)
    return {"active": engine.shuttles_active}


# ----------------------------------------------------------------- output
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    if latest_snapshot:
        await ws.send_text(json.dumps(latest_snapshot, default=float))
    try:
        while True:
            await ws.receive_text()      # we do not expect messages; this just keeps the socket open
    except WebSocketDisconnect:
        clients.discard(ws)


@app.get("/api/snapshot")
def snapshot():
    return latest_snapshot


@app.get("/api/venue")
def venue():
    return db.venue_geojson()


@app.get("/api/history")
def history(minutes: int = 15):
    rows = db.query("SELECT target_id, extract(epoch FROM ts) AS t, data FROM metrics "
                    "WHERE mode = %s AND ts > now() - make_interval(mins => %s) AND ts >= to_timestamp(%s) ORDER BY ts",
                    (engine.mode, minutes, engine.mode_started))
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r["target_id"], []).append({"t": float(r["t"]), **r["data"]})
    return out


@app.get("/api/alerts")
def alerts(limit: int = 50):
    return db.query("SELECT id, key, level, target_id, message, mode, extract(epoch FROM raised_at) AS raised_at, "
                    "extract(epoch FROM cleared_at) AS cleared_at FROM alerts ORDER BY raised_at DESC LIMIT %s", (limit,))


@app.get("/api/recommendations")
def recommendations(limit: int = 50):
    return db.query("SELECT id, kind, target_id, message, mode, extract(epoch FROM ts) AS ts FROM recommendations "
                    "ORDER BY ts DESC LIMIT %s", (limit,))


@app.get("/api/cameras")
def cameras():
    return latest_snapshot.get("cameras", [])


@app.get("/api/lots")
def lots():
    return latest_snapshot.get("lots", [])


@app.get("/api/lots/{lot_id}/slots")
def lot_slots(lot_id: str):
    return db.query("SELECT slot_no, occupied, ST_AsText(image_poly) AS polygon FROM parking_slots "
                    "WHERE lot_id = %s ORDER BY slot_no", (lot_id,))


@app.get("/api/roads")
def roads():
    return latest_snapshot.get("roads", [])


@app.get("/api/config")
def config():
    cams = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())
    return {"rules": engine.rules, "preview_port": cams.get("preview_port", 8001),
            "cameras": [{k: c.get(k) for k in ("id", "name", "type", "target", "model", "source")} for c in cams["cameras"]]}


@app.get("/api/whatif/shuttle")
def whatif(extra: int = 1):
    return engine.whatif(max(0, min(extra, 6)))


@app.get("/api/health")
def health():
    return {"ok": True, "time": time.time(), "mode": engine.mode, "database": "online" if db.ONLINE else "offline (in-memory mode)"}


# ------------------------------------------------------- built dashboard
DIST = PROJECT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
