# 5-minute demo script

**Before the call (10 min early)**
1. Start the database (Docker Desktop or the PostgreSQL service).
2. Double-click `start_all.bat`. Wait until the vision window prints camera fps lines.
3. In the dashboard press **Camera data** so everything starts clean.
4. Close other apps, plug in the charger, set Windows to *Best performance*.
5. Share **only the browser window**, full screen (F11), at 100% zoom.

---

### 0:00 – 0:30 · The problem
> "Event venues lose time at three points: the access roads, the parking lots and the shuttle stop.
> Staff usually only see one camera at a time. FlowWatch watches all the cameras and tells the team **what to do**."

### 0:30 – 1:30 · Camera data (real YOLO output)
- Click the **Lot A** camera dot on the map. The camera view shows 240 slots, red = occupied, green = free.
  > "This is an overhead lot. The normal YOLO model couldn't find these cars at all, so I used Ultralytics' aerial YOLO model. Every slot is checked separately, and a slot only changes after 3 checks in a row."
- Point at the **Parking** panel: Lot A is about 88–90% full, *source: camera*.
- Click **ROAD-1** in the camera tabs: the orange count line, flow per minute, vehicles in view.
- Click **STOP-1**: people inside the queue zone, with their time in the zone.
  > "Only these numbers go to the backend, never the video. No faces or plates are stored."

### 1:30 – 3:30 · The decision engine (demo scenario)
- Press **Demo scenario**.
  > "The clips are only a few seconds long, so to show what happens over a busy half hour I replay a simulated
  > morning rush, 5 times faster. Everything simulated is marked in pink."
- Around **T+5 min**: Lot A shows *full in ~11 min*. An info alert appears. **Forecast.**
- Around **T+8 min**: a **redirect** recommendation appears *before* the lot is full. On the map Lot B gets a blue dashed outline
  (*redirect here*). The Gate 1 sign says *LOT A FULL → LOT B ... FREE*.
  > "PostGIS picks the nearest lot that still has space, measured in real metres, and the gate to use."
- Around **T+12–15 min**: Gate 1 turns **red (heavy)**. The engine suggests sending arrivals to Gate 2. The summary bar
  reads like a radio message to the team.
- **Shuttles**: queue rising, wait about 10 min. Open **What if +2** → *queue in 15 min: 95 → 35*.
  Press **Deploy 2 shuttles** in the recommendation. Over the next minute the queue and the wait drop.
  > "So the operator can test a decision before making it, then apply it."

### 3:30 – 4:15 · Reliability
- In the vision window you can say: "If the RTSP server crashes, every camera falls back to its file automatically."
  (Optional live: close the *cameras* window. After about 20 s the camera list shows *file fallback* and everything keeps working.)
- Camera health panel: a camera that stops or freezes raises a critical alert.
- `config/rules.yaml`: every threshold is a config value; the backend re-reads it while running.

### 4:15 – 5:00 · Honest limits + close
- Accuracy: Lot A, 2 wrong slots out of 240 on a checked frame (~99%). Highway count vs my hand count: __%.
- Limits: recorded clips, far or small vehicles missed, night and rain not tested, each camera needs a one-time zone setup.
> "Next steps would be real RTSP cameras, a model fine-tuned on the venue's own footage, and pushing the sign text to real roadside signs."

---

## Backup recording (do this once everything works)
1. Press **Win + Alt + R** (Xbox Game Bar) to start recording the browser window, or use OBS Studio.
2. Follow the script above (about 5 min). Press **Win + Alt + R** again to stop.
3. The video is saved in *Videos → Captures*. Keep it on the desktop and on Google Drive.
4. If anything fails during the live call, say so calmly and play the recording.
