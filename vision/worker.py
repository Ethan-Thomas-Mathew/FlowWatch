"""
Vision worker: reads every camera, runs the right analyzer and sends small
JSON events to the backend once per second.

Run from the project folder:
    python -m vision.worker                      (all cameras, RTSP)
    python -m vision.worker --source file        (read the mp4 files directly, no MediaMTX needed)
    python -m vision.worker --cameras CAM-LOT-A  (just one camera)

It also serves the annotated camera pictures for the dashboard:
    http://127.0.0.1:8001/video/CAM-LOT-A      (live MJPEG stream)
"""
import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import httpx
import yaml

from .analyzers import ANALYZERS
from .sources import VideoSource
from .zones import PROJECT, load_zones

MODELS_DIR = PROJECT / "models"


def pick_device():
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0", True
    except Exception:
        pass
    return "cpu", False


# ---------------------------------------------------------------------------
class PreviewHub:
    """Keeps the newest annotated JPEG for each camera (for the dashboard)."""

    def __init__(self):
        self.jpegs, self.cond = {}, threading.Condition()

    def publish(self, cam_id, img):
        small = cv2.resize(img, (960, 540))
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            with self.cond:
                self.jpegs[cam_id] = buf.tobytes()
                self.cond.notify_all()

    def wait_next(self, cam_id, timeout=2.0):
        with self.cond:
            self.cond.wait(timeout)
            return self.jpegs.get(cam_id)


def start_preview_server(hub, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parts = self.path.strip("/").split("/")
            if len(parts) == 2 and parts[0] in ("video", "snapshot"):
                cam = parts[1]
                if parts[0] == "snapshot":
                    jpg = hub.jpegs.get(cam)
                    if not jpg:
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(jpg)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                try:
                    while True:
                        jpg = hub.wait_next(cam)
                        if jpg:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    return
            else:
                self.send_error(404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[preview] camera views at http://127.0.0.1:{port}/video/<CAMERA-ID>")


# ---------------------------------------------------------------------------
class EventSender(threading.Thread):
    """Sends the newest metrics of every camera to the backend once per second.
    If the backend is down we just keep the newest values and try again later."""

    def __init__(self, backend_url):
        super().__init__(daemon=True)
        self.url = backend_url.rstrip("/") + "/api/events"
        self.latest, self.lock, self.warned = {}, threading.Lock(), False

    def put(self, event):
        with self.lock:
            self.latest[event["camera_id"]] = event

    def run(self):
        client = httpx.Client(timeout=3)
        while True:
            time.sleep(1)
            with self.lock:
                batch = list(self.latest.values())
            if not batch:
                continue
            try:
                client.post(self.url, json=batch).raise_for_status()
                if self.warned:
                    print("[events] backend reachable again")
                self.warned = False
            except Exception as e:
                if not self.warned:
                    print(f"[events] cannot reach backend at {self.url} ({e.__class__.__name__}); will keep trying")
                self.warned = True


# ---------------------------------------------------------------------------
class CameraWorker(threading.Thread):
    def __init__(self, cam, cfg, source_override, fps_scale, device, half, sender, hub, lock):
        super().__init__(daemon=True)
        self.cam, self.sender, self.hub = cam, sender, hub
        self.device, self.half, self.gpu_lock = device, half, lock
        prefer = source_override or cam.get("source", "rtsp")
        rtsp = f"{cfg['rtsp_base'].rstrip('/')}/{cam['stream']}"
        self.source = VideoSource(rtsp, PROJECT / cam["file"], prefer=prefer)
        self.period = 1.0 / max(cam.get("detect_fps", 5) * fps_scale, 0.1)
        from ultralytics import YOLO
        self.model = YOLO(str(MODELS_DIR / cam["model"]))      # one model per camera = one tracker per camera
        self.analyzer = ANALYZERS[cam["type"]](cam, load_zones(cam["id"]))
        self.proc_fps = 0.0

    def run(self):
        self.source.start()
        last_no, done, t0 = 0, 0, time.time()
        last_metrics, last_send = {}, 0
        while True:
            start = time.time()
            no, frame = self.source.latest()
            if frame is not None and no != last_no:
                last_no = no
                try:
                    with self.gpu_lock:
                        metrics, img = self.analyzer.process(self.model, frame, self.cam)
                    last_metrics = metrics
                    self.hub.publish(self.cam["id"], img)
                    done += 1
                except Exception as e:
                    print(f"[{self.cam['id']}] analysis error: {e}")
            if time.time() - t0 >= 3:
                self.proc_fps, done, t0 = done / (time.time() - t0), 0, time.time()
            if time.time() - last_send >= 1:
                last_send = time.time()
                self.sender.put({
                    "camera_id": self.cam["id"], "type": self.cam["type"], "target": self.cam["target"],
                    "ts": time.time(), "metrics": last_metrics,
                    "health": {"connected": self.source.connected, "source": self.source.mode,
                               "fell_back_to_file": self.source.fell_back,
                               "seconds_unchanged": round(self.source.seconds_unchanged(), 1),
                               "fps_in": round(self.source.fps_in, 1), "fps_processed": round(self.proc_fps, 1)},
                })
            time.sleep(max(0.0, self.period - (time.time() - start)))


def main():
    ap = argparse.ArgumentParser(description="FlowWatch vision worker")
    ap.add_argument("--source", choices=["rtsp", "file"], help="override the source for all cameras")
    ap.add_argument("--cameras", help="comma separated camera ids (default: all enabled)")
    ap.add_argument("--fps-scale", type=float, default=1.0, help="multiply every camera's detect_fps (e.g. 0.5 to cool the laptop)")
    args = ap.parse_args()

    cfg = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())
    wanted = set(args.cameras.split(",")) if args.cameras else None
    cams = [c for c in cfg["cameras"] if c.get("enabled", True) and (wanted is None or c["id"] in wanted)]
    device, half = pick_device()
    print(f"[worker] device: {device}   cameras: {', '.join(c['id'] for c in cams)}")

    import ultralytics.engine.model  # noqa: F401  (fail early if ultralytics missing)
    from ultralytics.utils import SETTINGS
    SETTINGS.update({"sync": False})            # no analytics calls

    hub, sender = PreviewHub(), EventSender(cfg["backend_url"])
    start_preview_server(hub, cfg.get("preview_port", 8001))
    sender.start()
    gpu_lock = threading.Lock()                  # one inference at a time keeps GPU memory low
    workers = []
    for cam in cams:
        w = CameraWorker(cam, cfg, args.source, args.fps_scale, device, half, sender, hub, gpu_lock)
        # every model call uses the chosen device
        w.model.overrides.update({"device": device, "half": half})
        workers.append(w)
    for w in workers:
        w.start()
    try:
        while True:
            time.sleep(10)
            line = "  ".join(f"{w.cam['id']}:{w.proc_fps:.1f}fps{'(file)' if w.source.mode == 'file' else ''}" for w in workers)
            print(f"[worker] {line}")
    except KeyboardInterrupt:
        print("stopping")


if __name__ == "__main__":
    main()
