@echo off
REM Starts the 6 fake IP cameras (RTSP) using MediaMTX + ffmpeg.
REM Needs mediamtx.exe in this folder (see README step 3) and ffmpeg on PATH.
cd /d %~dp0
if not exist mediamtx.exe (
  echo mediamtx.exe not found in %~dp0
  echo Download the Windows zip from https://github.com/bluenviron/mediamtx/releases and put mediamtx.exe here.
  pause
  exit /b 1
)
echo Starting fake cameras on rtsp://127.0.0.1:8554/ ...  (close this window to stop)
mediamtx.exe mediamtx.yml
