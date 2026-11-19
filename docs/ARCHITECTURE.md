# FlowWatch architecture

```mermaid
flowchart TB
  subgraph CAM["1 · Cameras (CCTV / IP via RTSP)"]
    direction LR
    F1[road traffic.mp4] & F2[round about.mp4] & F3[traffic video 2.mp4] & F4[parking video 1.mp4] & F5[parking video 2.mp4] & F6[bus stop queue.mp4]
    F1 & F2 & F3 & F4 & F5 & F6 --> PREP[tools/prepare_clips.py<br/>1280x720 H.264] --> MTX[MediaMTX + ffmpeg<br/>looping RTSP streams<br/>rtsp://127.0.0.1:8554/cam-*]
  end

  subgraph VIS["2 · Vision worker  (vision/worker.py)"]
    direction TB
    SRC[VideoSource thread per camera<br/>keeps only the newest frame<br/>RTSP → file fallback, freeze check]
    SRC --> AN{analyzer by camera type}
    AN -->|traffic| TA[YOLO11 + ByteTrack<br/>count-line crossings → flow/min<br/>vehicles in view → density]
    AN -->|parking| PA[YOLO11-OBB aerial model<br/>drift correction<br/>slot polygons or lot zone<br/>3-check smoothing]
    AN -->|queue| QA[YOLO11 + ByteTrack people<br/>queue zone count<br/>time in zone, arrivals/min]
  end

  subgraph BE["3 · Backend  (FastAPI, backend/)"]
    direction TB
    EV[POST /api/events] --> ENG[Decision engine · every 1 s<br/>status · alerts with hysteresis<br/>5-min trend forecast<br/>redirect · shuttle queueing · signs]
    RULES[(config/rules.yaml<br/>all thresholds)] -.-> ENG
    SCN[scenario.py<br/>simulated rush] -.->|demo mode| ENG
    ENG --> WS[WebSocket /ws]
    ENG --> REST[REST: history, alerts, what-if, mode, shuttles]
  end

  DB[(PostgreSQL + PostGIS<br/>gates · roads · lots · parking_slots<br/>shuttle_stops · cameras<br/>observations · metrics · alerts · recommendations)]

  subgraph FE["4 · Dashboard  (React + Tailwind + Leaflet/OSM)"]
    MAP[map: roads by congestion, lots by fullness, stop queue, cameras]
    OPS[recommendations · alerts · gate signs]
    KPI[parking · roads · shuttles + what-if · camera health]
    VIEW[camera view · trend charts]
  end

  MTX --> SRC
  TA & PA & QA -->|JSON numbers only, 1/s| EV
  TA & PA & QA -.->|annotated MJPEG :8001<br/>never stored| VIEW
  ENG <-->|nearest lot with space<br/>ST_Distance on geography| DB
  EV -->|observations| DB
  WS --> MAP & OPS & KPI
  REST --> KPI & VIEW
```

## Data flow in one sentence

Camera → newest frame → YOLO → a few numbers per camera per second → backend → engine combines all cameras with
the rules → status, alerts and recommendations → pushed to the dashboard over a WebSocket and stored in PostgreSQL.

## Why these choices

| Decision | Reason |
|---|---|
| One YOLO model object **per camera** | each camera needs its own tracker memory (ByteTrack IDs) |
| One shared GPU lock | only one inference at a time → low, predictable GPU memory on a 6 GB laptop GPU |
| **Aerial YOLO11-OBB** for the parking lots | the normal COCO model detects 0 cars in the top-down Lot A clip (it labels them "cell phone"); the DOTA-trained aerial model finds ~230 |
| Slot **rows** instead of single slots | 240 slots = 12 drawn rows × 20 slots; each row is fitted to the detected cars |
| Drift correction (phase correlation) | the drone moves ~10 px during the clip, about half a parking slot |
| Wall-clock trend instead of ML | a 5-minute straight-line fit of occupancy is easy to explain and good enough for 10–15 min |
| Hysteresis on alerts (90% on / 80% off) | an alert does not flash on and off when a lot hovers around 90% |
| Annotated video goes worker → browser directly | the backend only ever receives numbers (privacy by design, low bandwidth) |
| PostGIS for redirects | `ORDER BY geom <-> src.geom` + `ST_Distance(geography)` gives real metres and scales to many lots |

## Tables

| Table | Holds |
|---|---|
| `gates`, `roads`, `lots`, `shuttle_stops`, `cameras` | venue geometry (SRID 4326) |
| `parking_slots` | each slot's polygon in camera pixels (SRID 0) + current occupied flag |
| `observations` | every camera event (JSON numbers + camera health) |
| `metrics` | 5-second summaries made by the engine (charts) |
| `alerts` | raised / cleared alerts with times |
| `recommendations` | every recommendation when its text changes |
