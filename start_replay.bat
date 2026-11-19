@echo off
REM Plays back the recorded YOLO camera output (use when PyTorch cannot run on this PC).
REM Create the frames once with:  python tools\make_replay_frames.py
cd /d %~dp0
call .venv\Scripts\activate.bat
python replay_cameras.py
pause
