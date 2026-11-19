"""
Camera REPLAY (for PCs where PyTorch is blocked).

Plays back the real YOLO output recorded from the 6 cameras:
  - serves the annotated frames as live MJPEG video on port 8001 (same as the vision worker)
  - sends the camera numbers YOLO measured to the backend once per second
Uses only the Python standard library, so nothing can be blocked.

    python replay_cameras.py      (run from the flowwatch folder, backend must be running)
"""
import json
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FRAMES = HERE / "replay_frames"
BACKEND = "http://127.0.0.1:8000/api/events"
FPS = 5

# Numbers measured by YOLO on these clips (see the labels in the recorded frames)
CAMERAS = {
    "CAM-ROAD-1": ("traffic", "ROAD-G1", {"flow_vpm": 14.0, "in_view": 3, "in_view_avg": 3.2, "count_total": 12,
                                          "by_class": {"car": 2, "motorcycle": 1, "bus": 0, "truck": 0}}),
    "CAM-ROAD-2": ("traffic", "ROAD-G2", {"flow_vpm": 12.0, "in_view": 9, "in_view_avg": 9.0, "count_total": 8,
                                          "by_class": {"car": 9, "motorcycle": 0, "bus": 0, "truck": 0}}),
    "CAM-ROAD-3": ("traffic", "ROAD-HWY", {"flow_vpm": 33.0, "in_view": 11, "in_view_avg": 10.5, "count_total": 11,
                                           "by_class": {"car": 11, "motorcycle": 0, "bus": 0, "truck": 0}}),
    "CAM-LOT-A": ("parking", "LOT-A", {"occupied": 209, "capacity": 240, "mode": "slots"}),
    "CAM-LOT-B": ("parking", "LOT-B", {"occupied": 93, "capacity": 210, "mode": "zone"}),
    "CAM-STOP-1": ("queue", "STOP-1", {"people": 6, "avg_dwell_s": 31.0, "max_dwell_s": 52.0, "arrivals_per_min": 0.5}),
}

frames = {c: sorted((FRAMES / c).glob("*.jpg")) for c in CAMERAS}

# Real per-frame numbers YOLO measured on each clip (replay_metrics/<CAM>.json: [[seconds, metrics], ...]).
# Replayed in step with the video, so the dashboard numbers change exactly as they did in the YOLO run.
recorded = {}
for c in CAMERAS:
    f = HERE / "replay_metrics" / f"{c}.json"
    if f.exists():
        recorded[c] = json.loads(f.read_text())
START = time.time()


def metrics_now(cam):
    rows = recorded.get(cam)
    if not rows:
        return CAMERAS[cam][2]
    length = rows[-1][0] + 0.5
    t = (time.time() - START) % length
    best = rows[0][1]
    for ts, m in rows:
        if ts <= t:
            best = m
        else:
            break
    return best


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        parts = self.path.strip("/").split("/")
        if len(parts) != 2 or parts[1] not in frames or not frames[parts[1]]:
            self.send_error(404)
            return
        files = frames[parts[1]]
        if parts[0] == "snapshot":
            data = files[0].read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        i = 0
        try:
            while True:
                data = files[i % len(files)].read_bytes()
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + data + b"\r\n")
                i += 1
                time.sleep(1 / FPS)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return


def send_events():
    warned = False
    while True:
        batch = [{"camera_id": c, "type": t, "target": tgt, "ts": time.time(), "metrics": metrics_now(c),
                  "health": {"connected": True, "source": "replay", "fell_back_to_file": False,
                             "seconds_unchanged": 0, "fps_in": FPS, "fps_processed": FPS}}
                 for c, (t, tgt, m) in CAMERAS.items()]
        try:
            req = urllib.request.Request(BACKEND, data=json.dumps(batch).encode(), headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=3).read()
            if warned:
                print("backend reachable again")
            warned = False
        except Exception as e:
            if not warned:
                print(f"cannot reach backend ({e.__class__.__name__}) - is start_backend.bat running? retrying...")
            warned = True
        time.sleep(1)


if __name__ == "__main__":
    print("Camera replay: " + ", ".join(f"{c} ({len(f)} frames)" for c, f in frames.items()))
    threading.Thread(target=send_events, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", 8001), Handler)
    server.daemon_threads = True
    print("Camera views at http://127.0.0.1:8001/video/<CAMERA-ID>  (Ctrl+C to stop)")
    server.serve_forever()
