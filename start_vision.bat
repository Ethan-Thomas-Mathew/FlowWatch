@echo off
REM Starts the vision worker (YOLO on all cameras).
REM Extra options are passed on, e.g.:  start_vision.bat --source file   or   start_vision.bat --fps-scale 0.5
cd /d %~dp0
call .venv\Scripts\activate.bat
python -m vision.worker %*
pause
