"""
Zone drawing helper.  Draw count lines, parking slots and queue areas on a
camera frame and save them to config/zones/<CAMERA-ID>.json

    python tools/draw_zones.py CAM-LOT-A
    python tools/draw_zones.py CAM-ROAD-1 --second 3     (use the frame at 3 s)

Keys (press the key, then click on the picture):
    L  count line           2 clicks
    R  parking slot row     4 clicks: top-left, top-right, bottom-right, bottom-left,
                            then type how many slots are in the row (in the terminal)
    S  single parking slot  4 clicks
    Z  lot zone (polygon)   click points, ENTER to finish   (for angled lots)
    Q  queue zone (polygon) click points, ENTER to finish
    V  view zone (polygon)  click points, ENTER to finish   (optional, traffic)
    U  undo last shape      W  save      ESC  quit (asks to save)

Saving also stores the frame as config/ref/<CAMERA-ID>.jpg. Cameras with
"stabilize: true" use that picture to correct small camera/drone movement.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision.zones import PROJECT, REF_DIR, all_slots, load_zones, save_zones  # noqa: E402

W, H = 1280, 720
CLICKS_NEEDED = {"line": 2, "row": 4, "slot": 4}
KEYS = {ord("l"): "line", ord("r"): "row", ord("s"): "slot",
        ord("z"): "lot_zone", ord("q"): "queue", ord("v"): "view"}


def grab_frame(cam_id, second):
    path = PROJECT / "media" / f"{cam_id}.mp4"
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        sys.exit(f"Cannot open {path}. Run tools/prepare_clips.py first.")
    cap.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
    ok, frame = cap.read()
    if not ok:
        sys.exit("Could not read a frame.")
    return cv2.resize(frame, (W, H))


def draw(base, zones, points, mode):
    img = base.copy()
    for ln in zones.get("count_lines", []):
        a, b = [tuple(map(int, p)) for p in ln["points"]]
        cv2.line(img, a, b, (0, 255, 255), 2)
        cv2.putText(img, ln.get("name", "line"), a, 0, 0.5, (0, 255, 255), 1)
    for slot in all_slots(zones):
        cv2.polylines(img, [np.int32(slot)], True, (0, 200, 0), 1)
    for key, colour in (("queue_zone", (255, 120, 0)), ("view_zone", (200, 200, 200))):
        if zones.get(key):
            cv2.polylines(img, [np.int32(zones[key])], True, colour, 2)
    for z in zones.get("lot_zones", []):
        cv2.polylines(img, [np.int32(z)], True, (0, 140, 255), 2)
    for p in points:
        cv2.circle(img, tuple(map(int, p)), 4, (0, 0, 255), -1)
    if len(points) > 1:
        cv2.polylines(img, [np.int32(points)], False, (0, 0, 255), 1)
    help_text = f"mode: {mode or '-'}   L line  R row  S slot  Z lot  Q queue  V view  U undo  W save  ESC quit"
    cv2.rectangle(img, (0, H - 24), (W, H), (0, 0, 0), -1)
    cv2.putText(img, help_text, (8, H - 7), 0, 0.5, (255, 255, 255), 1)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("camera")
    ap.add_argument("--second", type=float, default=1.0)
    args = ap.parse_args()

    base = grab_frame(args.camera, args.second)
    zones = load_zones(args.camera)
    history = []        # for undo: (key, item)
    mode, points = None, []

    def finish_shape():
        nonlocal points
        if mode == "line" and len(points) == 2:
            name = input("Name for this count line (Enter = 'line'): ").strip() or "line"
            item = {"name": name, "points": points}
            zones.setdefault("count_lines", []).append(item)
            history.append(("count_lines", item))
        elif mode == "row" and len(points) == 4:
            n = int(input("How many slots in this row? ").strip() or "1")
            item = {"corners": points, "slots": n}
            zones.setdefault("slot_rows", []).append(item)
            zones["mode"] = "slots"
            history.append(("slot_rows", item))
        elif mode == "slot" and len(points) == 4:
            zones.setdefault("slots", []).append(points)
            zones["mode"] = "slots"
            history.append(("slots", points))
        elif mode == "lot_zone" and len(points) >= 3:
            zones.setdefault("lot_zones", []).append(points)
            if "capacity" not in zones:
                zones["capacity"] = int(input("Lot capacity (number of spaces): ").strip() or "100")
            zones.setdefault("mode", "zone")
            history.append(("lot_zones", points))
        elif mode == "queue" and len(points) >= 3:
            zones["queue_zone"] = points
            history.append(("queue_zone", None))
        elif mode == "view" and len(points) >= 3:
            zones["view_zone"] = points
            history.append(("view_zone", None))
        points = []

    def on_mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN and mode:
            points.append([x, y])
            if mode in CLICKS_NEEDED and len(points) == CLICKS_NEEDED[mode]:
                finish_shape()

    win = f"Zones - {args.camera}"
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)
    while True:
        cv2.imshow(win, draw(base, zones, points, mode))
        k = cv2.waitKey(30) & 0xFF
        if k in KEYS:
            mode, points = KEYS[k], []
        elif k == 13:                       # Enter
            finish_shape()
        elif k == ord("u") and history:
            key, item = history.pop()
            if item is None:
                zones[key] = []
            else:
                zones[key].remove(item)
        elif k == ord("w"):
            save_zones(args.camera, zones)
            REF_DIR.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(REF_DIR / f"{args.camera}.jpg"), base)
            print(f"Saved config/zones/{args.camera}.json  ({len(all_slots(zones))} slots)")
        elif k == 27:                       # Esc
            if input("Save before quitting? (y/n) ").lower().startswith("y"):
                save_zones(args.camera, zones)
                REF_DIR.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(REF_DIR / f"{args.camera}.jpg"), base)
            break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
