@echo off
REM ONE-TIME SETUP for FlowWatch. Double-click this after installing Python, ffmpeg,
REM PostgreSQL+PostGIS and putting mediamtx.exe in the streams folder (see README).
cd /d %~dp0
echo.
echo ===== FlowWatch setup =====
echo [1/5] Checking tools...
where py >nul 2>nul || (echo   Python not found. Run:  winget install Python.Python.3.12   then open a new window. & goto :fail)
where ffmpeg >nul 2>nul || (echo   ffmpeg not found. Run:  winget install Gyan.FFmpeg   then open a new window. & goto :fail)
if not exist streams\mediamtx.exe (echo   WARNING: streams\mediamtx.exe is missing. The demo still works, cameras will read the video files directly.)

echo [2/5] Creating the Python environment...
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv || goto :fail
call .venv\Scripts\activate.bat
python -m pip install --quiet --upgrade pip

echo [3/5] Installing PyTorch with GPU support (about 3 GB, this takes a while)...
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || goto :fail

echo [4/5] Installing the other libraries...
python -m pip install -r requirements.txt || goto :fail
python -c "import torch; ok=torch.cuda.is_available(); print('   GPU found:', ok, torch.cuda.get_device_name(0) if ok else '-- update the NVIDIA driver, it will run slowly on CPU')"

echo [5/5] Loading the venue into the database...
python -m backend.seed || (echo   No PostgreSQL found - that is OK. FlowWatch will run in in-memory mode without a database.)

echo.
echo ===== SETUP COMPLETE =====
echo From now on just double-click start_all.bat
pause
exit /b 0

:fail
echo.
echo ===== Setup stopped because of the error above. Send a screenshot to Claude. =====
pause
exit /b 1
