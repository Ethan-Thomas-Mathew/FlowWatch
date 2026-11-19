# FlowWatch — Intelligent Traffic, Parking & Shuttle Management

> Monitor vehicle movement, congestion, parking occupancy and shuttle boarding queues using cameras.
> Provide alerts and operational insights to help teams manage access roads, guide vehicles towards
> available parking and adjust shuttle deployment.

FlowWatch watches 6 camera feeds with YOLO. It turns what it sees into a few numbers per second
(cars crossing a line, occupied parking slots, people in a queue). A decision engine then combines
those numbers into **recommendations, not only alerts**:

> *"Lot A is 95% full and Gate 1 is congested. Redirect vehicles to Lot B via Gate 2.
> Shuttle Stop 1 queue is 41 people with about 10 min wait. Deploy 2 extra shuttles."*

### ▶ [Try the interactive demo](https://ethan-thomas-mathew.github.io/FlowWatch/)
Runs in your browser, nothing to install. It replays the real YOLO output recorded from the 6 camera clips,
and **Demo scenario** plays a simulated morning rush so you can watch the forecasts, redirects and shuttle
advice happen. Try the **What if** buttons and **Deploy**.

![dashboard](docs/dashboard.png)

## What it does

| Area | How |
|---|---|
| **Vehicle movement & congestion** | YOLO + ByteTrack follow every vehicle. Vehicles crossing a virtual count line give **flow** (vehicles/min); vehicles in view give **density**. Congestion is **heavy** when density is high but flow is low. |
| **Parking occupancy** | **Lot A (overhead drone view):** 240 individual slot polygons. A slot is occupied when a vehicle's centre is inside it, and it only changes after 3 checks in a row (no flicker). Drone drift is corrected by aligning every frame to a reference picture. **Lot B (angled view):** vehicles counted inside the lot zone against its capacity. |
| **Shuttle queue** | People whose feet are inside the queue zone are counted. Tracking IDs measure how long each person has been there and how many walk in per minute. |
| **Alerts** | Lot nearly full (on at 90%, off only below 80% = hysteresis), lot filling fast, heavy congestion, long shuttle wait, camera offline / frozen. |
| **Forecast** | Straight-line trend of the last 5 minutes → *"Lot A full in ~6 min"*. No heavy ML. |
| **Redirect** | PostGIS finds the **nearest lot with free spaces** (real ground distance) and which gate to use. |
| **Shuttles** | Queueing estimate: wait ≈ people ÷ (shuttles × capacity ÷ round-trip time). Recommends the smallest fleet that keeps up with arrivals and keeps the wait under target. **What-if** control shows the queue for the next 30 min with +1/+2/+3 shuttles. |
| **Driver guidance** | LED-style signs per gate: *"LOT A FULL → LOT B 78 FREE"*. |
| **Camera health** | Each camera reports whether it is connected and whether its picture changes; offline / frozen cameras raise alerts. If the RTSP server dies, cameras fall back to the video files automatically. |
| **Privacy** | Only counts and box positions leave the vision worker. No video, faces or number plates are stored. |

## Required stack (all used)

| Layer | Used for |
|---|---|
| React.js + Tailwind CSS | dashboard (`frontend/`) |
| Python, OpenCV, YOLO | vision worker (`vision/`). Ultralytics YOLO11: standard COCO model for roads and people, the official **aerial (DOTA) YOLO11-OBB** model for the top-down parking lots |
| Python, FastAPI | backend + decision engine (`backend/`) |
| PostgreSQL + PostGIS | venue geometry, nearest-lot query, history (`backend/schema.sql`) |
| Leaflet + OpenStreetMap | venue map |
| WebSockets | live push from backend to dashboard (`/ws`, every second) |
| CCTV / IP cameras via RTSP | recorded clips replayed as real RTSP cameras by MediaMTX (`streams/`) |

Extra tools: ByteTrack (comes with Ultralytics), MediaMTX + ffmpeg (simulate the RTSP cameras), Recharts (charts).

## How it fits together

```mermaid
flowchart LR
  subgraph Cameras["Cameras (simulated)"]
    V[video clips] -->|ffmpeg loop| M[MediaMTX<br/>RTSP server :8554]
  end
  M -->|rtsp://.../cam-lot-a| W
  subgraph W["Vision worker (Python, OpenCV, YOLO)"]
    T[Traffic: count lines, flow, density]
    P[Parking: slot polygons / lot zone]
    Q[Queue: people, time in zone]
  end
  W -->|small JSON events, 1/s| B[FastAPI backend<br/>decision engine]
  W -.->|annotated MJPEG :8001| D
  B <-->|SQL + PostGIS| DB[(PostgreSQL<br/>PostGIS)]
  B -->|WebSocket /ws, 1/s| D[React + Tailwind + Leaflet<br/>dashboard]
  D -->|REST: mode, shuttles, what-if| B
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). 5-minute demo: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Folder structure

```
flowwatch/
├─ config/
│  ├─ cameras.yaml        cameras: source, model, speed
│  ├─ zones/*.json        count lines, parking slots, queue zone per camera (drawn with tools/draw_zones.py)
│  ├─ ref/*.jpg           reference frame per camera (for drift correction)
│  ├─ venue.yaml          map: gates, roads, lots, stop, camera positions
│  └─ rules.yaml          ALL thresholds of the decision engine (editable while running)
├─ media/                 the 6 clips converted to 1280x720 (not in git)
├─ models/                YOLO weights (not in git)
├─ streams/               MediaMTX config + start script (fake RTSP cameras)
├─ vision/                worker.py, analyzers.py, sources.py, zones.py
├─ backend/               main.py (FastAPI), engine.py, scenario.py, db.py, seed.py, schema.sql
├─ frontend/              React dashboard (src/), built version in dist/
├─ tools/                 prepare_clips.py, draw_zones.py, accuracy_check.py
├─ docs/                  ARCHITECTURE.md, DEMO_SCRIPT.md
├─ replay_cameras.py      replays recorded YOLO output (for PCs that block PyTorch)
├─ replay_metrics/        the per-frame numbers YOLO measured on each clip
└─ start_all.bat          one-click demo start
```

---

## Setup on Windows (one time)

Open **PowerShell** or **Command Prompt** for every step. When a step installs something new, close the terminal and open a new one afterwards.

### 1. Install the tools

```bat
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
winget install Gyan.FFmpeg
```
Check: `python --version` (3.12.x), `node --version` (v20+), `ffmpeg -version`.

### 2. Install the database (pick ONE)

**A. Docker (easiest if you have Docker Desktop)**
```bat
cd "C:\Cogno Valley\Assesment 2\flowwatch"
docker compose up -d
```

**B. Normal Windows install**
1. Install PostgreSQL 16 from https://www.postgresql.org/download/windows/ (remember the password you set for `postgres`).
2. At the end the installer offers **Stack Builder** → choose your PostgreSQL 16 → *Spatial Extensions* → **PostGIS 3.x Bundle** → install.
3. Open **SQL Shell (psql)** from the Start menu, log in as `postgres`, and paste:
   ```sql
   CREATE USER flowwatch WITH PASSWORD 'flowwatch';
   CREATE DATABASE flowwatch OWNER flowwatch;
   \c flowwatch
   CREATE EXTENSION postgis;
   ```

### 3. Get MediaMTX (the fake RTSP camera server)

Download `mediamtx_..._windows_amd64.zip` from https://github.com/bluenviron/mediamtx/releases ,
open the zip and copy **mediamtx.exe** into the `streams` folder.

### 4. Python environment (with GPU)

```bat
cd "C:\Cogno Valley\Assesment 2\flowwatch"
python -m venv .venv
.venv\Scripts\activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt
python -c "import torch; print('GPU:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
```
You want to see `GPU: True NVIDIA GeForce RTX 4050 ...`. If it says `False`, update the NVIDIA driver,
or pick the matching command at https://pytorch.org/get-started/locally/ (Windows, Pip, CUDA).

### 5. Load the venue into the database

```bat
python -m backend.seed
```
Expected: `Venue 'BIEC Bengaluru (demo venue)' loaded: 2 gates, 3 roads, 3 lots, 1 stops, 6 cameras, 240 parking slots.`

### 6. Dashboard

A ready-built dashboard is already in `frontend/dist`. To rebuild it after changing the React code:
```bat
cd frontend
npm install
npm run build
cd ..
```

The clips in `media/` are already prepared. If you ever change the originals, run `python tools/prepare_clips.py`.

---

## Run the demo

Database running (Docker container or the PostgreSQL service), then double-click **`start_all.bat`**.
It opens three windows (cameras, backend, vision) and then the dashboard at **http://127.0.0.1:8000**.

Or start the parts yourself, each in its own terminal:

| Window | Command |
|---|---|
| 1. fake cameras | `streams\start_streams.bat` |
| 2. backend | `start_backend.bat` |
| 3. vision | `start_vision.bat` (add `--source file` to skip RTSP, `--fps-scale 0.5` to keep the laptop cooler) |
| dashboard | open http://127.0.0.1:8000 |

Test a camera in VLC: *Media → Open Network Stream →* `rtsp://127.0.0.1:8554/cam-lot-a`.

### Camera data vs demo scenario

- **Camera data** (default): every number comes from YOLO on the camera clips.
- **Demo scenario** (button at the top): the clips are only 14–60 s long and loop, so a lot never really
  fills up and a queue never grows for 15 minutes. The scenario plays a **simulated 30-minute morning rush in
  6 minutes** so the forecast, alerts, redirects and shuttle advice can be shown. Everything simulated is
  labelled *SIMULATED* in pink. The shuttle queue in the scenario is calculated from arrivals minus boarding,
  so pressing **Deploy** really makes it shrink.

### No PyTorch on this PC? Replay mode

Some managed or locked-down Windows PCs block the PyTorch libraries that YOLO needs. The rest still works:

1. once: `python tools\make_replay_frames.py` (creates `replay_frames/` from the annotated demo clips)
2. `start_backend.bat`, then `start_replay.bat` (instead of `start_vision.bat`)

`replay_cameras.py` uses only the Python standard library. It serves the YOLO-annotated frames as the camera
views and sends the per-frame numbers YOLO measured (`replay_metrics/`) to the backend, so the dashboard shows
the real measured values. The header shows a **REPLAY** badge while it runs. Without PostgreSQL the backend
falls back to in-memory mode automatically.

### Browser demo (GitHub Pages)

`frontend/src/demo/engine.js` is a JavaScript port of the decision engine (`backend/engine.py` +
`backend/scenario.py`). Building the dashboard with `VITE_DEMO=1` makes it answer the API calls in the browser,
so it can be hosted as static files:

```bat
cd frontend
set VITE_DEMO=1
npx vite build --base=./ --outDir dist-demo
```

Differences from the full system: camera numbers are replayed (not live YOLO), the nearest-lot distance is
straight-line between lot centres (not PostGIS), and nothing is stored.

## Changing things

| I want to… | Do this |
|---|---|
| change a threshold (e.g. lot alert at 85%) | edit `config/rules.yaml` — the backend re-reads it within seconds |
| move the venue / markers | click the map (coordinates appear bottom-left, click to copy) → paste into `config/venue.yaml` → `python -m backend.seed` |
| redraw a count line, slots or the queue area | `python tools/draw_zones.py CAM-LOT-A` (keys are shown in the window) |
| use a real IP camera | in `config/cameras.yaml` set the camera's `stream` to its path, or `rtsp_base` to the camera address |
| save GPU | set `enabled: false` on CAM-ROAD-3, or start with `--fps-scale 0.5` |

## REST / WebSocket API

| | |
|---|---|
| `POST /api/events` | vision worker → backend (list of camera events) |
| `WS /ws` | full live snapshot every second |
| `GET /api/snapshot` | the same snapshot over REST |
| `GET /api/venue` | map layers as GeoJSON straight from PostGIS |
| `GET /api/history?minutes=15` | chart data |
| `GET /api/alerts`, `GET /api/recommendations` | history including cleared alerts |
| `GET /api/lots`, `/api/roads`, `/api/cameras`, `/api/config` | current status / config |
| `GET /api/lots/LOT-A/slots` | per-slot occupancy with slot polygons (PostGIS) |
| `GET /api/whatif/shuttle?extra=2` | predicted queue for the next 30 min |
| `POST /api/shuttles {"active": 4}` | deploy / release shuttles |
| `POST /api/mode {"mode": "scenario"}` | switch live / scenario (also restarts the scenario) |

Interactive API docs: http://127.0.0.1:8000/docs

## Accuracy

`tools/accuracy_check.py` runs the analysis on a clip at a fixed rate (same result every time) and saves an annotated video or picture to `accuracy/`.

| Check | Result |
|---|---|
| Lot A slot occupancy, one frame, compared slot by slot with the picture | system: 214 of 240 occupied; **2 clear mistakes in 240 slots (~99%)** + 1 long van covering 3 slots |
| Highway (CAM-ROAD-3), vehicles crossing the line in 30 s | system: 40 → *hand count: fill in* |

To do the hand count: `python tools/accuracy_check.py CAM-ROAD-3 --seconds 30`, watch
`accuracy/CAM-ROAD-3_check.mp4` and count vehicles crossing the orange line, then
`python tools/accuracy_check.py CAM-ROAD-3 --seconds 30 --truth <your count>`.

## Limits (stated openly)

- **Recorded footage simulates the cameras** (free stock clips). The clips come from different real places and are mapped onto one demo venue (BIEC Bengaluru).
- **Short clips loop**, so trends from live footage are flat; the demo scenario exists for that reason and is labelled as simulated.
- **Small or far-away vehicles are missed**; motorbikes behind tree branches (CAM-ROAD-1) break tracks.
- **Lot B** uses zone counting (angled view, slots hard to draw), so it is less exact than Lot A's slot check, and its capacity (210) is an estimate.
- **Night, rain and glare lower accuracy.** Not tested on such footage.
- **Each new camera needs a one-time setup**: draw its lines / slots / queue area with `tools/draw_zones.py`.
- **Queue wait time is an estimate** (queue ÷ shuttle capacity per minute). The camera can only *measure* time in the zone up to the clip length.
- **Map tiles need internet**. Everything else runs offline from local files.

## Troubleshooting

| Problem | Fix |
|---|---|
| `mediamtx.exe not found` | step 3 |
| cameras show *(file)* in the vision window | MediaMTX is not running; it still works (direct file mode). Start `streams\start_streams.bat`. |
| `connection refused ... 5432` | database not running: `docker compose up -d` or start the *postgresql-x64-16* service |
| dashboard says *Connecting to the backend* | start `start_backend.bat` |
| camera view says *not available* | start `start_vision.bat` |
| everything is slow / laptop hot | `start_vision.bat --fps-scale 0.5`, or disable CAM-ROAD-3 in `config/cameras.yaml` |
| `GPU: False` | step 4 (NVIDIA driver / CUDA build of torch) |
