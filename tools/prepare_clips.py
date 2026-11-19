"""
Step 1 of the camera layer: convert the original clips into small,
same-size files that are easy to stream as fake IP cameras.

  - resizes every clip to 1280 x 720
  - H.264 video, no audio, a keyframe every second (RTSP starts quickly)
  - saves them as media/<CAMERA-ID>.mp4

Run from the project folder:   python tools/prepare_clips.py
Needs ffmpeg on your PATH (check with:  ffmpeg -version).
"""
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
CLIPS_FOLDER = PROJECT.parent           # the original videos sit next to the project folder
OUT = PROJECT / "media"

# camera id  ->  original file name
CLIPS = {
    "CAM-ROAD-1": "road traffic.mp4",
    "CAM-ROAD-2": "round about.mp4",
    "CAM-ROAD-3": "traffoc video 2.mp4",
    "CAM-LOT-A": "parking video 1.mp4",
    "CAM-LOT-B": "parking video 2.mp4",
    "CAM-STOP-1": "bustop queue.mp4",
}


def main():
    if shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg not found. Install it (winget install Gyan.FFmpeg) and open a new terminal.")
    OUT.mkdir(exist_ok=True)
    for cam, name in CLIPS.items():
        src = CLIPS_FOLDER / name
        dst = OUT / f"{cam}.mp4"
        if not src.exists():
            print(f"[skip] {cam}: {src} not found")
            continue
        if dst.exists():
            print(f"[ok]   {cam}: already prepared")
            continue
        print(f"[....] {cam}: converting {name}")
        cmd = [
            "ffmpeg", "-v", "error", "-y", "-i", str(src),
            "-vf", "scale=1280:720,fps=25",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-g", "25", "-keyint_min", "25", "-sc_threshold", "0",
            "-an", str(dst),
        ]
        subprocess.run(cmd, check=True)
        print(f"[ok]   {cam}: saved {dst.name}")
    print("Done. Clips are in the media folder.")


if __name__ == "__main__":
    main()
