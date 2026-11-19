"""
Accuracy check (be honest about how good the counting is).

1. Run the analyzer over a clip and save an annotated video:
       python tools/accuracy_check.py CAM-ROAD-3 --seconds 30
   -> prints what the system counted
   -> saves accuracy/CAM-ROAD-3_check.mp4 with the count line drawn

2. Watch that video (or the original clip) and count by hand, slowly.
   Then compare:
       python tools/accuracy_check.py CAM-ROAD-3 --seconds 30 --truth 41
   -> prints accuracy = 1 - |system - truth| / truth

For parking cameras it checks one frame: it saves a picture with every slot
numbered and coloured (red = occupied), you check the picture by hand and pass
the true number of occupied slots with --truth.

Runs on the video FILE at a fixed rate, so the result is the same every time.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision.analyzers import ANALYZERS  # noqa: E402
from vision.zones import PROJECT, all_slots, load_zones  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("camera")
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--truth", type=float, help="your hand count")
    ap.add_argument("--fps", type=float, help="analysis rate (default: camera detect_fps)")
    args = ap.parse_args()

    cfg = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())
    cam = next(c for c in cfg["cameras"] if c["id"] == args.camera)
    from ultralytics import YOLO
    model = YOLO(str(PROJECT / "models" / cam["model"]))
    analyzer = ANALYZERS[cam["type"]](cam, load_zones(cam["id"]))
    out_dir = PROJECT / "accuracy"
    out_dir.mkdir(exist_ok=True)

    cap = cv2.VideoCapture(str(PROJECT / cam["file"]))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    rate = args.fps or cam.get("detect_fps", 5)
    step = max(1, round(src_fps / rate))

    if cam["type"] == "parking":
        ok, frame = cap.read()
        metrics = None
        for _ in range(analyzer.confirm + 1):          # a few passes so smoothing settles
            metrics, img = analyzer.process(model, frame, cam)
        if metrics["mode"] == "slots":
            off = analyzer.stab.shift
            for i, s in enumerate(analyzer.slots):
                c = (s + off).mean(axis=0).astype(int)
                cv2.putText(img, str(i + 1), (c[0] - 6, c[1] + 3), 0, 0.28, (255, 255, 255), 1)
        path = out_dir / f"{cam['id']}_check.jpg"
        cv2.imwrite(str(path), img)
        system = metrics["occupied"]
        print(f"System says: {system} of {metrics['capacity']} occupied.  Picture: {path}")
    else:
        writer = cv2.VideoWriter(str(out_dir / f"{cam['id']}_check.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), rate, (1280, 720))
        # use the video clock instead of the wall clock so the result does not depend on PC speed
        import vision.analyzers as A
        frame_no, fake_time = 0, [0.0]
        A.time.time = lambda: fake_time[0]
        while frame_no < args.seconds * src_fps:
            ok, frame = cap.read()
            if not ok:
                break
            frame_no += 1
            if frame_no % step:
                continue
            fake_time[0] = frame_no / src_fps
            frame = cv2.resize(frame, (1280, 720))
            metrics, img = analyzer.process(model, frame, cam)
            writer.write(img)
        writer.release()
        if cam["type"] == "traffic":
            system = metrics["count_total"]
            print(f"System counted {system} vehicles crossing the line in {frame_no / src_fps:.0f} s "
                  f"(by class now in view: {metrics['by_class']}).  Video: accuracy/{cam['id']}_check.mp4")
        else:
            system = metrics["people"]
            print(f"System sees {system} people in the queue at the end.  Video: accuracy/{cam['id']}_check.mp4")

    if args.truth:
        acc = max(0.0, 1 - abs(system - args.truth) / args.truth)
        print(f"Hand count: {args.truth:.0f}   System: {system}   Accuracy: {acc * 100:.0f}%")


if __name__ == "__main__":
    main()
