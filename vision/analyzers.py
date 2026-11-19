"""
The three computer-vision modules.  Each one takes a frame, runs YOLO and
turns the detections into a few numbers (metrics) plus a picture with
boxes drawn on it (for the dashboard camera view).

Privacy by design: we only keep box positions and counts. No faces, no
number plates and no video are stored or sent to the backend.
"""
import time
from collections import deque

import cv2
import numpy as np

from .zones import REF_DIR, all_slots

# COCO class ids used by the standard YOLO model
PERSON = 0
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
# DOTA class ids used by the aerial (OBB) YOLO model
AERIAL_VEHICLES = {10: "car", 9: "large vehicle"}

GREEN, RED, YELLOW, ORANGE, WHITE = (60, 200, 60), (40, 40, 230), (0, 220, 255), (0, 140, 255), (255, 255, 255)


def detections(result):
    """Turn a YOLO result into simple lists: anchor points, class ids, track ids, drawable shapes.

    Anchor = the point we test against zones:
      - normal boxes: bottom-centre (where the wheels / feet touch the ground)
      - aerial boxes: the centre (seen from above)
    """
    if getattr(result, "obb", None) is not None and len(result.obb):
        xywhr = result.obb.xywhr.cpu().numpy()
        pts = xywhr[:, :2]
        shapes = result.obb.xyxyxyxy.cpu().numpy().astype(np.int32)
        cls = result.obb.cls.int().cpu().tolist()
        ids = result.obb.id.int().cpu().tolist() if result.obb.id is not None else [None] * len(cls)
        return pts, cls, ids, [("poly", s) for s in shapes]
    if result.boxes is None or not len(result.boxes):
        return np.zeros((0, 2)), [], [], []
    xyxy = result.boxes.xyxy.cpu().numpy()
    pts = np.stack([(xyxy[:, 0] + xyxy[:, 2]) / 2, xyxy[:, 3]], axis=1)
    cls = result.boxes.cls.int().cpu().tolist()
    ids = result.boxes.id.int().cpu().tolist() if result.boxes.id is not None else [None] * len(cls)
    return pts, cls, ids, [("box", b.astype(np.int32)) for b in xyxy]


def draw_shape(img, shape, colour, thickness=2):
    kind, s = shape
    if kind == "box":
        cv2.rectangle(img, (s[0], s[1]), (s[2], s[3]), colour, thickness)
    else:
        cv2.polylines(img, [s.reshape(-1, 1, 2)], True, colour, thickness)


def label(img, text, org, colour=WHITE, scale=0.6):
    (w, h), _ = cv2.getTextSize(text, 0, scale, 1)
    x, y = org
    cv2.rectangle(img, (x - 3, y - h - 6), (x + w + 3, y + 4), (0, 0, 0), -1)
    cv2.putText(img, text, (x, y), 0, scale, colour, 1, cv2.LINE_AA)


def in_polygon(poly, pt):
    return cv2.pointPolygonTest(poly, (float(pt[0]), float(pt[1])), False) >= 0


def segments_cross(p1, p2, a, b):
    """True if the movement p1->p2 crosses the line a-b."""
    def side(p, q, r):
        return np.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]))
    return side(a, b, p1) != side(a, b, p2) and side(p1, p2, a) != side(p1, p2, b)


# ---------------------------------------------------------------------------
class Stabilizer:
    """Small camera/drone movement correction.

    Compares each frame with the reference picture saved by draw_zones.py and
    measures how far the picture has slid (phase correlation). Zones are then
    shifted by the same amount, so slots stay on top of the right cars.
    """

    def __init__(self, cam_id, enabled):
        self.ref = None
        self.shift = np.zeros(2)
        path = REF_DIR / f"{cam_id}.jpg"
        if enabled and path.exists():
            self.ref = self._prep(cv2.imread(str(path)))
            self.window = cv2.createHanningWindow(self.ref.shape[::-1], cv2.CV_32F)

    @staticmethod
    def _prep(frame):
        return cv2.cvtColor(cv2.resize(frame, (640, 360)), cv2.COLOR_BGR2GRAY).astype(np.float32)

    def update(self, frame):
        if self.ref is not None:
            (dx, dy), response = cv2.phaseCorrelate(self.ref, self._prep(frame), self.window)
            if response > 0.05 and abs(dx) < 60 and abs(dy) < 60:
                self.shift = np.array([dx, dy]) * 2          # back to 1280x720 pixels
        return self.shift


# ---------------------------------------------------------------------------
class TrafficAnalyzer:
    """Counts vehicles crossing count lines, measures flow and density."""

    def __init__(self, cam, zones):
        self.lines = [(ln["name"], np.array(ln["points"], float)) for ln in zones.get("count_lines", [])]
        vz = zones.get("view_zone") or []
        self.view_zone = np.array(vz, np.float32) if len(vz) >= 3 else None
        self.last_pos = {}                 # track id -> last anchor point
        self.counted = set()               # (track id, line index) already counted
        self.crossings = deque()           # timestamps of crossings
        self.total = 0
        self.started = time.time()
        self.in_view_hist = deque(maxlen=10)

    def process(self, model, frame, cam):
        r = model.track(frame, persist=True, imgsz=cam["imgsz"], conf=0.2, iou=0.5,
                        classes=list(VEHICLE_CLASSES), tracker="bytetrack.yaml", verbose=False)[0]
        pts, cls, ids, shapes = detections(r)
        now = time.time()
        img = frame.copy()
        by_class = {name: 0 for name in VEHICLE_CLASSES.values()}
        in_view = 0
        for pt, c, tid, shape in zip(pts, cls, ids, shapes):
            if self.view_zone is not None and not in_polygon(self.view_zone, pt):
                continue
            in_view += 1
            by_class[VEHICLE_CLASSES.get(c, "car")] += 1
            draw_shape(img, shape, YELLOW, 2)
            if tid is None:
                continue
            prev = self.last_pos.get(tid)
            if prev is not None and np.linalg.norm(pt - prev) < 250:    # ignore jumps (clip loop)
                for i, (_, line) in enumerate(self.lines):
                    if (tid, i) not in self.counted and segments_cross(prev, pt, line[0], line[1]):
                        self.counted.add((tid, i))
                        self.crossings.append(now)
                        self.total += 1
            self.last_pos[tid] = pt
        while self.crossings and now - self.crossings[0] > 60:
            self.crossings.popleft()
        if len(self.last_pos) > 2000:       # keep memory small
            self.last_pos.clear()
            self.counted.clear()
        window = min(60.0, max(now - self.started, 10.0))
        flow = len(self.crossings) * 60.0 / window
        self.in_view_hist.append(in_view)

        for name, line in self.lines:
            a, b = line.astype(int)
            cv2.line(img, tuple(a), tuple(b), ORANGE, 3)
        if self.view_zone is not None:
            cv2.polylines(img, [self.view_zone.astype(np.int32)], True, WHITE, 1)
        label(img, f"{cam['id']}  in view: {in_view}   flow: {flow:.0f}/min   counted: {self.total}", (12, 30))
        metrics = {"flow_vpm": round(flow, 1), "in_view": in_view,
                   "in_view_avg": round(float(np.mean(self.in_view_hist)), 1),
                   "count_total": self.total, "by_class": by_class}
        return metrics, img


# ---------------------------------------------------------------------------
class ParkingAnalyzer:
    """Parking occupancy.

    mode "slots": every slot is a polygon. A slot is occupied when a vehicle's
                  centre is inside it. A slot only changes state after it has
                  looked different for `confirm` checks in a row (no flicker).
    mode "zone" : for angled cameras where slots are hard to draw. Counts
                  vehicles inside the lot zone, against a configured capacity.
    """

    def __init__(self, cam, zones, confirm=3):
        self.mode = zones.get("mode", "slots")
        self.confirm = confirm
        self.stab = Stabilizer(cam["id"], cam.get("stabilize", False))
        if self.mode == "slots":
            self.slots = [np.array(s, np.float32) for s in all_slots(zones)]
            # paint every slot into a "label map" so finding the slot under a point is one lookup
            self.label_map = np.zeros((720, 1280), np.int32)
            for i, s in enumerate(self.slots):
                cv2.fillPoly(self.label_map, [s.astype(np.int32)], i + 1)
            self.state = np.zeros(len(self.slots), bool)
            self.streak = np.zeros(len(self.slots), int)
            self.capacity = len(self.slots)
            self.started = False
        else:
            self.zones = [np.array(z, np.float32) for z in zones.get("lot_zones", [])]
            self.capacity = int(zones.get("capacity", 100))
            self.counts = deque(maxlen=5)

    def process(self, model, frame, cam):
        shift = self.stab.update(frame)
        r = model.predict(frame, imgsz=cam["imgsz"], conf=0.3, verbose=False)[0]
        pts, cls, _, shapes = detections(r)
        keep = [i for i, c in enumerate(cls) if c in AERIAL_VEHICLES or c in VEHICLE_CLASSES]
        img = frame.copy()
        ref_pts = [pts[i] - shift for i in keep]          # positions in the reference picture
        if self.mode == "slots":
            raw = np.zeros(len(self.slots), bool)
            for p in ref_pts:
                x, y = int(round(p[0])), int(round(p[1]))
                if 0 <= x < 1280 and 0 <= y < 720 and self.label_map[y, x]:
                    raw[self.label_map[y, x] - 1] = True
            if not self.started:              # first check: take the reading as it is (no slow warm-up)
                self.state, self.started = raw.copy(), True
            differs = raw != self.state
            self.streak = np.where(differs, self.streak + 1, 0)
            flip = self.streak >= self.confirm
            self.state[flip] = raw[flip]
            self.streak[flip] = 0
            occupied = int(self.state.sum())
            off = shift.astype(np.float32)
            for s, full in zip(self.slots, self.state):
                cv2.polylines(img, [(s + off).astype(np.int32)], True, RED if full else GREEN, 2 if not full else 1)
            slots_str = "".join("1" if s else "0" for s in self.state)
        else:
            n = 0
            for i, p in zip(keep, ref_pts):
                if any(in_polygon(z, p) for z in self.zones):
                    n += 1
                    draw_shape(img, shapes[i], RED, 1)
            self.counts.append(n)
            occupied = int(np.median(self.counts))
            for z in self.zones:
                cv2.polylines(img, [(z + shift.astype(np.float32)).astype(np.int32)], True, ORANGE, 2)
            slots_str = None
        occupied = min(occupied, self.capacity)
        pct = 100.0 * occupied / max(self.capacity, 1)
        label(img, f"{cam['id']}  occupied {occupied}/{self.capacity}  ({pct:.0f}%)   free {self.capacity - occupied}", (12, 30))
        metrics = {"occupied": occupied, "capacity": self.capacity, "mode": self.mode,
                   "shift_px": [round(float(shift[0]), 1), round(float(shift[1]), 1)]}
        if slots_str is not None:
            metrics["slots"] = slots_str
        return metrics, img


# ---------------------------------------------------------------------------
class QueueAnalyzer:
    """People in the shuttle queue + how long they have been waiting.

    - people      : people whose feet are inside the queue zone (median of the last few checks)
    - dwell       : how long each tracked person has been inside the zone
    - arrivals    : people who walked INTO the zone from outside (per minute).
                    People who just appear inside (e.g. when the clip loops) are not counted.
    """

    def __init__(self, cam, zones):
        self.zone = np.array(zones.get("queue_zone", []), np.float32)
        self.entered_at = {}          # track id -> time it entered the zone
        self.last_inside = {}         # track id -> last time it was seen inside
        self.seen_outside = set()     # track ids seen outside the zone
        self.arrivals = deque()
        self.counts = deque(maxlen=5)
        self.started = time.time()

    def process(self, model, frame, cam):
        r = model.track(frame, persist=True, imgsz=cam["imgsz"], conf=0.2, classes=[PERSON],
                        tracker="bytetrack.yaml", verbose=False)[0]
        pts, cls, ids, shapes = detections(r)
        now = time.time()
        img = frame.copy()
        inside_now = set()
        for pt, tid, shape in zip(pts, ids, shapes):
            inside = len(self.zone) >= 3 and in_polygon(self.zone, pt)
            if tid is None:
                if inside:
                    draw_shape(img, shape, YELLOW, 2)
                continue
            if inside:
                inside_now.add(tid)
                if tid not in self.entered_at:
                    self.entered_at[tid] = now
                    if tid in self.seen_outside:
                        self.arrivals.append(now)
                dwell = now - self.entered_at[tid]
                draw_shape(img, shape, YELLOW, 2)
                x, y = shape[1][0], shape[1][1]
                cv2.putText(img, f"{dwell:.0f}s", (int(x), int(y) - 4), 0, 0.5, YELLOW, 1, cv2.LINE_AA)
            else:
                self.seen_outside.add(tid)
                draw_shape(img, shape, (150, 150, 150), 1)
        # forget people who have not been seen inside for 3 s (short occlusions keep their wait time)
        for tid in inside_now:
            self.last_inside[tid] = now
        for tid in list(self.entered_at):
            if now - self.last_inside.get(tid, now) > 3:
                self.entered_at.pop(tid, None)
                self.last_inside.pop(tid, None)
        while self.arrivals and now - self.arrivals[0] > 120:
            self.arrivals.popleft()
        window_min = min(2.0, max((now - self.started) / 60, 0.5))
        arrivals_pm = len(self.arrivals) / window_min
        dwells = [now - self.entered_at[t] for t in inside_now if t in self.entered_at]
        self.counts.append(len(inside_now) + sum(1 for t in ids if t is None))
        people = int(np.median(self.counts))
        if len(self.zone) >= 3:
            cv2.polylines(img, [self.zone.astype(np.int32)], True, ORANGE, 2)
        avg = float(np.mean(dwells)) if dwells else 0.0
        label(img, f"{cam['id']}  in queue: {people}   avg time in zone: {avg:.0f}s   arrivals: {arrivals_pm:.1f}/min", (12, 30))
        metrics = {"people": people, "avg_dwell_s": round(avg, 1),
                   "max_dwell_s": round(max(dwells), 1) if dwells else 0.0,
                   "arrivals_per_min": round(arrivals_pm, 2)}
        return metrics, img


ANALYZERS = {"traffic": TrafficAnalyzer, "parking": ParkingAnalyzer, "queue": QueueAnalyzer}
