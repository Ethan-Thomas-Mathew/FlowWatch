@echo off
REM Starts the FastAPI backend + decision engine on http://127.0.0.1:8000
cd /d %~dp0
call .venv\Scripts\activate.bat
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
