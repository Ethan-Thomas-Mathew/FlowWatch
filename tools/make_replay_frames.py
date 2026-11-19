"""
Create the frames used by replay_cameras.py from the YOLO-annotated demo clips
(frontend/public/demo/<CAMERA-ID>.mp4). Needs ffmpeg on your PATH.

    python tools/make_replay_frames.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SRC = PROJECT / "frontend" / "public" / "demo"
OUT = PROJECT / "replay_frames"

if shutil.which("ffmpeg") is None:
    sys.exit("ffmpeg not found. Install it (winget install Gyan.FFmpeg) and open a new terminal.")
for clip in sorted(SRC.glob("CAM-*.mp4")):
    folder = OUT / clip.stem
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf", "fps=5", "-q:v", "5",
                    str(folder / "%04d.jpg")], check=True)
    print(f"{clip.stem}: {len(list(folder.glob('*.jpg')))} frames")
print("Done. Start the replay with start_replay.bat")
