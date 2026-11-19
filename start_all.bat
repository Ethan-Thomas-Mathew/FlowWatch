@echo off
REM One click demo start: fake cameras, backend, vision worker, then the dashboard.
REM (The database must already be running: Docker "docker compose up -d" or the PostgreSQL Windows service.)
cd /d %~dp0
start "FlowWatch - cameras (RTSP)" cmd /k streams\start_streams.bat
timeout /t 4 /nobreak >nul
start "FlowWatch - backend" cmd /k start_backend.bat
timeout /t 4 /nobreak >nul
start "FlowWatch - vision" cmd /k start_vision.bat
timeout /t 8 /nobreak >nul
start http://127.0.0.1:8000
